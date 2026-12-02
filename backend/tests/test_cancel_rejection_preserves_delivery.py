"""Rejecting a cancellation keeps the delivery and its approved payout terms."""

import asyncio

import pytest
from sqlalchemy import select

from app.models.order import Order, OrderClaim, OrderStatus
from tests.conftest import auth_header

_DELIVERY_FIELDS = (
    "status",
    "delivery_note",
    "delivery_attachments",
    "delivered_at",
    "delivery_rejection_reason",
    "delivery_rejected_at",
    "approved_at",
    "approved_payout_amount",
    "approved_deduction",
    "approved_note",
    "settlement_mode_snapshot",
    "settle_hours_snapshot",
    "settlement_due_at",
)


@pytest.mark.parametrize(
    "stage,intervention",
    [
        ("claimed", None),
        ("delivered", None),
        ("approved", None),
        ("racing", None),
        ("approved", "order"),
        ("approved", "claim"),
    ],
)
async def test_cancel_rejection_preserves_submission_and_resumes_only_without_dispute(
    client,
    admin_user,
    booster_user,
    db_session,
    stage,
    intervention,
):
    created = await client.post(
        "/orders/create",
        json={"game_name": "cancel-preserve", "price": "100.00", "require_delivery_image": False},
        headers=auth_header(admin_user),
    )
    assert created.status_code == 201, created.text
    order_id = created.json()["id"]
    taken = await client.put(f"/orders/{order_id}/accept", headers=auth_header(booster_user))
    assert taken.status_code == 200, taken.text
    claim = await db_session.scalar(select(OrderClaim).where(OrderClaim.order_id == order_id))
    claim_id = claim.id
    claim.delivery_attachments = [
        {
            "url": f"/uploads/deliveries/{order_id}/proof.png",
            "name": "proof.png",
            "size": 100,
            "content_type": "image/png",
        }
    ]
    claim.delivery_note = "Existing draft evidence"
    await db_session.commit()
    if stage in ("delivered", "approved"):
        delivered = await client.put(
            f"/orders/{order_id}/deliver",
            json={"delivery_note": "Work submitted before cancellation"},
            headers=auth_header(booster_user),
        )
        assert delivered.status_code == 200, delivered.text
    if stage == "approved":
        # Configure this claim's immutable tier snapshot, then approve via the API.
        await db_session.refresh(claim)
        claim.settlement_mode_snapshot = "AFTER_APPROVAL"
        claim.settle_hours_snapshot = 48
        claim.settlement_due_at = None
        await db_session.commit()
        reviewed = await client.put(
            f"/orders/{order_id}/claims/{claim_id}/review",
            json={"action": "approve", "payout_amount": "95.00", "note": "Approved payout"},
            headers=auth_header(admin_user),
        )
        assert reviewed.status_code == 200, reviewed.text
    await db_session.refresh(claim)
    before = {name: getattr(claim, name) for name in _DELIVERY_FIELDS}
    await db_session.rollback()

    proposal = client.post(
        f"/orders/{order_id}/cancel-requests",
        json={"claim_id": claim_id, "reason": "Publisher proposes cancellation", "compensation_amount": "0"},
        headers=auth_header(admin_user),
    )
    if stage == "racing":
        proposed, racing_delivery = await asyncio.gather(
            proposal,
            client.put(
                f"/orders/{order_id}/deliver",
                json={"delivery_note": "Concurrent delivery"},
                headers=auth_header(booster_user),
            ),
        )
        assert racing_delivery.status_code in (200, 409), racing_delivery.text
        await db_session.refresh(claim)
        before = {name: getattr(claim, name) for name in _DELIVERY_FIELDS}
        assert claim.status.value == ("DELIVERED" if racing_delivery.status_code == 200 else "CLAIMED")
        await db_session.rollback()
    else:
        proposed = await proposal
    assert proposed.status_code == 200, proposed.text
    await db_session.refresh(claim)
    assert claim.settlement_paused is True
    await db_session.rollback()
    blocked = await client.put(
        f"/orders/{order_id}/deliver",
        json={"delivery_note": "Attempt during pending proposal"},
        headers=auth_header(booster_user),
    )
    assert blocked.status_code == 409, blocked.text
    if intervention:
        # Legacy/admin intervention can coexist with an older pending proposal.
        order = await db_session.get(Order, order_id)
        await db_session.refresh(claim)
        if intervention == "order":
            order.status = OrderStatus.DISPUTED
        else:
            claim.dispute_pending = True
        await db_session.commit()
    path = f"/orders/{order_id}/cancel-requests/{proposed.json()['id']}/decision"
    decisions = await asyncio.gather(
        *(client.post(path, json={"action": "reject"}, headers=auth_header(booster_user)) for _ in range(2))
    )
    assert sorted(item.status_code for item in decisions) == [200, 409]
    assert next(item for item in decisions if item.status_code == 200).json()["status"] == "REJECTED"
    await db_session.refresh(claim)
    assert {name: getattr(claim, name) for name in _DELIVERY_FIELDS} == before
    assert claim.settlement_paused is bool(intervention)
    await db_session.rollback()
    # A retry of the old decision cannot resume a newly pending cancellation.
    if intervention is None:
        again = await client.post(
            f"/orders/{order_id}/cancel-requests",
            json={"claim_id": claim_id, "reason": "A fresh cancellation proposal", "compensation_amount": "0"},
            headers=auth_header(admin_user),
        )
        assert again.status_code == 200, again.text
        retry = await client.post(path, json={"action": "reject"}, headers=auth_header(booster_user))
        assert retry.status_code == 409, retry.text
        await db_session.refresh(claim)
        assert claim.settlement_paused is True
        assert {name: getattr(claim, name) for name in _DELIVERY_FIELDS} == before
