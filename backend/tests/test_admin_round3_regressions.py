"""Real MySQL regressions for historical finance and concurrent publish grants."""

import asyncio
import csv
import io
from datetime import date, datetime
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.endpoints.admin_users import bulk_update_publish_permission
from app.models import Order, PlatformIncome, User, UserRole, Wallet, WalletTransaction
from app.models.publish_permission_request import PublishPermissionRequest, PublishPermissionStatus
from app.models.wallet import WalletTransactionType as T
from app.schemas.admin_users import BulkPublishPermissionRequest
from app.services import finance_report_service, publish_permission_service
from tests.conftest import _engine


async def _users(db):
    users = [User(id=i, email=f"r3-{i}@example.invalid", username=f"R3User{i}",
                  hashed_password="unused", role=role, can_publish=False)
             for i, role in [(1, UserRole.ADMIN), (2, UserRole.BOOSTER), (3, UserRole.USER)]]
    db.add_all(users)
    await db.flush()
    return users


async def test_finance_history_survives_role_changes(db_session):
    admin, booster, boss = await _users(db_session)
    db_session.add_all([Wallet(id=1, user_id=1, available_balance=7),
                        Wallet(id=2, user_id=2, available_balance=90)])
    orders = [Order(id=i, user_id=3 if escrow else 1, game_name="test", current_rank="a",
                    target_rank="b", price=100, requires_escrow=escrow)
              for i, escrow in [(1, True), (2, False), (3, None)]]
    db_session.add_all(orders)
    await db_session.flush()
    now = datetime(2026, 12, 2, 1)
    for order_id, amount in [(1, 90), (2, 80), (3, 5)]:
        db_session.add(WalletTransaction(wallet_id=2, type=T.ORDER_INCOME, order_id=order_id,
                                        amount=amount, balance_before=0, balance_after=amount, created_at=now))
    db_session.add_all([
        WalletTransaction(wallet_id=1, type=T.ADMIN_ADJUST, amount=7, balance_before=0, balance_after=7, created_at=now),
        WalletTransaction(wallet_id=2, type=T.RECHARGE, amount=50, balance_before=90, balance_after=140, created_at=now),
        PlatformIncome(order_id=1, booster_id=2, amount=10, source="SERVICE_FEE", created_at=now),
    ])
    await db_session.commit()
    before = await finance_report_service.platform_summary(db_session, start=date(2026, 12, 2), end=date(2026, 12, 2))
    for user in (booster, boss):
        user.role = UserRole.ADMIN
    await db_session.commit()
    after = await finance_report_service.platform_summary(db_session, start=date(2026, 12, 2), end=date(2026, 12, 2))
    assert before["rows"] == after["rows"]
    assert after["totals"]["booster_income"] == Decimal("95")
    assert after["totals"]["platform_income"] == Decimal("10")
    assert after["totals"]["adjust_in"] == Decimal("7")
    assert after["totals"]["recharge"] == Decimal("50")
    assert before["snapshot"]["available_total"] == Decimal("90")
    assert after["snapshot"]["available_total"] == Decimal("0")
    assert finance_report_service.to_csv(before["rows"], finance_report_service.SUMMARY_CSV_HEADERS, before["totals"]) == finance_report_service.to_csv(after["rows"], finance_report_service.SUMMARY_CSV_HEADERS, after["totals"])
    for value in ["=1+1", " +1+1", "-1+1", "@SUM(1)", "\t=1+1", "\n=1+1"]:
        exported = finance_report_service.to_csv([{"name": value}], [("name", "name")])
        assert list(csv.reader(io.StringIO(exported)))[1][0].startswith("'")


@pytest.mark.parametrize("scope", ["selected", "all_non_admin"])
@pytest.mark.parametrize("first", ["review", "bulk"])
async def test_review_and_bulk_grant_serialize_without_deadlock(db_session, monkeypatch, scope, first):
    admin, target, _ = await _users(db_session)
    db_session.add(PublishPermissionRequest(id=1, user_id=target.id))
    await db_session.commit()
    locked, contender = asyncio.Event(), asyncio.Event()

    async def no_notification(*args, **kwargs):
        pass
    monkeypatch.setattr("app.api.notification_utils.notify_user", no_notification)

    class CoordinatedSession(AsyncSession):
        async def execute(self, statement, *args, **kwargs):
            name = asyncio.current_task().get_name()
            # Pause immediately after the first operation's administrator lock.
            is_guard = getattr(statement, "is_select", False) and getattr(statement, "_for_update_arg", None) is not None and "users.is_active" in str(statement)
            if is_guard and name != first:
                contender.set()
            result = await super().execute(statement, *args, **kwargs)
            if is_guard and name == first:
                locked.set()
                await asyncio.wait_for(contender.wait(), 5)
            return result

    factory = async_sessionmaker(_engine, class_=CoordinatedSession, expire_on_commit=False)
    async def work(name):
        async with factory() as db:
            try:
                if name == "review":
                    await publish_permission_service.review(db, admin, 1, "approve", None)
                else:
                    await bulk_update_publish_permission(BulkPublishPermissionRequest(scope=scope, user_ids=[2], can_publish=True), db, admin)
                await db.commit()
                return 200
            except HTTPException as error:
                await db.rollback()
                return error.status_code
    task = asyncio.create_task(work(first), name=first)
    other = "bulk" if first == "review" else "review"
    tasks = [task]
    try:
        await asyncio.wait_for(locked.wait(), 5)
        tasks.append(asyncio.create_task(work(other), name=other))
        results = await asyncio.wait_for(asyncio.gather(*tasks), 10)
    finally:
        for pending in tasks:
            if not pending.done():
                pending.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    assert results == ([200, 200] if first == "review" else [200, 409])
    db_session.expire_all()
    request = await db_session.get(PublishPermissionRequest, 1)
    assert request.status == PublishPermissionStatus.APPROVED
    assert (await db_session.get(User, 2)).can_publish is True


@pytest.mark.parametrize("change", ["banned", "resolved", "disabled_admin"])
async def test_review_refreshes_cached_permission_and_pending_state(db_session, monkeypatch, change):
    admin, target, _ = await _users(db_session)
    request = PublishPermissionRequest(id=1, user_id=2)
    db_session.add(request)
    await db_session.commit()
    # Keep the old ORM identities cached while another transaction changes them.
    async with async_sessionmaker(_engine)() as other:
        if change == "banned":
            await other.execute(update(User).where(User.id == 2).values(publish_banned=True))
        elif change == "resolved":
            await other.execute(update(PublishPermissionRequest).where(PublishPermissionRequest.id == 1).values(status=PublishPermissionStatus.WITHDRAWN))
        else:
            await other.execute(update(User).where(User.id == 1).values(is_active=False))
        await other.commit()
    with pytest.raises(HTTPException) as error:
        await publish_permission_service.review(db_session, admin, 1, "approve", None)
    assert error.value.status_code == {"banned": 400, "resolved": 409, "disabled_admin": 403}[change]
    await db_session.rollback()
    assert (await db_session.get(User, 2)).can_publish is False
