from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.models.deposit import DepositSetting
from app.models.order import ClaimLifecycleStatus as Status, Order, OrderClaim
from app.models.order_after_sale import OrderAfterSale
from app.models.order_tip import OrderTip
from app.models.platform_income import PlatformIncome
from app.models.user import User
from app.models.wallet import Wallet, WalletTransaction, WalletTransactionType as Tx
from app.services.booster_analytics_service import analytics_window, my_analytics
from tests.conftest import auth_header


def test_calendar_windows_use_utc8_midnight_and_include_today():
    now = datetime(2026, 12, 20, 18, tzinfo=UTC)  # Dec 21, 02:00 UTC+8
    start, end, first, last = analytics_window("7d", now)
    assert start == datetime(2026, 12, 14, 16)
    assert end == datetime(2026, 12, 20, 18)
    assert str(first) == "2026-12-15" and str(last) == "2026-12-21"
    assert analytics_window("month", now)[0] == datetime(2026, 11, 30, 16)
    assert (analytics_window("30d", now)[3] - analytics_window("30d", now)[2]).days == 29


async def test_personal_analytics_cohort_ledger_and_isolation(db_session, booster_user, admin_user):
    booster_id, admin_id = booster_user["user"]["id"], admin_user["user"]["id"]
    now = datetime(2026, 12, 21, 2)
    start = datetime(2026, 12, 14, 16)
    orders = [Order(user_id=admin_id, game_name="王者荣耀", title="统计", current_rank="钻石", target_rank="王者", price=Decimal("100")) for _ in range(5)]
    db_session.add_all(orders)
    await db_session.flush()
    for index, status in enumerate((Status.SETTLED, Status.CANCELLED, Status.CLAIMED, Status.SETTLED, Status.SETTLED)):
        db_session.add(OrderClaim(order_id=orders[index].id, booster_id=admin_id if index == 4 else booster_id,
            status=status, created_at=start - timedelta(seconds=1) if index == 3 else start))
    for _ in range(2):
        db_session.add(OrderAfterSale(order_id=orders[0].id, requester_id=admin_id, booster_id=booster_id, reason="售后", created_at=now))
    wallet = await db_session.scalar(select(Wallet).where(Wallet.user_id == booster_id))
    if wallet is None:
        wallet = Wallet(user_id=booster_id)
        db_session.add(wallet)
        await db_session.flush()
    tip = OrderTip(order_id=orders[0].id, sender_id=admin_id, recipient_id=booster_id,
        sender_name="老板", recipient_name="打手", amount=Decimal("20"), idempotency_key="analytics-tip", fingerprint="f" * 64)
    db_session.add(tip)
    await db_session.flush()
    for kind, amount in ((Tx.ORDER_INCOME, "85"), (Tx.TIP_INCOME, "20"), (Tx.AFTERSALE_DEDUCTION, "-10"), (Tx.WITHDRAWAL_FREEZE, "-900")):
        db_session.add(WalletTransaction(wallet_id=wallet.id, type=kind, amount=Decimal(amount), balance_before=Decimal("1000"),
            balance_after=Decimal("1000"), order_id=orders[0].id, booster_id=booster_id,
            tip_id=tip.id if kind == Tx.TIP_INCOME else None, created_at=now))
    db_session.add_all([PlatformIncome(order_id=orders[0].id, booster_id=booster_id, amount=Decimal("15"), created_at=now),
        PlatformIncome(order_id=orders[4].id, booster_id=admin_id, amount=Decimal("300"), created_at=now)])
    await db_session.commit()
    result = await my_analytics(db_session, booster_id, "7d", now=now)
    assert result["accepted_count"] == 3 and result["completed_count"] == 1
    assert result["cancelled_count"] == 1 and result["after_sale_count"] == 1
    assert result["completion_rate"] == result["cancellation_rate"] == result["after_sale_rate"] == 33.33
    assert result["average_order_price"] == "100.00"
    assert result["order_income"] == "85.00" and result["tip_income"] == "20.00"
    assert result["net_income"] == "95.00" and result["deductions"] == "10.00"
    assert result["service_fee"] == "15.00"
    assert result["service_fee_details"] == [{"source": "SERVICE_FEE", "count": 1, "amount": "15.00"}]


async def test_analytics_endpoint_is_booster_only_and_validates_period(client, booster_user, registered_user):
    response = await client.get("/work-availability/analytics", headers=auth_header(booster_user))
    assert response.status_code == 200, response.text
    assert response.json()["accepted_count"] == 0 and response.json()["completion_rate"] == 0
    assert response.json()["net_income"] == "0.00"
    assert (await client.get("/work-availability/analytics", headers=auth_header(registered_user))).status_code == 403
    assert (await client.get("/work-availability/analytics", params={"period": "all"}, headers=auth_header(booster_user))).status_code == 422


async def test_quota_busy_is_opt_in_reversible_and_matches_public_cards(client, db_session, booster_user, admin_user):
    user = await db_session.get(User, booster_user["user"]["id"])
    user.work_status = "AVAILABLE"
    db_session.add(DepositSetting(id=1, global_booster_quota=1))
    order = Order(user_id=admin_user["user"]["id"], game_name="王者荣耀", title="配额", current_rank="钻石", target_rank="王者", price=Decimal("100"))
    db_session.add(order)
    await db_session.flush()
    claim = OrderClaim(order_id=order.id, booster_id=user.id, status=Status.DELIVERED)
    db_session.add(claim)
    await db_session.commit()
    headers = auth_header(booster_user)
    assert (await client.get("/work-availability", headers=headers)).json()["effective_status"] == "AVAILABLE"
    response = await client.put("/work-availability", json={"auto_busy_at_quota": True}, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["effective_status"] == "BUSY" and response.json()["reason"] == "QUOTA_FULL"
    assert response.json()["remaining_slots"] == 0 and response.json()["manual_status"] == "AVAILABLE"
    cards = await client.get("/boosters", params={"work_status": "BUSY"})
    assert cards.status_code == 200, cards.text
    assert cards.json()["items"][0]["work_status"] == "BUSY"
    claim.settled_at = datetime.now(UTC).replace(tzinfo=None)
    await db_session.commit()
    state = (await client.get("/work-availability", headers=headers)).json()
    assert state["effective_status"] == "AVAILABLE" and state["remaining_slots"] == 1
    assert state["manual_status"] == "AVAILABLE"
