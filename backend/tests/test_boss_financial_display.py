"""Boss coupon settlement and ledger-backed order amounts, through real APIs."""

import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import delete

from app.models.order import Order
from app.models.wallet import WalletTransaction
from app.services.marketing_service import restore_coupon_if_unserved
from tests.conftest import _session_factory, auth_header
from tests.test_marketing import _claim, _fund, _publish, _template, _wallet


@pytest.mark.parametrize("explicit_zero", [False, True])
async def test_zero_payout_settled_coupon_cannot_be_restored(
    client, admin_user, registered_user, booster_user, db_session, explicit_zero,
):
    fee = "10" if explicit_zero else "100"
    settings = await client.put('/admin/service-fee/settings', json={'service_fee_rate': fee}, headers=auth_header(admin_user))
    assert settings.status_code == 200, settings.text
    template = await _template(client, admin_user, discount_amount='10', min_order_amount='0')
    await _fund(client, admin_user, registered_user, 200)
    coupon = await _claim(client, registered_user, template['id'])
    created = await _publish(client, registered_user, price='50', max_claims=2, coupon_id=coupon['id'])
    assert created.status_code == 201, created.text
    oid = created.json()['id']
    assert (await client.put(f'/orders/{oid}/accept', headers=auth_header(booster_user))).status_code == 200
    assert (await client.put(f'/orders/{oid}/deliver', headers=auth_header(booster_user))).status_code == 200
    claim = (await client.get(f'/orders/{oid}/claims', headers=auth_header(registered_user))).json()['items'][0]
    review = await client.put(f"/orders/{oid}/claims/{claim['id']}/review", json={'action': 'approve', **({'amount': '0'} if explicit_zero else {})}, headers=auth_header(admin_user))
    assert review.status_code == 200, review.text
    closed = await client.put(f'/orders/{oid}/claim-control', json={'action': 'close'}, headers=auth_header(admin_user))
    assert closed.status_code == 200, closed.text
    # Explicit zero is a zero net award, so the unawarded principal is
    # returned. An implicit zero at a 100% fee still consumes the served slot.
    expected_balance = Decimal('200') if explicit_zero else Decimal('155')
    assert await _wallet(db_session, registered_user) == (expected_balance, Decimal('0'))
    mine = (await client.get('/marketing/coupons', headers=auth_header(registered_user))).json()
    assert mine[0]['status'] == 'USED' and mine[0]['order_id'] == oid

    # Historical settlements may lack the publisher payment/fee ledger rows.
    # The settled claim must independently prevent restoring the coupon.
    order = await db_session.get(Order, oid)
    order.completed_at = None
    from app.models.order import OrderStatus
    order.status = OrderStatus.LOCKED
    await db_session.execute(delete(WalletTransaction).where(WalletTransaction.order_id == oid))
    await db_session.flush()
    assert not await restore_coupon_if_unserved(db_session, order, held_after=Decimal('0'))


async def test_single_slot_explicit_zero_returns_principal_without_restoring_served_coupon(
    client, admin_user, registered_user, booster_user, db_session,
):
    template = await _template(client, admin_user, discount_amount='10', min_order_amount='0')
    await _fund(client, admin_user, registered_user, 200)
    coupon = await _claim(client, registered_user, template['id'])
    created = await _publish(client, registered_user, price='50', coupon_id=coupon['id'])
    assert created.status_code == 201, created.text
    oid = created.json()['id']
    assert (await client.put(f'/orders/{oid}/accept', headers=auth_header(booster_user))).status_code == 200
    assert (await client.put(f'/orders/{oid}/deliver', headers=auth_header(booster_user))).status_code == 200
    claim = (await client.get(f'/orders/{oid}/claims', headers=auth_header(admin_user))).json()['items'][0]
    reviewed = await client.put(f"/orders/{oid}/claims/{claim['id']}/review", json={'action': 'approve', 'amount': '0'},
                                headers=auth_header(admin_user))
    assert reviewed.status_code == 200, reviewed.text
    assert await _wallet(db_session, registered_user) == (Decimal('200'), Decimal('0'))
    assert (await _wallet(db_session, booster_user))[0] == Decimal('0')
    mine = (await client.get('/marketing/coupons', headers=auth_header(registered_user))).json()
    assert mine[0]['status'] == 'USED' and mine[0]['order_id'] == oid
    reused = await _publish(client, registered_user, coupon_id=coupon['id'])
    assert reused.status_code == 400, reused.text


async def test_cancelled_coupon_slot_list_and_detail_use_net_paid_principal(
    client, admin_user, registered_user, booster_user, db_session,
):
    await _fund(client, admin_user, registered_user, 1000)
    template = await _template(client, admin_user)
    coupon = await _claim(client, registered_user, template['id'])
    created = await _publish(client, registered_user, price='100', max_claims=2, coupon_id=coupon['id'])
    assert created.status_code == 201, created.text
    oid = created.json()['id']
    listing = await client.get('/orders/?mine_published=true', headers=auth_header(registered_user))
    assert Decimal(listing.json()['items'][0]['publisher_paid_amount']) == Decimal('180')
    assert (await client.put(f'/orders/{oid}/accept', headers=auth_header(booster_user))).status_code == 200
    claim = (await client.get(f'/orders/{oid}/claims', headers=auth_header(registered_user))).json()['items'][0]
    request = await client.post(f'/orders/{oid}/cancel-requests', json={'claim_id': claim['id'], 'reason': '取消一个名额', 'compensation_amount': '0'}, headers=auth_header(registered_user))
    assert request.status_code == 200, request.text
    decision = await client.post(f"/orders/{oid}/cancel-requests/{request.json()['id']}/decision", json={'action': 'approve'}, headers=auth_header(booster_user))
    assert decision.status_code == 200, decision.text
    listed = (await client.get('/orders/?mine_published=true', headers=auth_header(registered_user))).json()['items'][0]
    assert listed['max_claims'] == 1 and Decimal(listed['coupon_discount']) == Decimal('20')
    assert Decimal(listed['publisher_paid_amount']) == Decimal('90')
    detail = await client.get(f'/orders/{oid}', headers=auth_header(registered_user))
    assert detail.status_code == 200, detail.text
    assert Decimal(detail.json()['publisher_paid_amount']) == Decimal('90')
    assert await _wallet(db_session, registered_user) == (Decimal('910'), Decimal('100'))
    # Returning the remaining unserved slot refunds the real 90, restoring the
    # coupon once, and the same list now reports zero rather than nominal 80.
    closed = await client.put(f'/orders/{oid}/cancel', headers=auth_header(registered_user))
    assert closed.status_code == 200, closed.text
    listed = (await client.get('/orders/?mine_published=true', headers=auth_header(registered_user))).json()['items'][0]
    assert Decimal(listed['publisher_paid_amount']) == 0
    assert await _wallet(db_session, registered_user) == (Decimal('1000'), Decimal('0'))
    mine = (await client.get('/marketing/coupons', headers=auth_header(registered_user))).json()
    assert mine[0]['status'] == 'UNUSED'
    order = await db_session.get(Order, oid)
    assert not await restore_coupon_if_unserved(db_session, order, held_after=Decimal('0'))

    # Simulate a fully refunded historical order whose coupon was not restored.
    # Two independent transactions may retry; only one may restore it.
    from app.models.marketing import STATUS_USED, UserCoupon
    historical_coupon = await db_session.get(UserCoupon, coupon['id'])
    historical_coupon.status = STATUS_USED
    historical_coupon.order_id = oid
    await db_session.execute(delete(WalletTransaction).where(WalletTransaction.order_id == oid))
    await db_session.commit()

    async def retry_restoration():
        async with _session_factory() as session:
            old_order = await session.get(Order, oid)
            restored = await restore_coupon_if_unserved(session, old_order, held_after=Decimal('0'))
            await session.commit()
            return restored

    assert sorted(await asyncio.gather(retry_restoration(), retry_restoration())) == [False, True]
    reused = await _publish(client, registered_user, coupon_id=coupon['id'])
    assert reused.status_code == 201, reused.text
    assert not await retry_restoration()
    mine = (await client.get('/marketing/coupons', headers=auth_header(registered_user))).json()
    assert mine[0]['status'] == 'USED' and mine[0]['order_id'] == reused.json()['id']
