"""Real notification FK locks must not survive into another funding operation."""
import asyncio

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification import Notification, NotificationType
from app.models.order import Order, OrderStatus
from app.models.user import User
from app.services import fund_lock_service, order_tip_service, payout_scheduler
from app.services.connection_manager import get_connection_manager
from app.services.notification_service import NotificationService
from tests import test_order_tips

tip_case = test_order_tips.tip_case


async def test_committed_payout_notification_cannot_deadlock_the_next_order_against_a_tip(
        client, tip_case, db_session, monkeypatch):
    from app.db.session import async_session_factory

    followup = Order(user_id=tip_case["sender"], booster_id=tip_case["recipient"], game_name="local",
                     current_rank="A", target_rank="B", price=10, title="next scheduler order",
                     status=OrderStatus.COMPLETED)
    db_session.add(followup)
    await db_session.commit()
    lower_locked, attempt_followup, release_tip = (asyncio.Event() for _ in range(3))
    original_users = fund_lock_service.lock_fund_users

    async def tip_users(db, user_ids):
        # Pause the real HTTP tip after its lowest User X lock. The notification
        # from the previous committed payout must not hold the recipient's S lock.
        await db.execute(select(User.id).where(User.id == tip_case["sender"]).with_for_update())
        lower_locked.set()
        await release_tip.wait()
        return await original_users(db, user_ids)

    async def funding_users(db, user_ids, **kwargs):
        if db.info.get("notification_followup"):
            attempt_followup.set()
        return await original_users(db, user_ids, **kwargs)

    monkeypatch.setattr(order_tip_service, "lock_fund_users", tip_users)
    monkeypatch.setattr(fund_lock_service, "lock_fund_users", funding_users)
    async with async_session_factory() as funding_db:
        await payout_scheduler._notify_auto_settled(funding_db, tip_case["order"], tip_case["claim"])
        notification_started_funding_transaction = funding_db.in_transaction()
        funding_db.info["notification_followup"] = True

        async def next_order():
            try:
                order = await fund_lock_service.lock_fund_order(funding_db, followup.id)
                await funding_db.commit()
                return order.id
            except Exception as failure:
                await funding_db.rollback()
                return failure

        tip_payload = test_order_tips.payload(tip_case)
        tip = asyncio.create_task(test_order_tips.post_tip(client, tip_case, tip_payload))
        await asyncio.wait_for(lower_locked.wait(), 3)
        next_funding = asyncio.create_task(next_order())
        try:
            await asyncio.wait_for(attempt_followup.wait(), 3)
        finally:
            release_tip.set()
        result = await asyncio.wait_for(asyncio.gather(next_funding, tip, return_exceptions=True), 5)
        assert result[0] == followup.id, result
        assert getattr(result[1], "status_code", None) == 201, result
        assert not notification_started_funding_transaction
    replay = await test_order_tips.post_tip(client, tip_case, tip_payload)
    assert replay.status_code == 201 and replay.json() == result[1].json()
    await db_session.rollback()
    # ref_id is scoped by notification type: order and tip sequences can both
    # contain ID 1. Both notices are valid, independently persisted events.
    payout_notice = (await db_session.scalars(select(Notification).where(
        Notification.user_id == tip_case["recipient"],
        Notification.type == NotificationType.ORDER_CONFIRMED,
        Notification.ref_id == tip_case["order"].id,
    ))).one()
    assert payout_notice.title == "订单已自动结算"
    tip_notice = (await db_session.scalars(select(Notification).where(
        Notification.user_id == tip_case["recipient"],
        Notification.type == NotificationType.SYSTEM_ANNOUNCEMENT,
        Notification.title == "收到订单打赏",
        Notification.ref_id == result[1].json()["id"],
    ))).one()
    assert payout_notice.id != tip_notice.id
    assert await test_order_tips.ledger_counts(db_session) == (1, 2)


async def test_auto_payout_notification_commits_before_websocket_and_leaves_funding_session_clean(
        tip_case, monkeypatch):
    from app.db.session import async_session_factory

    sent = asyncio.Event()
    committed_at_send = []

    async def observe_send(user_id, payload):
        async with async_session_factory() as observer:
            notice = await observer.get(Notification, payload["id"])
            committed_at_send.append(notice is not None and notice.user_id == user_id)
        sent.set()

    monkeypatch.setattr(get_connection_manager(), "send_notification", observe_send)
    async with async_session_factory() as funding_db:
        await payout_scheduler._notify_auto_settled(funding_db, tip_case["order"], tip_case["claim"])
        await asyncio.wait_for(sent.wait(), 3)
        assert committed_at_send == [True]
        assert not funding_db.in_transaction()


async def test_failed_notification_commit_rolls_back_notice_and_discards_websocket_hooks(
        tip_case, monkeypatch):
    from app.db.session import async_session_factory

    original_create = NotificationService.create
    original_commit = AsyncSession.commit
    notification_sessions = set()
    pushed = []

    async def create_notice(self, **kwargs):
        notification_sessions.add(self.db)
        return await original_create(self, **kwargs)

    async def fail_commit(self):
        if self in notification_sessions:
            raise RuntimeError("notification commit failed")
        return await original_commit(self)

    async def observe_push(*args):
        pushed.append(True)

    monkeypatch.setattr(NotificationService, "create", create_notice)
    monkeypatch.setattr(AsyncSession, "commit", fail_commit)
    monkeypatch.setattr(get_connection_manager(), "send_notification", observe_push)
    async with async_session_factory() as funding_db:
        with pytest.raises(RuntimeError, match="notification commit failed"):
            await payout_scheduler._notify_auto_settled(funding_db, tip_case["order"], tip_case["claim"])
        assert not funding_db.in_transaction()
    async with async_session_factory() as observer:
        assert not (await observer.scalars(select(Notification).where(Notification.ref_id == tip_case["order"].id))).all()
    assert pushed == []
