"""Balance tips: permissions, atomic accounting, concurrency and independent refunds."""

import asyncio
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models.notification import Notification
from app.models.order import ClaimLifecycleStatus, Order, OrderClaim, OrderStatus, PaymentStatus
from app.models.order_after_sale import AfterSaleStatus, OrderAfterSale
from app.models.order_tip import OrderTip
from app.models.user import User, UserRole
from app.models.wallet import Wallet, WalletTransaction, WalletTransactionType
from tests.conftest import auth_header


@pytest.fixture
async def tip_case(registered_user, booster_user, db_session):
    sender, recipient = registered_user["user"]["id"], booster_user["user"]["id"]
    order = Order(
        user_id=sender,
        booster_id=recipient,
        game_name="王者荣耀",
        current_rank="钻石",
        target_rank="王者",
        price=Decimal("100.00"),
        title="完成单",
        status=OrderStatus.COMPLETED,
        payment_status=PaymentStatus.PAID,
        completed_at=datetime.now(),
        claimed_count=1,
    )
    db_session.add(order)
    await db_session.flush()
    claim = OrderClaim(order_id=order.id, booster_id=recipient, status=ClaimLifecycleStatus.SETTLED)
    db_session.add_all(
        [
            claim,
            Wallet(user_id=sender, available_balance=Decimal("1000.00")),
            Wallet(user_id=recipient, available_balance=Decimal("0.00")),
        ]
    )
    await db_session.commit()
    return {"order": order, "sender": sender, "recipient": recipient, "claim": claim, "auth": registered_user}


def payload(case, **extra):
    return {"recipient_id": case["recipient"], "amount": "10.00", "idempotency_key": str(uuid4()), **extra}


async def post_tip(client, case, body=None, auth=None):
    return await client.post(
        f"/orders/{case['order'].id}/tips", json=body or payload(case), headers=auth_header(auth or case["auth"])
    )


async def ledger_counts(db):
    await db.rollback()
    return (await db.scalar(select(func.count(OrderTip.id))), await db.scalar(select(func.count(WalletTransaction.id))))


async def test_tip_atomic_double_entry_and_wallet_history(client, tip_case, db_session, booster_user):
    response = await post_tip(client, tip_case)
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["amount"] == data["paid_amount"] == data["received_amount"] == "10.00"
    assert data["service_fee"] == "0.00"
    assert data["created_at"].endswith("Z")
    assert data["sender_transaction_id"] != data["recipient_transaction_id"]
    await db_session.rollback()
    rows = (await db_session.scalars(select(WalletTransaction).where(WalletTransaction.tip_id == data["id"]))).all()
    assert {row.type for row in rows} == {WalletTransactionType.TIP_PAYMENT, WalletTransactionType.TIP_INCOME}
    assert sum(row.amount for row in rows) == 0
    assert all(row.order_id == tip_case["order"].id for row in rows)
    wallets = (await db_session.scalars(select(Wallet))).all()
    by_user = {w.user_id: w for w in wallets}
    assert by_user[tip_case["sender"]].available_balance == Decimal("990.00")
    assert (
        by_user[tip_case["recipient"]].available_balance
        == by_user[tip_case["recipient"]].total_income
        == Decimal("10.00")
    )
    history = await client.get("/wallet/transactions", headers=auth_header(booster_user))
    assert history.json()["items"][0]["tip_id"] == data["id"]
    assert history.json()["items"][0]["type"] == "TIP_INCOME"


async def test_tip_notifies_recipient_once_and_replay_does_not_repeat(client, tip_case, db_session, monkeypatch):
    from unittest.mock import AsyncMock

    from app.services.connection_manager import get_connection_manager

    push = AsyncMock()
    monkeypatch.setattr(get_connection_manager(), "send_notification", push)
    body = payload(tip_case)
    first = await post_tip(client, tip_case, body)
    assert first.status_code == 201
    await asyncio.sleep(0)
    assert (await post_tip(client, tip_case, body)).status_code == 201
    await db_session.rollback()
    notifications = (await db_session.scalars(select(Notification).where(
        Notification.user_id == tip_case["recipient"], Notification.ref_id == first.json()["id"],
        Notification.title == "收到订单打赏",
    ))).all()
    assert len(notifications) == 1
    assert "10.00" in notifications[0].content
    assert notifications[0].link == f"/orders/{tip_case['order'].id}"
    assert push.await_count == 1


async def test_tip_request_is_user_rate_limited(client, tip_case, rate_limits_enabled):
    responses = [await post_tip(client, tip_case) for _ in range(11)]
    assert all(response.status_code == 201 for response in responses[:10])
    assert responses[-1].status_code == 429
    assert responses[-1].json()["detail"]["code"] == "tip_rate_limited"


async def test_concurrent_same_key_returns_one_tip_and_two_entries(client, tip_case, db_session):
    body = payload(tip_case)
    responses = await asyncio.gather(*(post_tip(client, tip_case, body) for _ in range(5)))
    assert all(r.status_code == 201 for r in responses), [r.text for r in responses]
    assert len({r.json()["id"] for r in responses}) == 1
    assert await ledger_counts(db_session) == (1, 2)
    assert all(r.json() == responses[0].json() for r in responses)


async def test_new_keys_allow_multiple_tips_to_same_booster(client, tip_case, db_session):
    first, second = await post_tip(client, tip_case), await post_tip(client, tip_case)
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] != second.json()["id"]
    assert await ledger_counts(db_session) == (2, 4)


@pytest.mark.parametrize("changed", [{"amount": "11.00"}, {"recipient_id": 999999}])
async def test_reusing_key_with_changed_parameters_conflicts(client, tip_case, db_session, changed):
    body = payload(tip_case)
    assert (await post_tip(client, tip_case, body)).status_code == 201
    response = await post_tip(client, tip_case, {**body, **changed})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "tip_idempotency_conflict"
    assert await ledger_counts(db_session) == (1, 2)


@pytest.mark.parametrize("amount", ["0", "-1", "0.001", "500.01", "NaN", "Infinity"])
async def test_amount_limits_and_precision(client, tip_case, db_session, amount):
    response = await post_tip(client, tip_case, payload(tip_case, amount=amount))
    assert response.status_code == 422
    assert await ledger_counts(db_session) == (0, 0)


@pytest.mark.parametrize("amount", ["0.01", "500.00"])
async def test_boundary_amounts_are_allowed(client, tip_case, amount):
    response = await post_tip(client, tip_case, payload(tip_case, amount=amount))
    assert response.status_code == 201, response.text
    assert response.json()["received_amount"] == amount


@pytest.mark.parametrize(
    "state",
    [OrderStatus.PENDING, OrderStatus.LOCKED, OrderStatus.DELIVERED, OrderStatus.CANCELLED, OrderStatus.DISPUTED],
)
async def test_non_completed_orders_reject_tip(client, tip_case, db_session, state):
    tip_case["order"].status = state
    await db_session.commit()
    response = await post_tip(client, tip_case)
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "tip_order_ineligible"
    assert await ledger_counts(db_session) == (0, 0)


@pytest.mark.parametrize(
    "state", [ClaimLifecycleStatus.CLAIMED, ClaimLifecycleStatus.DELIVERED, ClaimLifecycleStatus.CANCELLED]
)
async def test_only_settled_claims_are_tip_recipients(client, tip_case, db_session, state):
    tip_case["claim"].status = state
    await db_session.commit()
    assert (await post_tip(client, tip_case)).status_code == 400
    assert await ledger_counts(db_session) == (0, 0)


async def test_self_and_non_owner_and_coupon_rejected(client, tip_case, db_session, booster_user):
    assert (await post_tip(client, tip_case, auth=booster_user)).status_code == 403
    assert (await post_tip(client, tip_case, payload(tip_case, recipient_id=tip_case["sender"]))).status_code == 400
    assert (await post_tip(client, tip_case, payload(tip_case, coupon_id=1))).status_code == 422
    assert await ledger_counts(db_session) == (0, 0)


async def test_pending_after_sale_blocks_new_tip_but_replay_returns_original(client, tip_case, db_session):
    body = payload(tip_case)
    original = await post_tip(client, tip_case, body)
    db_session.add(
        OrderAfterSale(
            order_id=tip_case["order"].id,
            requester_id=tip_case["sender"],
            booster_id=tip_case["recipient"],
            reason="服务需要退款",
            amount=Decimal("10"),
            status=AfterSaleStatus.PENDING,
        )
    )
    await db_session.commit()
    assert (await post_tip(client, tip_case)).status_code == 400
    replay = await post_tip(client, tip_case, body)
    assert replay.status_code == 201 and replay.json() == original.json()
    gate = await client.get(f"/orders/{tip_case['order'].id}/tip-eligibility", headers=auth_header(tip_case["auth"]))
    assert not gate.json()["can_tip"] and "售后" in gate.json()["reason"]
    assert await ledger_counts(db_session) == (1, 2)


@pytest.mark.parametrize("failure", ["insufficient", "recipient_overflow"])
async def test_any_wallet_failure_rolls_back_both_wallets_and_tip(client, tip_case, db_session, failure):
    sender = await db_session.scalar(select(Wallet).where(Wallet.user_id == tip_case["sender"]))
    recipient = await db_session.scalar(select(Wallet).where(Wallet.user_id == tip_case["recipient"]))
    if failure == "insufficient":
        sender.available_balance = Decimal("1.00")
    else:
        recipient.available_balance = Decimal("9999999999.99")
    before = (sender.available_balance, recipient.available_balance)
    await db_session.commit()
    response = await post_tip(client, tip_case)
    assert response.status_code == 400, response.text
    assert await ledger_counts(db_session) == (0, 0)
    await db_session.refresh(sender)
    await db_session.refresh(recipient)
    assert (sender.available_balance, recipient.available_balance) == before


async def test_completed_legacy_order_without_claims_is_supported(client, tip_case, db_session):
    await db_session.delete(tip_case["claim"])
    await db_session.commit()
    assert (await post_tip(client, tip_case)).status_code == 201


async def test_tip_eligibility_uses_current_account_state(client, tip_case, db_session):
    recipient = await db_session.get(User, tip_case["recipient"])
    recipient.is_active = False
    await db_session.commit()
    assert (await post_tip(client, tip_case)).status_code == 400
    assert await ledger_counts(db_session) == (0, 0)


async def test_admin_trace_and_unrelated_user_cannot_read(client, tip_case, admin_user, db_session, make_captcha):
    tip = (await post_tip(client, tip_case)).json()
    trace = await client.get(
        "/admin/orders/tips",
        params={"order_id": tip["order_id"], "sender_id": tip["sender_id"]},
        headers=auth_header(admin_user),
    )
    assert trace.status_code == 200 and trace.json()["total"] == 1
    assert trace.json()["items"][0]["sender_transaction_id"] == tip["sender_transaction_id"]
    unrelated = (
        await client.post(
            "/auth/register",
            json={"username": "Other", "email": "other@example.com", "password": "OtherPass123", **make_captcha()},
        )
    ).json()
    assert (await client.get(f"/orders/{tip['order_id']}/tips", headers=auth_header(unrelated))).status_code == 403
    assert (await client.get("/admin/orders/tips", headers=auth_header(unrelated))).status_code == 403


async def test_refund_of_original_order_does_not_reverse_tip(client, tip_case, admin_user, db_session):
    tip = (await post_tip(client, tip_case)).json()
    tip_case["order"].status = OrderStatus.DISPUTED
    await db_session.commit()
    response = await client.put(f"/orders/{tip_case['order'].id}/refund", headers=auth_header(admin_user))
    assert response.status_code == 200, response.text
    assert await ledger_counts(db_session) == (1, 2)
    recipient = await db_session.scalar(select(Wallet).where(Wallet.user_id == tip_case["recipient"]))
    assert recipient.available_balance == Decimal("10.00")
    history = await client.get(f"/orders/{tip['order_id']}/tips", headers=auth_header(tip_case["auth"]))
    assert history.json()["items"][0]["id"] == tip["id"]


async def test_replay_keeps_original_names_after_account_rename(client, tip_case, db_session):
    body = payload(tip_case)
    original = await post_tip(client, tip_case, body)
    recipient = await db_session.get(User, tip_case["recipient"])
    recipient.username = "新达人昵称"
    await db_session.commit()
    replay = await post_tip(client, tip_case, body)
    assert replay.json() == original.json()


async def test_cross_order_same_key_concurrency_conflicts_without_deadlock(client, tip_case, db_session):
    other = Order(
        user_id=tip_case["sender"],
        booster_id=tip_case["recipient"],
        game_name="王者荣耀",
        current_rank="钻石",
        target_rank="王者",
        price=Decimal("100"),
        title="另一个完成单",
        status=OrderStatus.COMPLETED,
    )
    db_session.add(other)
    await db_session.commit()
    body = payload(tip_case)
    first, second = await asyncio.gather(
        post_tip(client, tip_case, body),
        client.post(f"/orders/{other.id}/tips", json=body, headers=auth_header(tip_case["auth"])),
    )
    assert sorted([first.status_code, second.status_code]) == [201, 409], (first.text, second.text)
    assert await ledger_counts(db_session) == (1, 2)


async def test_multi_claim_completion_and_history_isolation(client, tip_case, booster_user, db_session, make_captcha):
    other = (
        await client.post(
            "/auth/register",
            json={
                "username": "SecondBooster",
                "email": "second@example.com",
                "password": "SecondPass123",
                **make_captcha(),
            },
        )
    ).json()
    uid = other["user"]["id"]
    user = await db_session.get(User, uid)
    user.role = UserRole.BOOSTER
    tip_case["order"].max_claims = 2
    claim = OrderClaim(order_id=tip_case["order"].id, booster_id=uid, status=ClaimLifecycleStatus.CANCELLED)
    db_session.add(claim)
    await db_session.commit()
    assert (await post_tip(client, tip_case, payload(tip_case, recipient_id=uid))).status_code == 400
    gate = await client.get(f"/orders/{tip_case['order'].id}/tip-eligibility", headers=auth_header(tip_case["auth"]))
    assert [r["id"] for r in gate.json()["recipients"]] == [tip_case["recipient"]]
    assert (await post_tip(client, tip_case)).status_code == 201
    history = await client.get(f"/orders/{tip_case['order'].id}/tips", headers=auth_header(other))
    assert history.status_code == 200 and history.json()["total"] == 0
    claim.status = ClaimLifecycleStatus.SETTLED
    await db_session.commit()
    assert (await post_tip(client, tip_case, payload(tip_case, recipient_id=uid))).status_code == 201
    history = await client.get(f"/orders/{tip_case['order'].id}/tips", headers=auth_header(booster_user))
    assert history.status_code == 200 and history.json()["total"] == 1
    assert all(item["recipient_id"] == tip_case["recipient"] for item in history.json()["items"])


async def test_pending_refund_reserve_cannot_be_spent_as_tip(client, tip_case, db_session):
    other = Order(
        user_id=tip_case["recipient"],
        booster_id=tip_case["sender"],
        game_name="王者荣耀",
        current_rank="钻石",
        target_rank="王者",
        price=Decimal("1000"),
        title="待退款订单",
        status=OrderStatus.COMPLETED,
        service_fee_rate=Decimal("0"),
        service_fee_source="OFF",
    )
    db_session.add(other)
    await db_session.flush()
    db_session.add(
        OrderAfterSale(
            order_id=other.id,
            requester_id=tip_case["recipient"],
            booster_id=tip_case["sender"],
            reason="保留待退款资金",
            amount=Decimal("1000"),
            status=AfterSaleStatus.PENDING,
        )
    )
    await db_session.commit()
    response = await post_tip(client, tip_case)
    assert response.status_code == 400 and "需保留" in response.text
    assert await ledger_counts(db_session) == (0, 0)
