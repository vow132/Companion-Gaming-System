"""Force real transactions to overlap at the former funding lock inversions."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.endpoints import after_sales
from app.models.order import ClaimLifecycleStatus, Order, OrderClaim, OrderStatus
from app.models.user import User, UserRole
from app.models.wallet import Wallet
from app.services import fund_lock_service, order_tip_service
from app.services.orders import acceptance
from app.services.product_service import ProductService
from app.services.wallet_service import WalletService
from tests import test_order_tips
from tests.conftest import auth_header
from tests.test_boss_catalog import _create_product, _sku
from tests.test_order_tips import ledger_counts, post_tip

tip_case = test_order_tips.tip_case


async def reached(event):
    await asyncio.wait_for(event.wait(), 3)


async def not_reached(event):
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(event.wait(), 0.15)


def observe_order_locks(monkeypatch, flow, event, sql_log=None):
    original = AsyncSession.execute
    original_scalar = AsyncSession.scalar

    async def observe(self, statement, operation, *args, **kwargs):
        descriptions = getattr(statement, "column_descriptions", [])
        if (
            self.info.get("commerce_flow") == flow
            and getattr(statement, "_for_update_arg", None) is not None
            and any(item.get("entity") is Order for item in descriptions)
        ):
            event.set()
            if sql_log is not None:
                sql_log.append(str(statement))
        return await operation(self, statement, *args, **kwargs)

    async def execute(self, statement, *args, **kwargs):
        return await observe(self, statement, original, *args, **kwargs)

    async def scalar(self, statement, *args, **kwargs):
        return await observe(self, statement, original_scalar, *args, **kwargs)

    monkeypatch.setattr(AsyncSession, "execute", execute)
    monkeypatch.setattr(AsyncSession, "scalar", scalar)


async def test_limited_product_reorder_holds_wallet_while_tip_waits_before_order_lock(
    client,
    tip_case,
    admin_user,
    db_session,
    monkeypatch,
):
    product = await _create_product(client, admin_user, daily_limit=3)
    sku = _sku(product, "普通打手")
    tip_case["order"].order_source = "PRODUCT"
    tip_case["order"].product_id = product["id"]
    tip_case["order"].sku_id = sku["id"]
    tip_case["order"].sku_snapshot = {"quantity": 1}
    await db_session.commit()
    wallet_locked, release_wallet, tip_started, tip_order_lock = (asyncio.Event() for _ in range(4))
    original_product, original_wallet, original_tip = (
        ProductService.create_product_order,
        WalletService._lock_wallet,
        order_tip_service.create_tip,
    )

    async def create_product(self, *args, **kwargs):
        self._db.info["commerce_flow"] = "product"
        return await original_product(self, *args, **kwargs)

    async def lock_wallet(self, *args, **kwargs):
        result = await original_wallet(self, *args, **kwargs)
        if self._db.info.get("commerce_flow") == "product" and not wallet_locked.is_set():
            wallet_locked.set()
            await release_wallet.wait()
        return result

    async def create_tip(db, *args, **kwargs):
        db.info["commerce_flow"] = "tip"
        tip_started.set()
        return await original_tip(db, *args, **kwargs)

    monkeypatch.setattr(ProductService, "create_product_order", create_product)
    monkeypatch.setattr(WalletService, "_lock_wallet", lock_wallet)
    monkeypatch.setattr(order_tip_service, "create_tip", create_tip)
    locked_order_sql = []
    observe_order_locks(monkeypatch, "tip", tip_order_lock, locked_order_sql)
    body = {
        "source_order_id": tip_case["order"].id,
        "sku_id": sku["id"],
        "boss_contact": "game-user",
        "checkout": {"intent_id": str(uuid4()), "unit_price": sku["price"], "payable": sku["price"]},
    }
    reorder_task = asyncio.create_task(
        client.post(f"/products/{product['id']}/order", json=body, headers=auth_header(tip_case["auth"]))
    )
    await reached(wallet_locked)
    tip_task = asyncio.create_task(post_tip(client, tip_case))
    try:
        await reached(tip_started)
        # The reorder owns the user and wallet: tip may not lock its source first.
        await not_reached(tip_order_lock)
    finally:
        release_wallet.set()
        results = await asyncio.wait_for(asyncio.gather(reorder_task, tip_task), 5)
    assert [result.status_code for result in results] == [201, 201], [result.text for result in results]
    assert results[0].json()["source_order_id"] == tip_case["order"].id
    assert locked_order_sql and all(" JOIN " not in sql.upper() for sql in locked_order_sql)
    assert await ledger_counts(db_session) == (1, 3)  # tip pair + new order escrow hold
    sender = await db_session.scalar(select(Wallet).where(Wallet.user_id == tip_case["sender"]))
    assert sender.available_balance == Decimal("960.00") and sender.frozen_balance == Decimal("30.00")


async def test_reverse_publisher_booster_tips_serialize_users_before_bare_orders(
    client,
    tip_case,
    booster_user,
    db_session,
    monkeypatch,
):
    sender = await db_session.get(User, tip_case["sender"])
    sender.role = UserRole.BOOSTER
    wallet = await db_session.scalar(select(Wallet).where(Wallet.user_id == tip_case["recipient"]))
    wallet.available_balance = Decimal("1000.00")
    reverse = Order(
        user_id=tip_case["recipient"],
        booster_id=tip_case["sender"],
        game_name="王者荣耀",
        current_rank="钻石",
        target_rank="王者",
        price=Decimal("100.00"),
        title="反向完成单",
        status=OrderStatus.COMPLETED,
    )
    db_session.add(reverse)
    await db_session.flush()
    db_session.add(OrderClaim(order_id=reverse.id, booster_id=tip_case["sender"], status=ClaimLifecycleStatus.SETTLED))
    await db_session.commit()
    first_users, release_first, second_started, second_order = (asyncio.Event() for _ in range(4))
    original_tip, original_users = order_tip_service.create_tip, order_tip_service.lock_fund_users

    async def create_tip(db, order_id, viewer, body):
        db.info["commerce_flow"] = "first" if viewer.id == tip_case["sender"] else "second"
        if db.info["commerce_flow"] == "second":
            second_started.set()
        return await original_tip(db, order_id, viewer, body)

    async def lock_users(db, ids):
        await original_users(db, ids)
        if db.info["commerce_flow"] == "first":
            first_users.set()
            await release_first.wait()

    monkeypatch.setattr(order_tip_service, "create_tip", create_tip)
    monkeypatch.setattr(order_tip_service, "lock_fund_users", lock_users)
    sql_log = []
    observe_order_locks(monkeypatch, "second", second_order, sql_log)
    first = asyncio.create_task(post_tip(client, tip_case))
    await reached(first_users)
    second = asyncio.create_task(
        client.post(
            f"/orders/{reverse.id}/tips",
            json={"recipient_id": tip_case["sender"], "amount": "15.00", "idempotency_key": str(uuid4())},
            headers=auth_header(booster_user),
        )
    )
    try:
        await reached(second_started)
        await not_reached(second_order)
    finally:
        release_first.set()
        results = await asyncio.wait_for(asyncio.gather(first, second), 5)
    assert all(result.status_code == 201 for result in results), [result.text for result in results]
    assert sql_log and all(" JOIN " not in sql.upper() for sql in sql_log)
    assert await ledger_counts(db_session) == (2, 4)
    balances = (await db_session.scalars(select(Wallet.available_balance).order_by(Wallet.user_id))).all()
    assert balances == [Decimal("1005.00"), Decimal("995.00")]


async def test_tip_and_after_sale_creation_serialize_users_before_order(
    client,
    tip_case,
    db_session,
    monkeypatch,
):
    users_locked, release_tip, after_started, after_order = (asyncio.Event() for _ in range(4))
    original_users, original_after_users = order_tip_service.lock_fund_users, after_sales._lock_after_sale_users

    async def tip_users(db, ids):
        await original_users(db, ids)
        users_locked.set()
        await release_tip.wait()

    async def after_users(db, order_id):
        db.info["commerce_flow"] = "after"
        after_started.set()
        return await original_after_users(db, order_id)

    monkeypatch.setattr(order_tip_service, "lock_fund_users", tip_users)
    monkeypatch.setattr(after_sales, "_lock_after_sale_users", after_users)
    sql_log = []
    observe_order_locks(monkeypatch, "after", after_order, sql_log)
    tip = asyncio.create_task(post_tip(client, tip_case))
    await reached(users_locked)
    after = asyncio.create_task(
        client.post(
            f"/orders/{tip_case['order'].id}/after-sales",
            json={"reason": "服务沟通需要处理", "amount": "10.00", "booster_id": tip_case["recipient"]},
            headers=auth_header(tip_case["auth"]),
        )
    )
    try:
        await reached(after_started)
        await not_reached(after_order)
    finally:
        release_tip.set()
        results = await asyncio.wait_for(asyncio.gather(tip, after), 5)
    assert all(result.status_code == 201 for result in results), [result.text for result in results]
    assert sql_log and all(" JOIN " not in sql.upper() for sql in sql_log)
    assert await ledger_counts(db_session) == (1, 2)
    assert not (
        await client.get(f"/orders/{tip_case['order'].id}/tip-eligibility", headers=auth_header(tip_case["auth"]))
    ).json()["can_tip"]


async def test_accept_another_order_with_same_users_waits_before_tip_order_lock(
    client,
    tip_case,
    booster_user,
    db_session,
    monkeypatch,
):
    body = {
        "title": "同一老板另一张单",
        "game_name": "王者荣耀",
        "boss_contact": "game-user",
        "price": "30.00",
        "checkout": {"intent_id": str(uuid4()), "unit_price": "30.00", "payable": "30.00"},
    }
    pending = await client.post("/orders/create", json=body, headers=auth_header(tip_case["auth"]))
    assert pending.status_code == 201, pending.text
    accepting_users, release_accept, tip_started, tip_order = (asyncio.Event() for _ in range(4))
    original_users, original_tip = acceptance.lock_fund_order_users, order_tip_service.create_tip

    async def accept_users(db, *args, **kwargs):
        await original_users(db, *args, **kwargs)
        accepting_users.set()
        await release_accept.wait()

    async def tip_started_wrapper(db, *args, **kwargs):
        db.info["commerce_flow"] = "tip"
        tip_started.set()
        return await original_tip(db, *args, **kwargs)

    monkeypatch.setattr(acceptance, "lock_fund_order_users", accept_users)
    monkeypatch.setattr(order_tip_service, "create_tip", tip_started_wrapper)
    order_sql = []
    observe_order_locks(monkeypatch, "tip", tip_order, order_sql)
    accept = asyncio.create_task(
        client.put(f"/orders/{pending.json()['id']}/accept", headers=auth_header(booster_user))
    )
    await reached(accepting_users)
    tip = asyncio.create_task(post_tip(client, tip_case))
    try:
        await reached(tip_started)
        await not_reached(tip_order)
    finally:
        release_accept.set()
        results = await asyncio.wait_for(asyncio.gather(accept, tip), 5)
    assert [result.status_code for result in results] == [200, 201], [result.text for result in results]
    assert order_sql and all(" JOIN " not in sql.upper() for sql in order_sql)
    assert await ledger_counts(db_session) == (1, 3)
    available = await db_session.scalar(select(Wallet.available_balance).where(Wallet.user_id == tip_case["sender"]))
    assert available == Decimal("960.00")


async def test_wallet_adjustment_waits_before_wallet_when_tip_owns_users(
    client,
    tip_case,
    admin_user,
    db_session,
    monkeypatch,
):
    tip_users, release_tip, adjustment_started, adjustment_wallet = (asyncio.Event() for _ in range(4))
    original_users, original_adjust = order_tip_service.lock_fund_users, WalletService.adjust_user_balance

    async def lock_tip_users(db, ids):
        await original_users(db, ids)
        tip_users.set()
        await release_tip.wait()

    async def adjust(self, *args, **kwargs):
        self._db.info["commerce_flow"] = "adjust"
        adjustment_started.set()
        return await original_adjust(self, *args, **kwargs)

    original_execute = AsyncSession.execute
    wallet_sql = []

    async def execute(self, statement, *args, **kwargs):
        if (
            self.info.get("commerce_flow") == "adjust"
            and getattr(statement, "_for_update_arg", None) is not None
            and any(item.get("entity") is Wallet for item in getattr(statement, "column_descriptions", []))
        ):
            adjustment_wallet.set()
            wallet_sql.append(str(statement))
        return await original_execute(self, statement, *args, **kwargs)

    monkeypatch.setattr(order_tip_service, "lock_fund_users", lock_tip_users)
    monkeypatch.setattr(WalletService, "adjust_user_balance", adjust)
    monkeypatch.setattr(AsyncSession, "execute", execute)
    tip = asyncio.create_task(post_tip(client, tip_case))
    await reached(tip_users)
    adjustment = asyncio.create_task(
        client.post(
            f"/admin/wallets/{tip_case['sender']}/adjust",
            json={"amount": "5.00", "reason": "并发余额校验"},
            headers=auth_header(admin_user),
        )
    )
    try:
        await reached(adjustment_started)
        await not_reached(adjustment_wallet)
    finally:
        release_tip.set()
        results = await asyncio.wait_for(asyncio.gather(tip, adjustment), 5)
    assert [result.status_code for result in results] == [201, 200], [result.text for result in results]
    assert wallet_sql and all(" JOIN " not in sql.upper() for sql in wallet_sql)
    assert await ledger_counts(db_session) == (1, 3)
    balance = await db_session.scalar(select(Wallet.available_balance).where(Wallet.user_id == tip_case["sender"]))
    assert balance == Decimal("995.00")


async def test_concurrent_initial_wallet_creation_preserves_one_zero_balance(
    client, registered_user, db_session, monkeypatch,
):
    ready, release = asyncio.Event(), asyncio.Event()
    reads = 0
    original_lookup, original_execute = WalletService.get_or_create_wallet, AsyncSession.execute
    fallback_sql = []

    async def lookup(self, *args, **kwargs):
        self._db.info["commerce_flow"] = "wallet-create"
        return await original_lookup(self, *args, **kwargs)

    async def execute(self, statement, *args, **kwargs):
        nonlocal reads
        wallet_query = any(item.get("entity") is Wallet for item in getattr(statement, "column_descriptions", []))
        result = await original_execute(self, statement, *args, **kwargs)
        if self.info.get("commerce_flow") == "wallet-create" and wallet_query:
            if getattr(statement, "_for_update_arg", None) is not None:
                fallback_sql.append(str(statement))
            elif not self.info.get("first_wallet_read"):
                self.info["first_wallet_read"] = True
                reads += 1
                if reads == 3:
                    ready.set()
                await release.wait()
        return result

    monkeypatch.setattr(WalletService, "get_or_create_wallet", lookup)
    monkeypatch.setattr(AsyncSession, "execute", execute)
    tasks = [asyncio.create_task(client.get("/wallet", headers=auth_header(registered_user))) for _ in range(3)]
    try:
        await reached(ready)
    finally:
        release.set()
        responses = await asyncio.wait_for(asyncio.gather(*tasks), 5)
    assert all(response.status_code == 200 for response in responses), [response.text for response in responses]
    assert not fallback_sql
    assert len((await db_session.scalars(select(Wallet))).all()) == 1


async def test_new_lower_claimant_after_user_snapshot_is_retryable_without_late_lock(
    client, registered_user, admin_user, booster_user, db_session, monkeypatch,
):
    lower_id, owner_id, known_id = (item["user"]["id"] for item in (registered_user, admin_user, booster_user))
    assert lower_id < owner_id < known_id
    lower = await db_session.get(User, lower_id)
    lower.role = UserRole.BOOSTER
    order = Order(user_id=owner_id, booster_id=known_id, game_name="王者荣耀", current_rank="钻石", target_rank="王者",
                  price=Decimal("100.00"), title="动态名额", status=OrderStatus.DELIVERED, max_claims=2, claimed_count=1)
    db_session.add(order)
    await db_session.flush()
    claim = OrderClaim(order_id=order.id, booster_id=known_id, status=ClaimLifecycleStatus.DELIVERED,
                       delivered_at=datetime.now(UTC), delivery_note="完成服务")
    db_session.add(claim)
    await db_session.commit()
    users_ready, release = asyncio.Event(), asyncio.Event()
    original_users = fund_lock_service.lock_fund_order_users
    observed_ids = []
    original_execute = AsyncSession.execute

    async def users(db, *args, **kwargs):
        db.info["commerce_flow"] = "dynamic-members"
        result = await original_users(db, *args, **kwargs)
        users_ready.set()
        await release.wait()
        return result

    async def execute(self, statement, *args, **kwargs):
        if (
            self.info.get("commerce_flow") == "dynamic-members"
            and getattr(statement, "_for_update_arg", None) is not None
            and any(item.get("entity") is User for item in getattr(statement, "column_descriptions", []))
        ):
            observed_ids.extend(value for value in statement.compile().params.values() if isinstance(value, int))
        return await original_execute(self, statement, *args, **kwargs)

    monkeypatch.setattr(fund_lock_service, "lock_fund_order_users", users)
    monkeypatch.setattr(AsyncSession, "execute", execute)
    request = asyncio.create_task(client.put(f"/orders/{order.id}/claims/{claim.id}/review",
        json={"action": "approve"}, headers=auth_header(admin_user)))
    await reached(users_ready)
    try:
        db_session.add(OrderClaim(order_id=order.id, booster_id=lower_id, status=ClaimLifecycleStatus.DELIVERED,
                                  delivered_at=datetime.now(UTC), delivery_note="新增服务名额"))
        await asyncio.wait_for(db_session.commit(), 3)
    finally:
        release.set()
    response = await asyncio.wait_for(request, 5)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "fund_participants_changed", response.text
    assert lower_id not in observed_ids
    assert await ledger_counts(db_session) == (0, 0)
    monkeypatch.setattr(fund_lock_service, "lock_fund_order_users", original_users)
    retry = await client.put(f"/orders/{order.id}/claims/{claim.id}/review",
        json={"action": "approve"}, headers=auth_header(admin_user))
    assert retry.status_code == 200, retry.text


async def test_after_sale_new_claimant_requires_retry_before_reserving_their_wallet(
    client, registered_user, admin_user, booster_user, db_session, monkeypatch,
):
    """A claimant arriving after the user snapshot cannot be locked after the order."""
    from app.models.order_after_sale import OrderAfterSale

    lower_id, owner_id, known_id = (item["user"]["id"] for item in (registered_user, admin_user, booster_user))
    assert lower_id < owner_id < known_id
    lower = await db_session.get(User, lower_id)
    lower.role = UserRole.BOOSTER
    order = Order(user_id=owner_id, booster_id=known_id, game_name="王者荣耀", current_rank="钻石", target_rank="王者",
                  price=Decimal("100.00"), title="售后动态名额", status=OrderStatus.COMPLETED,
                  max_claims=2, claimed_count=1, completed_at=datetime.now(UTC))
    db_session.add(order)
    await db_session.flush()
    db_session.add(OrderClaim(order_id=order.id, booster_id=known_id, status=ClaimLifecycleStatus.SETTLED,
                              settled_at=datetime.now(UTC)))
    await db_session.commit()
    users_ready, release = asyncio.Event(), asyncio.Event()
    original_users = after_sales._lock_after_sale_users

    async def users(db, *args, **kwargs):
        result = await original_users(db, *args, **kwargs)
        users_ready.set()
        await release.wait()
        return result

    monkeypatch.setattr(after_sales, "_lock_after_sale_users", users)
    request = asyncio.create_task(client.post(f"/orders/{order.id}/after-sales",
        json={"reason": "新名额服务需要人工核对", "amount": "10.00", "booster_id": lower_id},
        headers=auth_header(admin_user)))
    await reached(users_ready)
    try:
        db_session.add(OrderClaim(order_id=order.id, booster_id=lower_id, status=ClaimLifecycleStatus.SETTLED,
                                  settled_at=datetime.now(UTC)))
        await asyncio.wait_for(db_session.commit(), 3)
    finally:
        release.set()
    response = await asyncio.wait_for(request, 5)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "fund_participants_changed", response.text
    assert not (await db_session.scalars(select(OrderAfterSale))).all()
    assert not (await db_session.scalars(select(Wallet).where(Wallet.user_id == lower_id))).all()
    monkeypatch.setattr(after_sales, "_lock_after_sale_users", original_users)
    retry = await client.post(f"/orders/{order.id}/after-sales",
        json={"reason": "新名额服务需要人工核对", "amount": "10.00", "booster_id": lower_id},
        headers=auth_header(admin_user))
    assert retry.status_code == 201, retry.text


async def test_after_sale_refund_waits_for_reward_inviter_before_order_lock(
    client, registered_user, admin_user, booster_user, db_session, monkeypatch,
):
    """Refund recovery may debit an inviter who is not a claimant on this order."""
    from app.models.marketing import InviteReward
    from app.models.order_after_sale import AfterSaleStatus, OrderAfterSale

    inviter_id, owner_id, booster_id = (item["user"]["id"] for item in (registered_user, admin_user, booster_user))
    assert inviter_id < owner_id < booster_id
    order = Order(user_id=owner_id, booster_id=booster_id, game_name="王者荣耀", current_rank="钻石", target_rank="王者",
                  price=Decimal("100.00"), title="邀请退款", status=OrderStatus.COMPLETED,
                  completed_at=datetime.now(UTC))
    db_session.add(order)
    await db_session.flush()
    case = OrderAfterSale(order_id=order.id, requester_id=owner_id, booster_id=booster_id,
                          amount=Decimal("100.00"), reason="完整退款并核对邀请返利", status=AfterSaleStatus.PENDING)
    db_session.add_all([case, Wallet(user_id=booster_id, available_balance=Decimal("100.00")),
        InviteReward(inviter_id=inviter_id, invitee_id=owner_id, order_id=order.id,
                     min_paid_snapshot=Decimal("20.00"), coupon_ids=[])])
    await db_session.commit()
    started, order_locked = asyncio.Event(), asyncio.Event()
    original_users = after_sales._lock_after_sale_users

    async def users(db, *args, **kwargs):
        db.info["commerce_flow"] = "inviter-refund"
        started.set()
        return await original_users(db, *args, **kwargs)

    monkeypatch.setattr(after_sales, "_lock_after_sale_users", users)
    observe_order_locks(monkeypatch, "inviter-refund", order_locked)
    await db_session.execute(select(User.id).where(User.id == inviter_id).with_for_update())
    request = asyncio.create_task(client.post(f"/admin/after-sales/{case.id}/review",
        json={"action": "approve"}, headers=auth_header(admin_user)))
    try:
        await reached(started)
        await not_reached(order_locked)
    finally:
        await db_session.commit()
        response = await asyncio.wait_for(request, 5)
    assert response.status_code == 200, response.text


async def test_invite_debt_repayment_waits_for_user_before_reward_lock(
    client, tip_case, db_session, monkeypatch,
):
    """Debt repayment must match refund's user-before-reward lock order."""
    from app.models.marketing import InviteReward
    from app.services import marketing_service

    db_session.add(InviteReward(inviter_id=tip_case["sender"], invitee_id=tip_case["recipient"],
        order_id=tip_case["order"].id, recovery_due=Decimal("10.00"), revoked_at=datetime.now(UTC)))
    await db_session.commit()
    attempted, reward_locked = asyncio.Event(), asyncio.Event()
    original_execute = AsyncSession.execute
    original_repay = marketing_service.repay_invite_debt

    async def repay(*args, **kwargs):
        attempted.set()
        return await original_repay(*args, **kwargs)

    async def execute(self, statement, *args, **kwargs):
        if getattr(statement, "_for_update_arg", None) is not None and any(
            item.get("entity") is InviteReward for item in getattr(statement, "column_descriptions", [])
        ):
            reward_locked.set()
        return await original_execute(self, statement, *args, **kwargs)

    await db_session.execute(select(User.id).where(User.id == tip_case["sender"]).with_for_update())
    monkeypatch.setattr(AsyncSession, "execute", execute)
    monkeypatch.setattr(marketing_service, "repay_invite_debt", repay)
    request = asyncio.create_task(client.post("/marketing/invite/recovery", json={"amount": "5.00"},
                                              headers=auth_header(tip_case["auth"])))
    try:
        await reached(attempted)
        await not_reached(reward_locked)
    finally:
        await db_session.commit()
        response = await asyncio.wait_for(request, 5)
    assert response.status_code == 200 and Decimal(str(response.json()["recovery_due"])) == Decimal("5.00"), response.text
