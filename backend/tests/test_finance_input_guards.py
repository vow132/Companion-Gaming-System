"""Payment-query identity and withdrawal amount regressions."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.main import app
from app.models.recharge import RechargeStatus
from app.models.user import UserRole
from app.models.wallet import WalletTransaction
from app.models.withdrawal import WithdrawalRequest
from app.schemas.wallet import WithdrawalCreateRequest
from app.services import recharge_query_service
from app.services.wallet_service import WalletService
from tests.conftest import auth_header
from tests.test_recharge_query import _gateway, _ok_payload, _order, _patch_client, _recorder


@pytest.mark.parametrize("identity", [
    {"out_trade_no": "OTHER_ORDER"},
    {"pid": 54321},
    {"pid": "54321"},
])
async def test_wrong_gateway_query_identity_does_not_credit_wallet(
    identity, monkeypatch, db_session, registered_user,
):
    """Another paid order/merchant at the same amount must never be credited."""
    gateway = _gateway()
    order = _order(user_id=registered_user["user"]["id"])
    db_session.add(gateway)
    await db_session.flush()
    db_session.add(order)
    await db_session.flush()
    handler, _ = _recorder(_ok_payload(**identity))
    _patch_client(monkeypatch, handler)

    result = await recharge_query_service.sync_recharge_order(db_session, order)

    assert result.outcome is recharge_query_service.QueryOutcome.ERROR
    assert order.status is RechargeStatus.PENDING
    assert await db_session.scalar(select(func.count(WalletTransaction.id)).where(
        WalletTransaction.recharge_order_id == order.id,
    )) == 0


@pytest.mark.parametrize("identity", [
    {"pid": "12345"},
    {"pid": None, "out_trade_no": None},
    {"pid": "", "out_trade_no": ""},
    "omitted",
])
async def test_legacy_query_identity_fields_keep_successful_payment_compatible(
    identity, monkeypatch, db_session, registered_user,
):
    """Older gateways may omit identity fields; normal payment still completes."""
    gateway = _gateway()
    order = _order(user_id=registered_user["user"]["id"])
    db_session.add(gateway)
    await db_session.flush()
    db_session.add(order)
    await db_session.flush()
    payload = _ok_payload(**identity) if isinstance(identity, dict) else _ok_payload()
    if identity == "omitted":
        payload.pop("pid")
        payload.pop("out_trade_no")
    handler, _ = _recorder(payload)
    _patch_client(monkeypatch, handler)

    result = await recharge_query_service.sync_recharge_order(db_session, order)

    assert result.outcome is recharge_query_service.QueryOutcome.PAID
    assert order.status is RechargeStatus.SUCCESS
    assert await db_session.scalar(select(WalletTransaction.amount).where(
        WalletTransaction.recharge_order_id == order.id,
    )) == Decimal("1000.00")


@pytest.mark.parametrize("amount", ["1e1000", "10000000000", "999999999999"])
async def test_oversized_withdrawal_amount_returns_422_without_persisting(amount, booster_user, db_session):
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test/api/v1",
    ) as client:
        response = await client.post("/withdrawals", headers=auth_header(booster_user), json={
            "amount": amount, "channel": "ALIPAY", "account_name": "张三", "account_no": "13800000000",
        })
    assert response.status_code == 422, response.text
    assert await db_session.scalar(select(func.count(WithdrawalRequest.id))) == 0


class _NoDatabase:
    def __getattr__(self, name):
        raise AssertionError(f"Invalid amount must be rejected before database access: {name}")


@pytest.mark.parametrize("amount", ["1e1000", "10000000000", "NaN", "Infinity", "broken", "1.0001"])
async def test_direct_withdrawal_service_rejects_invalid_amount_before_database(amount):
    user = SimpleNamespace(id=1, role=UserRole.BOOSTER)
    with pytest.raises(HTTPException) as error:
        await WalletService(_NoDatabase()).create_withdrawal(
            user, amount=amount, channel="ALIPAY", account_name="张三", account_no="13800000000",
        )
    assert error.value.status_code == 400


@pytest.mark.parametrize("amount", ["1", "40.00", "9999999999"])
def test_whole_yuan_withdrawal_within_ledger_precision_is_accepted(amount):
    validated = WithdrawalCreateRequest(
        amount=amount, channel="ALIPAY", account_name="张三", account_no="13800000000",
    )
    assert validated.amount == Decimal(amount)
