"""公开新单广播：一单一行 + 按观看者筛选 + 稀疏已读（2026-11-29 重构）。"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select

from app.models.order import Order
from app.models.order_broadcast import OrderBroadcast, OrderBroadcastRead
from app.models.product import BoosterProduct, Product, ProductCategory
from app.models.user import User, UserRole
from app.services import order_broadcast_service
from app.services.notification_cleanup import cleanup_expired_notifications
from tests.conftest import auth_header


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


async def _order(db_session, publisher_id: int) -> Order:
    order = Order(
        user_id=publisher_id,
        game_name="三角洲行动",
        current_rank="黄金",
        target_rank="钻石",
        price=Decimal("100.00"),
        created_at=_now(),
    )
    db_session.add(order)
    await db_session.flush()
    return order


async def _broadcast(db_session, publisher_id: int, *, age_minutes: int = 0, **kwargs) -> OrderBroadcast:
    order = await _order(db_session, publisher_id)
    broadcast = await order_broadcast_service.create_broadcast(
        db_session,
        order_id=order.id,
        publisher_id=publisher_id,
        product_id=kwargs.get("product_id"),
        requires_ace=kwargs.get("requires_ace", False),
        content=f"有新订单「{order.game_name}」发布，请前往抢单",
        link=f"/orders/{order.id}",
    )
    broadcast.created_at = _now() - timedelta(minutes=age_minutes)
    await db_session.commit()
    return broadcast


async def _new_order_items(client, user) -> list[dict]:
    resp = await client.get("/notifications", headers=auth_header(user))
    assert resp.status_code == 200, resp.text
    return [item for item in resp.json()["items"] if item["title"] == "新订单发布"]


async def test_booster_sees_broadcast_and_marks_it_read(
    client, db_session, admin_user, booster_user, registered_user
):
    broadcast = await _broadcast(db_session, admin_user["user"]["id"])

    items = await _new_order_items(client, booster_user)
    assert len(items) == 1
    item = items[0]
    assert item["id"] == -broadcast.id
    assert item["ref_id"] == broadcast.order_id
    assert item["is_read"] is False
    count = (await client.get("/notifications/unread-count", headers=auth_header(booster_user))).json()
    assert count["count"] == 1

    # 老板（USER）看不到新单广播
    assert await _new_order_items(client, registered_user) == []

    read = await client.post(f"/notifications/{item['id']}/read", headers=auth_header(booster_user))
    assert read.status_code == 200, read.text
    assert read.json()["is_read"] is True
    again = await client.post(f"/notifications/{item['id']}/read", headers=auth_header(booster_user))
    assert again.status_code == 200
    rows = (await db_session.execute(select(func.count(OrderBroadcastRead.id)))).scalar()
    assert rows == 1

    items = await _new_order_items(client, booster_user)
    assert items[0]["is_read"] is True
    count = (await client.get("/notifications/unread-count", headers=auth_header(booster_user))).json()
    assert count["count"] == 0

    # 老板不能把广播标成已读（不可见即 404）
    denied = await client.post(f"/notifications/{item['id']}/read", headers=auth_header(registered_user))
    assert denied.status_code == 404


async def test_read_all_moves_cursor_and_unread_window_expires(
    client, db_session, admin_user, booster_user
):
    publisher_id = admin_user["user"]["id"]
    fresh = await _broadcast(db_session, publisher_id, age_minutes=1)
    stale = await _broadcast(db_session, publisher_id, age_minutes=120)

    items = {item["id"]: item for item in await _new_order_items(client, booster_user)}
    assert items[-fresh.id]["is_read"] is False
    # 超过 60 分钟的新单提醒视为已读，不堆在角标里
    assert items[-stale.id]["is_read"] is True

    resp = await client.post("/notifications/read-all", headers=auth_header(booster_user))
    assert resp.status_code == 200
    assert resp.json()["count"] == 1
    count = (await client.get("/notifications/unread-count", headers=auth_header(booster_user))).json()
    assert count["count"] == 0

    newer = await _broadcast(db_session, publisher_id)
    items = {item["id"]: item for item in await _new_order_items(client, booster_user)}
    assert items[-newer.id]["is_read"] is False


async def test_product_and_ace_scoping(client, db_session, admin_user, booster_user):
    publisher_id = admin_user["user"]["id"]
    category = ProductCategory(name="手游")
    db_session.add(category)
    await db_session.flush()
    product = Product(title="机密", category_id=category.id)
    other = Product(title="绝密", category_id=category.id)
    db_session.add_all([product, other])
    await db_session.flush()
    db_session.add(BoosterProduct(booster_id=booster_user["user"]["id"], product_id=product.id))
    await db_session.commit()

    visible = await _broadcast(db_session, publisher_id, product_id=product.id)
    not_selected = await _broadcast(db_session, publisher_id, product_id=other.id)
    needs_ace = await _broadcast(db_session, publisher_id, product_id=product.id, requires_ace=True)

    ids = {item["id"] for item in await _new_order_items(client, booster_user)}
    assert -visible.id in ids
    assert -not_selected.id not in ids
    assert -needs_ace.id not in ids

    booster = await db_session.get(User, booster_user["user"]["id"])
    booster.booster_level = "ACE"
    await db_session.commit()
    ids = {item["id"] for item in await _new_order_items(client, booster_user)}
    assert -needs_ace.id in ids


async def test_pagination_merges_personal_and_broadcast_items(
    client, db_session, admin_user, booster_user
):
    from app.api.notification_utils import notify_user
    from app.models.notification import NotificationType

    publisher_id = admin_user["user"]["id"]
    for _ in range(3):
        await _broadcast(db_session, publisher_id)
    for index in range(3):
        await notify_user(
            db_session,
            user_id=booster_user["user"]["id"],
            type=NotificationType.ORDER_DELIVERED,
            title=f"个人通知{index}",
            content="x",
            link="/orders/1",
        )
    await db_session.commit()

    seen = []
    for page in (1, 2, 3):
        resp = await client.get(
            "/notifications",
            params={"page": page, "page_size": 2},
            headers=auth_header(booster_user),
        )
        body = resp.json()
        assert body["total"] == 6
        seen += [item["id"] for item in body["items"]]
    assert len(seen) == 6 and len(set(seen)) == 6
    assert sum(1 for i in seen if i < 0) == 3


async def test_expired_broadcasts_are_cleaned_up_with_reads(db_session, admin_user, booster_user):
    broadcast = await _broadcast(db_session, admin_user["user"]["id"])
    db_session.add(
        OrderBroadcastRead(broadcast_id=broadcast.id, user_id=booster_user["user"]["id"], read_at=_now())
    )
    broadcast.created_at = _now() - timedelta(days=5)
    await db_session.commit()

    await cleanup_expired_notifications(db_session, retention_days=2, batch_size=100)
    assert (await db_session.execute(select(func.count(OrderBroadcast.id)))).scalar() == 0
    assert (await db_session.execute(select(func.count(OrderBroadcastRead.id)))).scalar() == 0


async def test_admin_publisher_and_disabled_users_do_not_see_broadcast(
    client, db_session, admin_user, booster_user
):
    await _broadcast(db_session, admin_user["user"]["id"])
    assert await _new_order_items(client, admin_user) == []
    booster = await db_session.get(User, booster_user["user"]["id"])
    assert booster.role == UserRole.BOOSTER
    booster.can_accept = False
    await db_session.commit()
    assert await _new_order_items(client, booster_user) == []


async def test_deep_pagination_is_complete_and_ordered(
    client, db_session, admin_user, booster_user
):
    """跨越归并段与深页的分页：不重、不漏、按时间倒序（深页直接映射 offset）。"""
    from app.models.notification import Notification, NotificationType

    publisher_id = admin_user["user"]["id"]
    booster_id = booster_user["user"]["id"]
    now = _now()
    for minutes in (5, 30, 90):
        await _broadcast(db_session, publisher_id, age_minutes=minutes)
    # 个人通知：一部分比最老的广播新，大部分更早（最多 20 天前）
    for index in range(27):
        db_session.add(
            Notification(
                user_id=booster_id,
                type=NotificationType.ORDER_DELIVERED,
                title=f"个人{index}",
                content="x",
                link="/orders/1",
                is_read=index % 2 == 0,
                created_at=now - timedelta(minutes=index * 7 + 1) - timedelta(days=index // 9),
            )
        )
    await db_session.commit()

    seen, stamps = [], []
    for page in range(1, 8):
        resp = await client.get(
            "/notifications",
            params={"page": page, "page_size": 5},
            headers=auth_header(booster_user),
        )
        body = resp.json()
        assert body["total"] == 30
        seen += [item["id"] for item in body["items"]]
        stamps += [item["created_at"] for item in body["items"]]
    assert len(seen) == 30 and len(set(seen)) == 30
    assert stamps == sorted(stamps, reverse=True)
