"""Regression tests covering the December comprehensive audit remediation (#1-#23)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import select

from app.api.endpoints.marketing import InviteRecoveryRequest
from app.main import app
from app.models.admin_governance import AdminGovernanceSetting, FundApproval
from app.models.order import ClaimLifecycleStatus, ClaimStatus, Order, OrderClaim, OrderStatus
from app.models.recharge import RechargeOrder, RechargeStatus
from app.models.user import User, UserRole
from app.models.wallet import Wallet
from app.services import admin_security, deposit_service, recharge_query_service as rqs
from app.services.url_signing import authorize_url
from tests.conftest import auth_header


def _png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (2, 2), "blue").save(buf, format="PNG")
    return buf.getvalue()


def _fake_claim(
    *,
    mode: str | None,
    hours: int | None = None,
    due: datetime | None = None,
    delivered_at: datetime | None = None,
    approved_at: datetime | None = None,
):
    return SimpleNamespace(
        settlement_mode_snapshot=mode,
        settle_hours_snapshot=hours,
        settlement_due_at=due,
        delivered_at=delivered_at,
        approved_at=approved_at,
        settled_at=None,
        status=ClaimLifecycleStatus.DELIVERED,
    )


def _fake_order(*, days: int | None = None, hours: int | None = None):
    return SimpleNamespace(payout_delay_days=days, payout_delay_hours=hours)


# ---------------------------------------------------------------------------
# Pure unit checks (no DB required)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["SUPPORT", "FINANCE"])
@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/services/12/order",
        "/api/v1/uploads/presign",
        "/api/v1/uploads/commit",
    ],
)
async def test_authorize_admin_business_blocks_service_order_and_uploads(role, path):
    admin = SimpleNamespace(id=1, role=UserRole.ADMIN, admin_role=role, token_version=0)
    with pytest.raises(HTTPException) as exc:
        await admin_security.authorize_admin_business(admin, path, "POST", "sid-test")
    assert exc.value.status_code == 403


def test_permitted_fixes_finance_and_operator_routes():
    finance = SimpleNamespace(role=UserRole.ADMIN, admin_role="FINANCE")
    operator = SimpleNamespace(role=UserRole.ADMIN, admin_role="OPERATOR")

    assert admin_security.permitted(finance, "/api/v1/admin/payment/recharges", "GET")
    assert admin_security.permitted(finance, "/api/v1/admin/payment/recharges/5/status", "POST")
    assert admin_security.permitted(finance, "/api/v1/admin/withdrawal-payout/selectable-withdrawals", "GET")
    # Secrets remain SUPER_ADMIN only.
    assert not admin_security.permitted(finance, "/api/v1/admin/payment/settings", "GET")
    assert not admin_security.permitted(finance, "/api/v1/admin/payment/gateways", "POST")

    assert admin_security.permitted(operator, "/api/v1/games/1/logo", "PUT")
    assert admin_security.permitted(operator, "/api/v1/games/1/logo", "DELETE")
    assert admin_security.permitted(operator, "/api/v1/games/bulk-action", "POST")
    assert not admin_security.permitted(finance, "/api/v1/games/1/logo", "PUT")
    assert not admin_security.permitted(operator, "/api/v1/orders/1", "PUT")


def test_is_sensitive_covers_new_high_risk_routes():
    for method, path in (
        ("POST", "/api/v1/admin/users/7/status"),
        ("POST", "/api/v1/admin/withdrawals/7/review"),
        ("POST", "/api/v1/admin/withdrawals/payout-batches/3/export.xls"),
        ("PUT", "/api/v1/admin/deposit/settings"),
        ("PUT", "/api/v1/admin/withdrawal-rule/settings"),
        ("PUT", "/api/v1/admin/withdrawal-category/settings"),
    ):
        assert admin_security.is_sensitive(path, method), f"{method} {path} should require reauth"


def test_order_delay_preserves_timing_on_tier_upgrade():
    delivered = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    order_12h = _fake_order(days=0, hours=12)
    order_24h = _fake_order(days=1, hours=0)

    # Longer AFTER_DELIVERY tier must not lengthen an ORDER_DELAY claim.
    claim = _fake_claim(mode="ORDER_DELAY", delivered_at=delivered)
    longer_tier = SimpleNamespace(threshold=Decimal("100"), settle_hours=48, enabled=True)
    setting_delivery = SimpleNamespace(settlement_mode="AFTER_DELIVERY")
    due = deposit_service.resolve_unsettled_settlement_due(
        claim, longer_tier, setting_delivery, order=order_12h
    )
    assert due == delivered + timedelta(hours=12)
    assert not deposit_service._refresh_claim_settlement_terms(
        claim, longer_tier, setting_delivery, order=order_12h
    )
    assert claim.settlement_mode_snapshot == "ORDER_DELAY"

    # Unapproved AFTER_APPROVAL tier must not strand an ORDER_DELAY claim.
    shorter_tier = SimpleNamespace(threshold=Decimal("100"), settle_hours=12, enabled=True)
    setting_approval = SimpleNamespace(settlement_mode="AFTER_APPROVAL")
    due_approval = deposit_service.resolve_unsettled_settlement_due(
        claim, shorter_tier, setting_approval, order=order_24h
    )
    assert due_approval == delivered + timedelta(hours=24)
    assert not deposit_service._refresh_claim_settlement_terms(
        claim, shorter_tier, setting_approval, order=order_24h
    )
    assert claim.settlement_mode_snapshot == "ORDER_DELAY"

    # Shorter AFTER_DELIVERY tier still shortens the ORDER_DELAY claim.
    due_short = deposit_service.resolve_unsettled_settlement_due(
        claim, shorter_tier, setting_delivery, order=order_24h
    )
    assert due_short == delivered + timedelta(hours=12)
    assert deposit_service._refresh_claim_settlement_terms(
        claim, shorter_tier, setting_delivery, order=order_24h
    )
    assert claim.settlement_mode_snapshot == "AFTER_DELIVERY"
    assert claim.settlement_due_at == delivered + timedelta(hours=12)


@pytest.mark.parametrize("bad_amount", ["Infinity", "-Infinity", "NaN", "1.234"])
def test_invite_recovery_request_rejects_non_finite_or_excess_precision(bad_amount):
    with pytest.raises(ValidationError):
        InviteRecoveryRequest(amount=bad_amount)


def test_cors_allows_and_exposes_custom_headers():
    cors = next(m for m in app.user_middleware if m.cls.__name__ == "CORSMiddleware")
    allow_headers = {h.lower() for h in cors.kwargs["allow_headers"]}
    expose_headers = {h.lower() for h in cors.kwargs["expose_headers"]}
    assert {"idempotency-key", "x-admin-reason"}.issubset(allow_headers)
    assert {"content-disposition", "retry-after", "x-admin-reauth"}.issubset(expose_headers)


def test_order_escrow_amount_prefers_snapshot_over_current_role():
    admin_owner = User(role=UserRole.ADMIN)
    user_owner = User(role=UserRole.USER)
    snapshotted_escrow = Order(
        user_id=1, game_name="G", current_rank="A", target_rank="B",
        price=Decimal("100.00"), max_claims=2, requires_escrow=True,
    )
    snapshotted_escrow.user = admin_owner
    assert snapshotted_escrow.escrow_amount == Decimal("200.00")

    snapshotted_platform = Order(
        user_id=1, game_name="G", current_rank="A", target_rank="B",
        price=Decimal("100.00"), max_claims=2, requires_escrow=False,
    )
    snapshotted_platform.user = user_owner
    assert snapshotted_platform.escrow_amount is None


# ---------------------------------------------------------------------------
# Integration / DB-backed regression checks
# ---------------------------------------------------------------------------


async def test_multiclaim_accept_after_settled_and_cancelled_stays_locked(
    client, db_session, admin_user, registered_user, booster_user,
):
    booster_c = User(
        email="boosterc@example.com", username="BoosterC",
        hashed_password="unused", role=UserRole.BOOSTER, is_active=True, booster_quota=5,
    )
    db_session.add(booster_c)
    db_session.add(Wallet(user_id=registered_user["user"]["id"], available_balance=Decimal("1000.00")))
    await db_session.commit()

    created = await client.post(
        "/orders/create",
        json={
            "game_name": "王者荣耀", "current_rank": "钻石", "target_rank": "王者",
            "price": "100.00", "max_claims": 3,
        },
        headers=auth_header(registered_user),
    )
    assert created.status_code == 201, created.text
    order_id = created.json()["id"]

    order = await db_session.get(Order, order_id)
    # Simulate slot A already settled (order.booster_id = A) and slot B cancelled,
    # leaving status=PENDING while booster_id remains non-null.
    order.booster_id = booster_c.id
    order.claimed_count = 1
    order.status = OrderStatus.PENDING
    order.claim_status = ClaimStatus.OPEN
    db_session.add(
        OrderClaim(
            order_id=order_id,
            booster_id=booster_c.id,
            status=ClaimLifecycleStatus.SETTLED,
            settled_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
    )
    await db_session.commit()

    accepted = await client.put(f"/orders/{order_id}/accept", headers=auth_header(booster_user))
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "LOCKED"

    # Publisher must not unilaterally cancel or edit the order after slot accepted.
    assert (await client.put(f"/orders/{order_id}/cancel", headers=auth_header(registered_user))).status_code == 400
    assert (
        await client.put(
            f"/orders/{order_id}",
            json={"notes": "mid-work tamper"},
            headers=auth_header(registered_user),
        )
    ).status_code == 400


async def test_order_requirement_attachments_frozen_after_accept(
    client, db_session, registered_user, booster_user,
):
    db_session.add(Wallet(user_id=registered_user["user"]["id"], available_balance=Decimal("500.00")))
    await db_session.commit()
    created = await client.post(
        "/orders/create",
        json={"game_name": "王者荣耀", "current_rank": "钻石", "target_rank": "王者", "price": "100.00"},
        headers=auth_header(registered_user),
    )
    order_id = created.json()["id"]
    ok = await client.post(
        f"/orders/{order_id}/attachments",
        files={"attachment": ("req.png", BytesIO(_png_bytes()), "image/png")},
        headers=auth_header(registered_user),
    )
    assert ok.status_code == 201, ok.text
    assert (await client.put(f"/orders/{order_id}/accept", headers=auth_header(booster_user))).status_code == 200
    assert (
        await client.post(
            f"/orders/{order_id}/attachments",
            files={"attachment": ("late.png", BytesIO(_png_bytes()), "image/png")},
            headers=auth_header(registered_user),
        )
    ).status_code == 409
    assert (
        await client.delete(f"/orders/{order_id}/attachments/0", headers=auth_header(registered_user))
    ).status_code == 409


async def test_payout_export_rejects_get_and_requires_reauth(client, admin_user):
    assert (await client.get("/admin/withdrawals/payout-batches/1/export.xls", headers=auth_header(admin_user))).status_code == 405
    admin_security._reauth.clear()
    redis = admin_security.redis_client.get_redis()
    if redis is not None:
        from app.core.security import verify_token

        claims = verify_token(admin_user["access_token"], token_type="access")
        await redis.delete(
            admin_security.redis_client.key(
                "admin_reauth", f"{admin_user['user']['id']}:{claims['sid']}:{claims.get('ver', 0)}"
            )
        )
    denied = await client.post("/admin/withdrawals/payout-batches/1/export.xls", headers=auth_header(admin_user))
    assert denied.status_code == 403 and denied.headers["x-admin-reauth"] == "required"


async def test_large_recharge_status_update_requires_dual_control(client, db_session, admin_user, registered_user):
    db_session.add(AdminGovernanceSetting(id=1, review_threshold=Decimal("100.00"), export_threshold=100, reply_timeout_minutes=15))
    order = RechargeOrder(
        trade_no="RCGDUALCTRL0001", user_id=registered_user["user"]["id"],
        amount=Decimal("500.00"), payment_method="alipay", status=RechargeStatus.PENDING,
    )
    db_session.add(order)
    await db_session.commit()

    resp = await client.post(
        f"/admin/payment/recharges/{order.id}/status",
        json={"status": "SUCCESS", "reason": "人工核实入账"},
        headers=auth_header(admin_user),
    )
    assert resp.status_code == 202, resp.text
    assert resp.json()["action"] == "RECHARGE"
    assert await db_session.scalar(select(FundApproval.id).where(FundApproval.target_id == order.id)) is not None
    await db_session.refresh(order)
    assert order.status == RechargeStatus.PENDING


async def test_gateway_update_requires_secret_when_query_url_changes(client, admin_user):
    headers = auth_header(admin_user)
    created = await client.post(
        "/admin/payment/gateways",
        json={
            "name": "安全网关", "submit_url": "https://pay.example.com/epay",
            "append_submit_php": True, "merchant_id": "1001", "secret_key": "secret-1",
            "alipay_enabled": True, "wxpay_enabled": True, "enabled": True,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    gw_id = created.json()["id"]
    changed = await client.put(
        f"/admin/payment/gateways/{gw_id}",
        json={
            "name": "安全网关", "submit_url": "https://pay.example.com/epay",
            "append_submit_php": True, "merchant_id": "1001",
            "query_url": "https://evil.example.com/api.php",
            "alipay_enabled": True, "wxpay_enabled": True, "enabled": True,
        },
        headers=headers,
    )
    assert changed.status_code == 400


async def test_url_signing_isolates_admin_sub_roles_and_operator_cannot_restrict_admin(
    client, db_session, admin_user,
):
    admin = await db_session.get(User, admin_user["user"]["id"])
    admin.admin_role = "OPERATOR"
    super_admin = User(
        email="super2@example.com", username="Super2",
        hashed_password="unused", role=UserRole.ADMIN, admin_role="SUPER_ADMIN", is_active=True,
    )
    db_session.add(super_admin)
    await db_session.commit()

    assert not await authorize_url(db_session, admin, "/uploads/withdrawals/99/qr.png")
    assert not await authorize_url(db_session, admin, "/uploads/chat/msg.png")
    assert await authorize_url(db_session, super_admin, "/uploads/withdrawals/99/qr.png")
    assert await authorize_url(db_session, super_admin, "/uploads/chat/msg.png")

    resp = await client.post(
        f"/admin/users/{super_admin.id}/restrictions",
        json={"can_publish": False, "reason": "cross-role test"},
        headers=auth_header(admin_user),
    )
    assert resp.status_code == 403


async def test_single_field_payout_delay_zero_and_explicit_null_rejected(client, db_session, registered_user):
    db_session.add(Wallet(user_id=registered_user["user"]["id"], available_balance=Decimal("500.00")))
    await db_session.commit()
    created = await client.post(
        "/orders/create",
        json={"game_name": "王者荣耀", "current_rank": "钻石", "target_rank": "王者", "price": "100.00"},
        headers=auth_header(registered_user),
    )
    order_id = created.json()["id"]
    assert (
        await client.put(f"/orders/{order_id}", json={"payout_delay_days": 0}, headers=auth_header(registered_user))
    ).status_code == 422
    assert (
        await client.put(f"/orders/{order_id}", json={"game_name": None}, headers=auth_header(registered_user))
    ).status_code == 422


async def test_after_sale_invalid_status_returns_400_and_notifications_page_capped(
    client, registered_user, admin_user,
):
    assert (
        await client.get("/after-sales/mine?status=INVALID", headers=auth_header(registered_user))
    ).status_code == 400
    assert (
        await client.get("/admin/after-sales?status=INVALID", headers=auth_header(admin_user))
    ).status_code == 400
    assert (
        await client.get("/notifications?page=201", headers=auth_header(registered_user))
    ).status_code == 422


async def test_sync_pending_recharges_commits_per_order_and_isolates_rollback(monkeypatch):
    events: list[str] = []

    class _FakeSession:
        def __init__(self, rows):
            self._rows = rows

        async def execute(self, stmt):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: list(self._rows)))

        async def get(self, model, oid):
            return next((r for r in self._rows if r.id == oid), None)

        async def commit(self):
            events.append("commit")

        async def rollback(self):
            events.append("rollback")

    o1 = RechargeOrder(id=1, trade_no="T1", user_id=1, amount=Decimal("10.00"), payment_method="alipay", status=RechargeStatus.PENDING, gateway_id=1)
    o2 = RechargeOrder(id=2, trade_no="T2", user_id=1, amount=Decimal("10.00"), payment_method="alipay", status=RechargeStatus.PENDING, gateway_id=1)

    async def fake_gw(db, gid):
        return SimpleNamespace(id=1, enabled=True)

    async def fake_sync(db, order):
        if order.id == 1:
            events.append("sync1-paid")
            return rqs.QueryResult(rqs.QueryOutcome.PAID, "ok")
        events.append("sync2-boom")
        raise RuntimeError("db glitch")

    monkeypatch.setattr(rqs, "_load_gateway", fake_gw)
    monkeypatch.setattr(rqs, "sync_recharge_order", fake_sync)
    summary = await rqs.sync_pending_recharges(_FakeSession([o1, o2]))
    assert summary["paid"] == 1 and summary["errors"] == 1
    assert events == ["commit", "sync1-paid", "commit", "sync2-boom", "rollback"]
