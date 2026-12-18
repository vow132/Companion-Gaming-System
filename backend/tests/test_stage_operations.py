"""MySQL business checks for recurring acceptance and persistent alerts."""
import asyncio
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models.order import ClaimLifecycleStatus, ClaimStatus, Order, OrderClaim, OrderStatus, PaymentStatus
from app.models.order_after_sale import AfterSaleStatus, OrderAfterSale
from app.models.risk_alert import RiskAlert, RiskAlertAction
from app.models.user import User, UserRole
from app.models.wallet import Wallet, WalletTransaction, WalletTransactionType
from app.models.work_availability import WorkAvailabilityPreference
from app.services import product_service
from app.services import work_availability_service as availability
from app.services.operational_alert_service import collect_user_metrics, get_settings, scan_operational_alerts
from tests.conftest import _session_factory, auth_header

LOCAL = timezone(timedelta(hours=8))


def order_for(user_id, now, **values):
    return Order(user_id=user_id, game_name="王者荣耀", title="运营测试订单", current_rank="钻石", target_rank="王者",
                 price=Decimal("10"), created_at=now - timedelta(minutes=11), **values)


async def setup_booster(db, data, *, auto=True, manual="AVAILABLE", hours=None):
    user = await db.get(User, data["user"]["id"])
    user.work_status = manual
    user.regular_hours = hours or []
    db.add(WorkAvailabilityPreference(user_id=user.id, auto_enabled=auto))
    await db.commit()
    return user


def freeze(monkeypatch, moment):
    fixed = (moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment).astimezone(LOCAL)
    monkeypatch.setattr(availability, "local_now", lambda now=None: fixed)
    monkeypatch.setattr(product_service, "_booster_local_now", lambda: fixed)


@pytest.mark.parametrize("instant,expected", [
    ("2026-12-06T21:59:00", False), ("2026-12-06T22:00:00", True),
    ("2026-12-07T00:00:00", True), ("2026-12-07T01:59:59", True), ("2026-12-07T02:00:00", False),
])
async def test_automatic_boundary_matches_directory_and_candidate_sql(client, db_session, booster_user, admin_user, monkeypatch, instant, expected):
    user = await setup_booster(db_session, booster_user, hours=[{"weekday": 6, "start": "22:00", "end": "02:00"}])
    freeze(monkeypatch, datetime.fromisoformat(instant).replace(tzinfo=LOCAL))
    state = await client.get("/work-availability", headers=auth_header(booster_user))
    assert state.status_code == 200, state.text
    assert state.json()["can_accept_now"] is expected
    status = "AVAILABLE" if expected else "RESTING"
    directory = await client.get("/boosters", params={"work_status": status})
    assert directory.status_code == 200, directory.text
    assert directory.json()["total"] == 1
    assert directory.json()["items"][0]["work_status"] == status
    candidates = await client.get("/orders/designation-candidates", params={"q": user.username}, headers=auth_header(admin_user))
    assert candidates.status_code == 200, candidates.text
    assert candidates.json()["results"][0]["can_accept"] is expected


async def test_no_schedule_and_manual_rest_override_automatic_without_mutating_orders(client, db_session, booster_user, admin_user, monkeypatch):
    user = await setup_booster(db_session, booster_user)
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    order = order_for(admin_user["user"]["id"], now, status=OrderStatus.LOCKED, booster_id=user.id, claimed_count=1)
    db_session.add(order)
    await db_session.flush()
    claim = OrderClaim(order_id=order.id, booster_id=user.id)
    db_session.add(claim)
    await db_session.commit()
    result = await client.get("/work-availability", headers=auth_header(booster_user))
    assert result.json()["reason"] == "NO_SCHEDULE"
    changed = await client.put("/work-availability", json={"manual_status": "RESTING", "regular_hours": [{"weekday": 0, "start": "09:00", "end": "18:00"}]}, headers=auth_header(booster_user))
    assert changed.status_code == 200, changed.text
    freeze(monkeypatch, datetime(2026, 12, 7, 10, tzinfo=LOCAL))
    state = (await client.get("/work-availability", headers=auth_header(booster_user))).json()
    assert state["reason"] == "MANUAL_RESTING" and not state["can_accept_now"]
    await db_session.refresh(order)
    await db_session.refresh(claim)
    assert order.status == OrderStatus.LOCKED and claim.status == ClaimLifecycleStatus.CLAIMED
    disabled = await client.put("/work-availability", json={"auto_enabled": False, "manual_status": "BUSY"}, headers=auth_header(booster_user))
    assert disabled.json()["effective_status"] == "BUSY" and disabled.json()["can_accept_now"]


async def test_operator_ban_overrides_schedule_and_nonbooster_cannot_set_preference(client, db_session, booster_user, registered_user, monkeypatch):
    user = await setup_booster(db_session, booster_user, hours=[{"weekday": 0, "start": "09:00", "end": "18:00"}])
    user.can_accept = False
    await db_session.commit()
    freeze(monkeypatch, datetime(2026, 12, 7, 10, tzinfo=LOCAL))
    state = (await client.get("/work-availability", headers=auth_header(booster_user))).json()
    assert state["reason"] == "OPERATOR_RESTRICTED" and not state["can_accept_now"]
    response = await client.put("/work-availability", json={"auto_enabled": True}, headers=auth_header(registered_user))
    assert response.status_code == 403
    for bad in [{"regular_hours": [{"weekday": 0, "start": "10:00", "end": "10:00"}]},
                {"regular_hours": [{"weekday": 6, "start": "23:00", "end": "01:00"}, {"weekday": 0, "start": "00:30", "end": "02:00"}]},
                {"user_id": registered_user["user"]["id"], "auto_enabled": True}]:
        assert (await client.put("/work-availability", json=bad, headers=auth_header(booster_user))).status_code == 422


async def test_directory_uses_one_clock_for_filter_and_cards_at_schedule_boundary(client, db_session, booster_user, monkeypatch):
    await setup_booster(db_session, booster_user, hours=[{"weekday": 0, "start": "09:00", "end": "18:00"}])
    clocks = iter([datetime(2026, 12, 7, 17, 59, 59, tzinfo=LOCAL), datetime(2026, 12, 7, 18, tzinfo=LOCAL)])
    monkeypatch.setattr(product_service, "_booster_local_now", lambda: next(clocks))
    response = await client.get("/boosters", params={"work_status": "AVAILABLE", "available_now": True})
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["work_status"] == "AVAILABLE"


async def test_real_accept_and_designated_create_reject_outside_schedule_then_accept_inside(client, db_session, booster_user, admin_user, monkeypatch):
    user = await setup_booster(db_session, booster_user, hours=[{"weekday": 0, "start": "09:00", "end": "18:00"}])
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    order = order_for(admin_user["user"]["id"], now)
    db_session.add(order)
    await db_session.commit()
    order_id = order.id
    freeze(monkeypatch, datetime(2026, 12, 7, 18, tzinfo=LOCAL))
    rejected = await client.put(f"/orders/{order.id}/accept", headers=auth_header(booster_user))
    assert rejected.status_code == 403 and "常驻时段" in rejected.text
    created = await client.post("/orders/create", json={"game_name": "王者荣耀", "title": "指定时段测试", "price": "10", "designated_booster_id": user.id}, headers=auth_header(admin_user))
    assert created.status_code == 400 and "常驻时段" in created.text
    assert await db_session.scalar(select(func.count(OrderClaim.id))) == 0
    await db_session.rollback()
    freeze(monkeypatch, datetime(2026, 12, 7, 9, tzinfo=LOCAL))
    accepted = await client.put(f"/orders/{order_id}/accept", headers=auth_header(booster_user))
    assert accepted.status_code == 200, accepted.text
    assert await db_session.scalar(select(func.count(OrderClaim.id))) == 1


async def test_idle_alert_dedup_close_recovery_and_new_episode(client, db_session, admin_user):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    order = order_for(admin_user["user"]["id"], now, max_claims=3, claimed_count=1, status=OrderStatus.LOCKED)
    db_session.add(order)
    await db_session.commit()
    first = await client.post("/admin/operational-alerts/scan", headers=auth_header(admin_user))
    assert first.status_code == 200, first.text
    assert first.json()["created"] == 1
    assert (await client.post("/admin/operational-alerts/scan", headers=auth_header(admin_user))).json()["created"] == 0
    alerts = (await client.get("/admin/operational-alerts", headers=auth_header(admin_user))).json()["items"]
    assert len(alerts) == 1 and alerts[0]["snapshot"]["reason"] == "REMAINING_SLOTS"
    assert alerts[0]["snapshot"]["remaining_slots"] == 2
    alert_id = alerts[0]["id"]
    handled = await client.post(f"/admin/operational-alerts/{alert_id}/handle", json={"action": "CLOSE", "note": "已联系发布人"}, headers=auth_header(admin_user))
    assert handled.status_code == 200 and handled.json()["status"] == "CLOSED"
    assert (await client.post("/admin/operational-alerts/scan", headers=auth_header(admin_user))).json()["reopened"] == 0
    order.claim_status = ClaimStatus.FULL
    order.claimed_count = 3
    await db_session.commit()
    recovered = await client.post("/admin/operational-alerts/scan", headers=auth_header(admin_user))
    assert recovered.json()["recovered"] == 1
    order.claim_status = ClaimStatus.OPEN
    order.claimed_count = 1
    await db_session.commit()
    repeated = await client.post("/admin/operational-alerts/scan", headers=auth_header(admin_user))
    assert repeated.json()["reopened"] == 1
    history = (await client.get(f"/admin/operational-alerts/{alert_id}/actions", headers=auth_header(admin_user))).json()["items"]
    assert [row["action"] for row in history] == ["REOPENED", "RECOVERED", "CLOSE", "TRIGGERED"]
    assert history[2]["actor_id"] == admin_user["user"]["id"]
    assert history[2]["note"] == "已联系发布人"


async def test_cancelled_closed_full_archived_and_expired_orders_do_not_alert(db_session, admin_user):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    values = [{"status": OrderStatus.CANCELLED}, {"claim_status": ClaimStatus.CLOSED}, {"claim_status": ClaimStatus.FULL},
              {"max_claims": 1, "claimed_count": 1}, {"is_archived": True}, {"deadline": now}, {"created_at": now - timedelta(minutes=9)}]
    for value in values:
        created = value.pop("created_at", now - timedelta(minutes=11))
        order = order_for(admin_user["user"]["id"], now, **value)
        order.created_at = created
        db_session.add(order)
    await db_session.commit()
    result = await scan_operational_alerts(db_session, now=now)
    assert result["created"] == 0


async def test_multiple_worker_scans_create_exactly_one_event_and_action(db_session, admin_user):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    db_session.add(order_for(admin_user["user"]["id"], now))
    await db_session.commit()
    async def scan_worker():
        async with _session_factory() as db:
            result = await scan_operational_alerts(db, now=now)
            await db.commit()
            return result
    results = await asyncio.gather(scan_worker(), scan_worker(), scan_worker())
    assert sum(row["created"] for row in results) == 1
    assert await db_session.scalar(select(func.count(RiskAlert.id))) == 1
    assert await db_session.scalar(select(func.count(RiskAlertAction.id))) == 1


async def test_metrics_use_distinct_order_denominators_actual_refunds_and_recorded_disputes(db_session, admin_user, booster_user):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    publisher = admin_user["user"]["id"]
    booster = booster_user["user"]["id"]
    another = User(email="risk-other@test.local", username="RiskOther", hashed_password="test", role=UserRole.BOOSTER)
    db_session.add(another)
    await db_session.flush()
    orders = []
    for index in range(10):
        row = order_for(publisher, now, status=OrderStatus.CANCELLED if index < 3 else OrderStatus.COMPLETED,
                        payment_status=PaymentStatus.REFUNDED if index == 0 else PaymentStatus.PAID)
        db_session.add(row)
        orders.append(row)
    # An old order must not increase any numerator/denominator.
    old = order_for(publisher, now, status=OrderStatus.CANCELLED)
    old.created_at = now - timedelta(days=31)
    db_session.add(old)
    await db_session.flush()
    for row in orders:
        db_session.add(OrderClaim(order_id=row.id, booster_id=booster, status=ClaimLifecycleStatus.SETTLED))
    db_session.add(OrderClaim(order_id=orders[1].id, booster_id=another.id))
    for index in range(3):
        db_session.add(OrderAfterSale(order_id=orders[index].id, requester_id=publisher, booster_id=booster,
            reason="售后测试", status=AfterSaleStatus.REJECTED, created_at=now - timedelta(days=1)))
    # Repeated applications for the same order count once, even when rejected.
    db_session.add(OrderAfterSale(order_id=orders[0].id, requester_id=publisher, booster_id=booster,
        reason="再次申请", status=AfterSaleStatus.CLOSED, created_at=now - timedelta(days=1)))
    wallet = await db_session.scalar(select(Wallet).where(Wallet.user_id == publisher))
    if wallet is None:
        wallet = Wallet(user_id=publisher)
        db_session.add(wallet)
        await db_session.flush()
    db_session.add(WalletTransaction(wallet_id=wallet.id, type=WalletTransactionType.AFTERSALE_REFUND,
        amount=Decimal("1"), balance_before=Decimal("0"), balance_after=Decimal("1"), order_id=orders[1].id, booster_id=another.id))
    await db_session.commit()
    setting = await get_settings(db_session)
    metrics = await collect_user_metrics(db_session, setting, now=now)
    publisher_metric = next(row for row in metrics if row["subject_role"] == "PUBLISHER" and row["subject_id"] == publisher)
    assert publisher_metric["sample_count"] == 10
    assert publisher_metric["cancelled_count"] == 3 and publisher_metric["cancellation_rate"] == 30
    assert publisher_metric["refunded_count"] == 2 and publisher_metric["refund_rate"] == 20
    assert publisher_metric["dispute_count"] == 3
    assert set(publisher_metric["reasons"]) == {"CANCELLATION_RATE", "REFUND_RATE", "DISPUTE_COUNT"}
    booster_metric = next(row for row in metrics if row["subject_role"] == "BOOSTER" and row["subject_id"] == booster)
    # A settled booster is not blamed for the order-level financial result.
    assert booster_metric["refunded_count"] == 0
    assert booster_metric["cancelled_count"] == 0
    low = next(row for row in metrics if row["subject_role"] == "BOOSTER" and row["subject_id"] == another.id)
    assert low["low_sample"] and low["refund_rate"] == 100 and "REFUND_RATE" not in low["reasons"]
    result = await scan_operational_alerts(db_session, now=now)
    assert result["created"] == 2


async def test_operator_can_configure_and_handle_but_normal_user_cannot_read(client, db_session, admin_user, registered_user):
    admin = await db_session.get(User, admin_user["user"]["id"])
    admin.admin_role = "OPERATOR"
    await db_session.commit()
    settings = await client.get("/admin/operational-alerts/settings", headers=auth_header(admin_user))
    assert settings.status_code == 200, settings.text
    payload = {key: value for key, value in settings.json().items() if key != "metric_scope"}
    assert payload["unclaimed_minutes"] == 10 and payload["minimum_sample"] == 10
    payload["unclaimed_minutes"] = 25
    saved = await client.put("/admin/operational-alerts/settings", json=payload, headers=auth_header(admin_user))
    assert saved.status_code == 200 and saved.json()["unclaimed_minutes"] == 25
    payload["minimum_sample"] = 0
    assert (await client.put("/admin/operational-alerts/settings", json=payload, headers=auth_header(admin_user))).status_code == 422
    for route in ["", "/settings", "/metrics", "/1/actions"]:
        assert (await client.get("/admin/operational-alerts" + route, headers=auth_header(registered_user))).status_code == 403
