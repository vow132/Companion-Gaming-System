"""Force a public-broadcast FK insert to overlap a real HTTP acceptance."""

import asyncio
from contextvars import ContextVar
from decimal import Decimal

from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError

from app.models.order import Order, OrderClaim
from app.models.order_broadcast import OrderBroadcast
from app.services import order_broadcast_service
from app.services.orders import acceptance
from tests.conftest import _engine, _session_factory, auth_header


async def test_public_broadcast_and_acceptance_complete_without_fk_deadlock(
    client, admin_user, booster_user, db_session, monkeypatch,
):
    """The broadcast must not hold Order S while acceptance owns Publisher X."""
    publisher_id = admin_user["user"]["id"]
    order = Order(user_id=publisher_id, game_name="王者荣耀", current_rank="钻石", target_rank="王者",
                  title="广播接单交错", price=Decimal("100.00"))
    db_session.add(order)
    await db_session.commit()
    order_id = order.id
    flow = ContextVar("broadcast_acceptance_flow", default="")
    acceptance_has_users, release_acceptance = asyncio.Event(), asyncio.Event()
    broadcast_user_attempt, broadcast_insert_attempt = asyncio.Event(), asyncio.Event()
    sql_trace = []
    original_users = acceptance.lock_fund_order_users

    async def accept_users(*args, **kwargs):
        result = await original_users(*args, **kwargs)
        if flow.get() == "accept" and not acceptance_has_users.is_set():
            acceptance_has_users.set()
            await release_acceptance.wait()
        return result

    def observe_sql(_connection, _cursor, statement, _parameters, _context, _executemany):
        if flow.get() != "broadcast":
            return
        normalized = " ".join(statement.lower().split())
        if normalized.startswith("insert into order_broadcasts"):
            sql_trace.append("broadcast INSERT (Order FK then Publisher FK)")
            broadcast_insert_attempt.set()
        elif "from users" in normalized and ("for update" in normalized or "lock in share mode" in normalized):
            sql_trace.append("broadcast Publisher lock")
            broadcast_user_attempt.set()

    async def accept():
        token = flow.set("accept")
        try:
            return await client.put(f"/orders/{order_id}/accept", headers=auth_header(booster_user))
        finally:
            flow.reset(token)

    async def broadcast():
        token = flow.set("broadcast")
        try:
            async with _session_factory() as session:
                created = await order_broadcast_service.create_broadcast(session, order_id=order_id,
                    publisher_id=publisher_id, product_id=None, requires_ace=False,
                    content="公开新单", link=f"/orders/{order_id}")
                await session.commit()
                return created.id
        finally:
            flow.reset(token)

    async def confirm_order_fk_is_locked():
        # Only the broadcaster can own this order lock: acceptance is paused
        # before its Order lock, and the setup transaction has already committed.
        async with asyncio.timeout(5):
            while True:
                async with _session_factory() as probe:
                    try:
                        await probe.execute(select(Order.id).where(Order.id == order_id).with_for_update(nowait=True))
                    except OperationalError as error:
                        assert error.orig.args[0] == 3572, str(error)
                        sql_trace.append("confirmed broadcast holds Order FK S")
                        return
                    finally:
                        await probe.rollback()
                await asyncio.sleep(0)

    monkeypatch.setattr(acceptance, "lock_fund_order_users", accept_users)
    event.listen(_engine.sync_engine, "before_cursor_execute", observe_sql)
    tasks, phase_waiters = [], []
    try:
        tasks.append(asyncio.create_task(accept()))
        await asyncio.wait_for(acceptance_has_users.wait(), 5)
        tasks.append(asyncio.create_task(broadcast()))
        phase_waiters = [asyncio.create_task(broadcast_user_attempt.wait()),
                         asyncio.create_task(broadcast_insert_attempt.wait())]
        done, _ = await asyncio.wait(phase_waiters, timeout=5, return_when=asyncio.FIRST_COMPLETED)
        assert done, "Broadcast did not reach a database lock operation"
        if broadcast_insert_attempt.is_set():
            await confirm_order_fk_is_locked()
        release_acceptance.set()
        accepted, created = await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 10)
        assert not isinstance(accepted, BaseException), (repr(accepted), sql_trace)
        assert accepted.status_code == 200 and isinstance(created, int), (
            accepted.status_code, accepted.text, repr(created), sql_trace,
        )
        await db_session.rollback()
        broadcasts = (await db_session.scalars(select(OrderBroadcast).where(OrderBroadcast.order_id == order_id))).all()
        claims = (await db_session.scalars(select(OrderClaim).where(OrderClaim.order_id == order_id))).all()
        assert len(broadcasts) == len(claims) == 1
        assert broadcasts[0].publisher_id == publisher_id
        assert claims[0].booster_id == booster_user["user"]["id"]
    finally:
        release_acceptance.set()
        for task in [*tasks, *phase_waiters]:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, *phase_waiters, return_exceptions=True)
        event.remove(_engine.sync_engine, "before_cursor_execute", observe_sql)
