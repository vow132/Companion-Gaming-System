"""
Notification service module.
Handles creation, querying, and read-state management for notifications.
Also manages user preference records.
"""

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification import Notification, NotificationType, UserPreference

if TYPE_CHECKING:  # pragma: no cover
    from app.models.user import User


def utc_now() -> datetime:
    """返回与数据库时间约定一致的 naive UTC。"""
    # 去掉时区信息但保留 UTC 时刻，避免数据库及 Python 混用 aware/naive。
    return datetime.now(timezone.utc).replace(tzinfo=None)


class NotificationService:
    """Business logic for notifications and user preferences."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Notification CRUD
    # ------------------------------------------------------------------

    async def create(
        self,
        *,
        user_id: int,
        type: NotificationType,
        title: str,
        content: str,
        link: str | None = None,
        ref_id: int | None = None,
    ) -> Notification:
        """Create a new notification and return it."""
        notification = Notification(
            user_id=user_id,
            type=type,
            title=title,
            content=content,
            link=link,
            ref_id=ref_id,
            # 显式写入 naive UTC，不依赖 SQL now() 或数据库会话时区；
            # flush 后属性不过期，序列化/实时推送避免懒加载 IO。
            created_at=utc_now(),
        )
        self.db.add(notification)
        await self.db.flush()
        await self.db.refresh(notification)
        return notification

    async def list_for_user(
        self,
        user_id: int,
        *,
        page: int = 1,
        page_size: int = 20,
        unread_only: bool = False,
        viewer: "User | None" = None,
    ) -> tuple[list, int, int]:
        """Return (items, total, unread_count) for the user.

        传入 ``viewer`` 时并入该用户可见的公开新单广播（虚拟通知，负数 ID），
        两路各取前 page*page_size 条按时间归并后分页。
        """
        ctx = await self._broadcast_viewer(viewer)
        if ctx is not None:
            return await self._list_with_broadcasts(
                user_id, ctx, page=page, page_size=page_size, unread_only=unread_only
            )
        return await self._list_personal(
            user_id, page=page, page_size=page_size, unread_only=unread_only
        )

    async def _broadcast_viewer(self, viewer):
        if viewer is None:
            return None
        from app.services import order_broadcast_service

        return await order_broadcast_service.load_viewer(self.db, viewer)

    async def _list_with_broadcasts(self, user_id, ctx, *, page, page_size, unread_only):
        """个人通知与新单广播按时间归并分页，读取量与页码深度无关。

        广播只存在于保留期（默认 2 天）内，总数 B 很小，且都比更早的个人通知新：
        - 归并后的前 ``personal_newer + B`` 条覆盖了全部广播（personal_newer =
          不早于最老广播的个人通知数），这一段在内存里归并；
        - 更深的页里已经没有广播，直接映射到个人通知的 offset（减去 B）。
        """
        from app.services import order_broadcast_service

        start = (page - 1) * page_size
        personal_total, personal_unread = await self._personal_counts(user_id, unread_only)
        broadcast_total = await order_broadcast_service.count_visible(
            self.db, ctx, unread_only=unread_only
        )
        broadcast_unread = (
            broadcast_total
            if unread_only
            else await order_broadcast_service.count_visible(self.db, ctx, unread_only=True)
        )
        totals = (personal_total + broadcast_total, personal_unread + broadcast_unread)
        if broadcast_total == 0:
            items = await self._personal_slice(user_id, start, page_size, unread_only)
            return items, *totals

        oldest = await order_broadcast_service.oldest_visible_created_at(
            self.db, ctx, unread_only=unread_only
        )
        if oldest is None:
            items = await self._personal_slice(user_id, start, page_size, unread_only)
            return items, personal_total, personal_unread
        newer_filters = [Notification.user_id == user_id, Notification.created_at >= oldest]
        if unread_only:
            newer_filters.append(Notification.is_read.is_(False))
        personal_newer = int(
            (await self.db.execute(select(func.count()).where(*newer_filters))).scalar_one()
        )
        if start >= personal_newer + broadcast_total:
            items = await self._personal_slice(
                user_id, start - broadcast_total, page_size, unread_only
            )
            return items, *totals

        window = start + page_size
        personal_items = await self._personal_slice(user_id, 0, window, unread_only)
        broadcasts = await order_broadcast_service.list_visible(
            self.db, ctx, limit=window, unread_only=unread_only
        )

        def _key(item):
            created = item.created_at
            if created is not None and created.tzinfo is not None:
                created = created.astimezone(timezone.utc).replace(tzinfo=None)
            return (created or datetime.min, item.id)

        merged = sorted([*personal_items, *broadcasts], key=_key, reverse=True)
        return merged[start:start + page_size], *totals

    async def _personal_counts(self, user_id: int, unread_only: bool) -> tuple[int, int]:
        unread = (
            await self.db.execute(
                select(func.count()).where(
                    Notification.user_id == user_id, Notification.is_read.is_(False)
                )
            )
        ).scalar_one()
        if unread_only:
            return unread, unread
        total = (
            await self.db.execute(
                select(func.count()).where(Notification.user_id == user_id)
            )
        ).scalar_one()
        return total, unread

    async def _personal_slice(
        self, user_id: int, offset: int, limit: int, unread_only: bool
    ) -> list[Notification]:
        query = select(Notification).where(Notification.user_id == user_id)
        if unread_only:
            query = query.where(Notification.is_read.is_(False))
        query = (
            query.order_by(Notification.created_at.desc(), Notification.id.desc())
            .offset(max(0, offset))
            .limit(limit)
        )
        return list((await self.db.execute(query)).scalars().all())

    async def _list_personal(
        self,
        user_id: int,
        *,
        page: int,
        page_size: int,
        unread_only: bool,
    ) -> tuple[list[Notification], int, int]:
        base = select(Notification).where(Notification.user_id == user_id)
        if unread_only:
            base = base.where(Notification.is_read.is_(False))

        # total
        total_result = await self.db.execute(
            select(func.count()).select_from(base.subquery())
        )
        total = total_result.scalar_one()

        # unread count (always full, not filtered)
        unread_result = await self.db.execute(
            select(func.count()).where(
                Notification.user_id == user_id,
                Notification.is_read.is_(False),
            )
        )
        unread_count = unread_result.scalar_one()

        # paginated items
        query = (
            base.order_by(Notification.created_at.desc(), Notification.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        result = await self.db.execute(query)
        items = list(result.scalars().all())

        return items, total, unread_count

    async def get_unread_count(self, user_id: int, *, viewer: "User | None" = None) -> int:
        """Quick unread count for badge display."""
        result = await self.db.execute(
            select(func.count()).where(
                Notification.user_id == user_id,
                Notification.is_read.is_(False),
            )
        )
        count = result.scalar_one()
        ctx = await self._broadcast_viewer(viewer)
        if ctx is not None:
            from app.services import order_broadcast_service

            count += await order_broadcast_service.count_visible(self.db, ctx, unread_only=True)
        return count

    async def mark_read(
        self, notification_id: int, user_id: int, *, viewer: "User | None" = None
    ):
        """Mark a single notification as read (negative IDs are new-order broadcasts)."""
        from app.services import order_broadcast_service

        if order_broadcast_service.is_virtual_id(notification_id):
            ctx = await self._broadcast_viewer(viewer)
            if ctx is None:
                return None
            return await order_broadcast_service.mark_read(self.db, ctx, notification_id)
        result = await self.db.execute(
            select(Notification).where(
                Notification.id == notification_id,
                Notification.user_id == user_id,
            )
        )
        notification = result.scalar_one_or_none()
        if notification and not notification.is_read:
            notification.is_read = True
            # 与 created_at 使用同一 naive UTC 约定。
            notification.read_at = utc_now()
            await self.db.flush()
        return notification

    async def mark_all_read(self, user_id: int, *, viewer: "User | None" = None) -> int:
        """Mark all unread notifications as read. Returns count updated."""
        broadcast_count = 0
        ctx = await self._broadcast_viewer(viewer)
        if ctx is not None:
            from app.services import order_broadcast_service

            broadcast_count = await order_broadcast_service.mark_all_read(self.db, ctx)

        # 同批通知共用一个 naive UTC 时间，避免 aware/naive 混用。
        now = utc_now()
        result = await self.db.execute(
            update(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.is_read.is_(False),
            )
            .values(is_read=True, read_at=now)
        )
        await self.db.flush()
        return result.rowcount + broadcast_count

    # ------------------------------------------------------------------
    # User preferences
    # ------------------------------------------------------------------

    async def get_preferences(self, user_id: int) -> UserPreference:
        """Get or create user preferences (lazy init)."""
        result = await self.db.execute(
            select(UserPreference).where(UserPreference.user_id == user_id)
        )
        pref = result.scalar_one_or_none()
        if pref is None:
            pref = UserPreference(user_id=user_id)
            self.db.add(pref)
            await self.db.flush()
            await self.db.refresh(pref)
        return pref

    async def update_preferences(
        self,
        user_id: int,
        *,
        notification_settings: dict | None = None,
        profile_visible: bool | None = None,
        show_online_status: bool | None = None,
        language: str | None = None,
    ) -> UserPreference:
        """Partial update of user preferences."""
        pref = await self.get_preferences(user_id)
        if notification_settings is not None:
            pref.notification_settings = notification_settings
        if profile_visible is not None:
            pref.profile_visible = profile_visible
        if show_online_status is not None:
            pref.show_online_status = show_online_status
        if language is not None:
            pref.language = language
        await self.db.flush()
        await self.db.refresh(pref)
        return pref

    async def should_notify(self, user_id: int, notification_type: NotificationType) -> bool:
        """Check if the user has this notification type enabled."""
        pref = await self.get_preferences(user_id)
        if pref.notification_settings is None:
            return True  # default: all on
        return pref.notification_settings.get(notification_type.value, True)


def get_notification_service(db: AsyncSession) -> NotificationService:
    """Factory for NotificationService."""
    return NotificationService(db)
