"""A lost booster role must neither trap owned deposits nor release refund reserves."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from app.models.order import ClaimLifecycleStatus, Order, OrderClaim, OrderStatus
from app.models.order_after_sale import OrderAfterSale
from app.models.wallet import Wallet
from tests.conftest import auth_header


async def _deposit_and_downgrade(client, admin_user, booster_user):
    uid = booster_user["user"]["id"]
    deposited = await client.post(f"/admin/users/{uid}/adjust-deposit", headers=auth_header(admin_user),
                                  json={"delta": 100, "remark": "legacy deposit fixture"})
    assert deposited.status_code == 200, deposited.text
    downgraded = await client.patch(f"/admin/users/{uid}", headers=auth_header(admin_user), json={"role": "USER"})
    assert downgraded.status_code == 200, downgraded.text
    login = await client.post("/auth/login", json={"email": "booster@example.com", "password": "BoostPass123"})
    assert login.status_code == 200, login.text
    assert login.json()["user"]["role"] == "USER"
    return login.json()


def _order(publisher_id):
    return Order(user_id=publisher_id, title="legacy claim", game_name="fixture", price=Decimal("100"),
                 current_rank="A", target_rank="B", max_claims=1, claimed_count=1, status=OrderStatus.COMPLETED)


async def test_customer_without_legacy_deposit_is_denied_without_creating_wallet(client, registered_user, db_session):
    uid = registered_user["user"]["id"]
    assert await db_session.scalar(select(Wallet.id).where(Wallet.user_id == uid)) is None
    headers = auth_header(registered_user)
    assert (await client.get("/wallet/deposit", headers=headers)).status_code == 403
    assert (await client.post("/wallet/deposit/out", headers=headers, json={"amount": 1})).status_code == 403
    assert (await client.post("/wallet/deposit/in", headers=headers, json={"amount": 1})).status_code == 403
    await db_session.rollback()
    assert await db_session.scalar(select(Wallet.id).where(Wallet.user_id == uid)) is None


async def test_downgraded_owner_can_only_return_existing_deposit(client, admin_user, booster_user, db_session):
    legacy = await _deposit_and_downgrade(client, admin_user, booster_user)
    headers = auth_header(legacy)
    overview = await client.get("/wallet/deposit", headers=headers)
    assert overview.status_code == 200, overview.text
    assert overview.json()["return_only"] and not overview.json()["can_deposit"]
    assert overview.json()["tiers"] == [] and overview.json()["can_return"]
    assert (await client.post("/wallet/deposit/in", headers=headers, json={"amount": 1})).status_code == 403
    assert (await client.get("/orders/my-quota", headers=headers)).status_code == 403
    for amount in (60, 40):
        returned = await client.post("/wallet/deposit/out", headers=headers, json={"amount": amount})
        assert returned.status_code == 201, returned.text
    assert (await client.get("/wallet/deposit", headers=headers)).status_code == 403
    wallet = await db_session.scalar(select(Wallet).where(Wallet.user_id == legacy["user"]["id"]))
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("100") and wallet.deposit_balance == 0


async def test_legacy_return_keeps_unfinished_claim_gate(client, admin_user, booster_user, db_session):
    legacy = await _deposit_and_downgrade(client, admin_user, booster_user)
    order = _order(admin_user["user"]["id"])
    order.status = OrderStatus.LOCKED
    db_session.add(order)
    await db_session.flush()
    db_session.add(OrderClaim(order_id=order.id, booster_id=legacy["user"]["id"], status=ClaimLifecycleStatus.CLAIMED))
    await db_session.commit()
    overview = await client.get("/wallet/deposit", headers=auth_header(legacy))
    assert overview.status_code == 200 and not overview.json()["can_return"]
    assert "未完成" in overview.json()["return_block_reason"]
    returned = await client.post("/wallet/deposit/out", headers=auth_header(legacy), json={"amount": 1})
    assert returned.status_code == 400 and "未完成" in returned.text


async def test_legacy_return_keeps_settlement_cooldown(client, admin_user, booster_user, db_session):
    legacy = await _deposit_and_downgrade(client, admin_user, booster_user)
    order = _order(admin_user["user"]["id"])
    db_session.add(order)
    await db_session.flush()
    claim = OrderClaim(order_id=order.id, booster_id=legacy["user"]["id"], status=ClaimLifecycleStatus.SETTLED,
                       settled_at=datetime.now(timezone.utc))
    db_session.add(claim)
    await db_session.commit()
    returned = await client.post("/wallet/deposit/out", headers=auth_header(legacy), json={"amount": 1})
    assert returned.status_code == 400 and "7" in returned.text
    await db_session.refresh(claim)
    claim.settled_at = datetime.now(timezone.utc) - timedelta(days=8)
    await db_session.commit()
    returned = await client.post("/wallet/deposit/out", headers=auth_header(legacy), json={"amount": 1})
    assert returned.status_code == 201, returned.text


async def test_downgrade_and_return_cannot_cash_out_pending_refund_reserve(
    client, admin_user, booster_user, registered_user, db_session
):
    legacy = await _deposit_and_downgrade(client, admin_user, booster_user)
    order = _order(registered_user["user"]["id"])
    db_session.add(order)
    await db_session.flush()
    db_session.add(OrderClaim(order_id=order.id, booster_id=legacy["user"]["id"], status=ClaimLifecycleStatus.SETTLED,
                             settled_at=datetime.now(timezone.utc) - timedelta(days=8)))
    db_session.add(OrderAfterSale(order_id=order.id, requester_id=registered_user["user"]["id"],
                                 booster_id=legacy["user"]["id"], amount=Decimal("100"), reason="pending legacy refund"))
    await db_session.commit()
    # Returning funds changes their pool, not the amount held for the pending refund.
    returned = await client.post("/wallet/deposit/out", headers=auth_header(legacy), json={"amount": 100})
    assert returned.status_code == 201, returned.text
    withdrawal = await client.post("/withdrawals", headers=auth_header(legacy), json={
        "amount": 100, "channel": "ALIPAY", "account_name": "fixture", "account_no": "13800000000",
    })
    assert withdrawal.status_code == 400 and "售后处理中" in withdrawal.text
    await db_session.rollback()
    wallet = await db_session.scalar(select(Wallet).where(Wallet.user_id == legacy["user"]["id"]))
    assert wallet.available_balance == Decimal("100") and wallet.deposit_balance == 0
