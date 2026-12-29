"""公开新单广播：写入、按观看者筛选、已读状态（见 app.models.order_broadcast）。

可见规则与旧版「给谁写通知行」同口径：
- 观看者是启用中的打手（BOOSTER），且允许接单（can_accept）；
- 不是发单人本人，也没有被发单人拉黑；
- 平台商品单：观看者勾选了该商品；规格要求王牌时观看者必须是王牌；
- 观看者没有在通知偏好里关闭「系统公告」类通知；
- 只看保留期内（NOTIFICATION_RETENTION_DAYS）的广播。

未读规则：广播在 NEW_ORDER_BROADCAST_UNREAD_MINUTES 分钟内、ID 大于观看者的
「全部已读」游标、且没有单条已读记录时算未读。新单通常几分钟内就被抢走，
过时的「新订单」提醒不该堆在角标里——旧实现只给当时在线的人写行，离线
打手回来时角标为 0，这里保持同样的体验。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.notification import NotificationType, UserPreference
from app.models.order_broadcast import OrderBroadcast, OrderBroadcastRead
from app.models.product import BoosterLevel, BoosterProduct
from app.models.publisher_blacklist import PublisherBlacklist
from app.models.user import User, UserRole
from app.schemas.notification import NotificationResponse

BROADCAST_TITLE = "新订单发布"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def virtual_id(broadcast_id: int) -> int:
    """广播在通知中心里的 ID：取负数，与真实通知 ID 永不冲突。"""
    return -int(broadcast_id)


def is_virtual_id(notification_id: int) -> bool:
    return int(notification_id) < 0


@dataclass
class Viewer:
    user: User
    selected_products: frozenset[int]


async def load_viewer(db: AsyncSession, user: User) -> Viewer | None:
    """观看者不满足看广播的前提时返回 None（老板、管理员、被禁接单、关了偏好）。"""
    if user.role != UserRole.BOOSTER or not user.is_active or not user.can_accept:
        return None
    pref = (
        await db.execute(
            select(UserPreference.notification_settings).where(UserPreference.user_id == user.id)
        )
    ).scalar_one_or_none()
    if isinstance(pref, dict) and not pref.get(NotificationType.SYSTEM_ANNOUNCEMENT.value, True):
        return None
    selected = (
        await db.execute(
            select(BoosterProduct.product_id).where(BoosterProduct.booster_id == user.id)
        )
    ).scalars().all()
    return Viewer(user=user, selected_products=frozenset(int(p) for p in selected))


def _visibility_filters(viewer: Viewer, now: datetime) -> list:
    user = viewer.user
    retention_start = now - timedelta(days=max(1, settings.NOTIFICATION_RETENTION_DAYS))
    product_clause = OrderBroadcast.product_id.is_(None)
    if viewer.selected_products:
        product_clause = or_(
            product_clause, OrderBroadcast.product_id.in_(sorted(viewer.selected_products))
        )
    filters = [
        OrderBroadcast.created_at >= retention_start,
        OrderBroadcast.publisher_id != user.id,
        product_clause,
        ~exists(
            select(PublisherBlacklist.id).where(
                or_(
                    and_(
                        PublisherBlacklist.publisher_id == OrderBroadcast.publisher_id,
                        PublisherBlacklist.blocked_user_id == user.id,
                    ),
                    and_(
                        PublisherBlacklist.publisher_id == user.id,
                        PublisherBlacklist.blocked_user_id == OrderBroadcast.publisher_id,
                    ),
                )
            )
        ),
    ]
    if (user.booster_level or BoosterLevel.NORMAL.value) != BoosterLevel.ACE.value:
        filters.append(OrderBroadcast.requires_ace.is_(False))
    return filters


def _unread_window_start(now: datetime) -> datetime:
    return now - timedelta(minutes=max(1, settings.NEW_ORDER_BROADCAST_UNREAD_MINUTES))


def _read_by_rules(viewer: Viewer, broadcast: OrderBroadcast, now: datetime) -> bool:
    cursor = viewer.user.broadcast_read_cursor
    return broadcast.created_at <= _unread_window_start(now) or (
        cursor is not None and broadcast.id <= cursor
    )


def _unread_filters(viewer: Viewer, now: datetime) -> list:
    filters = [OrderBroadcast.created_at > _unread_window_start(now)]
    if viewer.user.broadcast_read_cursor is not None:
        filters.append(OrderBroadcast.id > viewer.user.broadcast_read_cursor)
    return filters + [
        ~exists(
            select(OrderBroadcastRead.id).where(
                OrderBroadcastRead.broadcast_id == OrderBroadcast.id,
                OrderBroadcastRead.user_id == viewer.user.id,
            )
        ),
    ]


def to_response(
    broadcast: OrderBroadcast, *, user_id: int, is_read: bool, read_at: datetime | None
) -> NotificationResponse:
    created = broadcast.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return NotificationResponse(
        id=virtual_id(broadcast.id),
        user_id=user_id,
        type=NotificationType.SYSTEM_ANNOUNCEMENT,
        title=broadcast.title,
        content=broadcast.content,
        link=broadcast.link,
        ref_id=broadcast.order_id,
        is_read=is_read,
        created_at=created,
        read_at=read_at,
    )


async def count_visible(db: AsyncSession, viewer: Viewer, *, unread_only: bool = False) -> int:
    now = _utcnow()
    filters = _visibility_filters(viewer, now)
    if unread_only:
        filters += _unread_filters(viewer, now)
    return int(
        (await db.execute(select(func.count(OrderBroadcast.id)).where(*filters))).scalar() or 0
    )


async def oldest_visible_created_at(
    db: AsyncSession, viewer: Viewer, *, unread_only: bool = False
) -> datetime | None:
    now = _utcnow()
    filters = _visibility_filters(viewer, now)
    if unread_only:
        filters += _unread_filters(viewer, now)
    return (
        await db.execute(select(func.min(OrderBroadcast.created_at)).where(*filters))
    ).scalar()


async def list_visible(
    db: AsyncSession, viewer: Viewer, *, limit: int, unread_only: bool = False
) -> list[NotificationResponse]:
    """最新的 ``limit`` 条可见广播（含已读状态），按创建时间倒序。"""
    now = _utcnow()
    filters = _visibility_filters(viewer, now)
    if unread_only:
        filters += _unread_filters(viewer, now)
    rows = (
        await db.execute(
            select(OrderBroadcast, OrderBroadcastRead.read_at)
            .outerjoin(
                OrderBroadcastRead,
                and_(
                    OrderBroadcastRead.broadcast_id == OrderBroadcast.id,
                    OrderBroadcastRead.user_id == viewer.user.id,
                ),
            )
            .where(*filters)
            .order_by(OrderBroadcast.created_at.desc(), OrderBroadcast.id.desc())
            .limit(limit)
        )
    ).all()
    items = []
    for broadcast, read_at in rows:
        is_read = read_at is not None or _read_by_rules(viewer, broadcast, now)
        items.append(to_response(broadcast, user_id=viewer.user.id, is_read=is_read, read_at=read_at))
    return items


async def mark_read(
    db: AsyncSession, viewer: Viewer, notification_id: int
) -> NotificationResponse | None:
    broadcast_id = -int(notification_id)
    now = _utcnow()
    broadcast = (
        await db.execute(
            select(OrderBroadcast).where(
                OrderBroadcast.id == broadcast_id, *_visibility_filters(viewer, now)
            )
        )
    ).scalar_one_or_none()
    if broadcast is None:
        return None
    read_at = (
        await db.execute(
            select(OrderBroadcastRead.read_at).where(
                OrderBroadcastRead.broadcast_id == broadcast_id,
                OrderBroadcastRead.user_id == viewer.user.id,
            )
        )
    ).scalar_one_or_none()
    if read_at is None:
        read_at = now
        try:
            async with db.begin_nested():
                db.add(OrderBroadcastRead(broadcast_id=broadcast_id, user_id=viewer.user.id, read_at=now))
                await db.flush()
        except IntegrityError:
            pass  # 并发重复点击：另一请求已写入
    return to_response(broadcast, user_id=viewer.user.id, is_read=True, read_at=read_at)


async def mark_all_read(db: AsyncSession, viewer: Viewer) -> int:
    """全部已读：返回之前的未读条数，并把游标推到当前最大的广播 ID。"""
    unread = await count_visible(db, viewer, unread_only=True)
    max_id = (await db.execute(select(func.max(OrderBroadcast.id)))).scalar()
    user = await db.get(User, viewer.user.id)
    if user is not None and max_id is not None:
        user.broadcast_read_cursor = max(int(max_id), int(user.broadcast_read_cursor or 0))
        await db.flush()
    return unread


async def create_broadcast(
    db: AsyncSession,
    *,
    order_id: int,
    publisher_id: int,
    product_id: int | None,
    requires_ace: bool,
    content: str,
    link: str,
) -> OrderBroadcast:
    # The INSERT checks Order before Publisher, taking shared FK locks. Acquire
    # Publisher first so acceptance's User -> Order locks cannot form a cycle.
    with db.no_autoflush:
        await db.execute(select(User.id).where(User.id == publisher_id).with_for_update(read=True))
    broadcast = OrderBroadcast(
        order_id=order_id,
        publisher_id=publisher_id,
        product_id=product_id,
        requires_ace=requires_ace,
        title=BROADCAST_TITLE,
        content=content,
        link=link,
        created_at=_utcnow(),
    )
    db.add(broadcast)
    await db.flush()
    return broadcast
