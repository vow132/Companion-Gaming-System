import asyncio
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, func, select

from app.models.order import Order
from app.models.user import User
from app.schemas.order import OrderCreate
from app.services.order_service import get_order_service
from app.services.orders.creation import OrderCreationMixin
from tests.conftest import _session_factory, auth_header


def draft(**extra):
    return {
        "title": "续单",
        "boss_contact": "game-user",
        "game_name": "王者荣耀",
        "price": "20.00",
        "checkout": {"intent_id": str(uuid4()), "unit_price": "20.00", "payable": "0.00"},
        **extra,
    }


async def test_reorder_links_only_own_source_and_is_idempotent(client, admin_user, db_session):
    source = (await client.post("/orders/create", json=draft(), headers=auth_header(admin_user))).json()
    body = draft(source_order_id=source["id"])
    first = await client.post("/orders/create", json=body, headers=auth_header(admin_user))
    replay = await client.post("/orders/create", json=body, headers=auth_header(admin_user))
    assert first.status_code == replay.status_code == 201
    assert first.json()["source_order_id"] == source["id"]
    assert replay.json()["id"] == first.json()["id"]
    await db_session.rollback()
    assert await db_session.scalar(select(func.count(Order.id))) == 2
    body["source_order_id"] = first.json()["id"]
    assert (await client.post("/orders/create", json=body, headers=auth_header(admin_user))).status_code == 409
    assert (await client.delete(f"/orders/{source['id']}", headers=auth_header(admin_user))).status_code == 409


async def test_other_publisher_source_cannot_be_forged(client, admin_user, registered_user):
    source = (await client.post("/orders/create", json=draft(), headers=auth_header(admin_user))).json()
    response = await client.post(
        "/orders/create", json=draft(source_order_id=source["id"]), headers=auth_header(registered_user)
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "reorder_source_forbidden"


async def test_missing_source_or_confirmation_is_explicit(client, admin_user):
    response = await client.post("/orders/create", json=draft(source_order_id=999), headers=auth_header(admin_user))
    assert response.status_code == 404 and response.json()["detail"]["code"] == "reorder_source_not_found"
    source = (await client.post("/orders/create", json=draft(checkout=None), headers=auth_header(admin_user))).json()
    response = await client.post(
        "/orders/create", json=draft(source_order_id=source["id"], checkout=None), headers=auth_header(admin_user)
    )
    assert response.status_code == 409 and response.json()["detail"]["code"] == "reorder_confirmation_required"


async def test_reorder_rechecks_current_confirmed_price(client, admin_user):
    source = (await client.post("/orders/create", json=draft(), headers=auth_header(admin_user))).json()
    response = await client.post(
        "/orders/create", json=draft(source_order_id=source["id"], price="30.00"), headers=auth_header(admin_user)
    )
    assert response.status_code == 409 and response.json()["detail"]["code"] == "quote_changed"


async def test_legacy_orders_have_no_source(client, admin_user):
    response = await client.post("/orders/create", json=draft(checkout=None), headers=auth_header(admin_user))
    assert response.status_code == 201 and response.json()["source_order_id"] is None


async def test_product_or_service_source_cannot_bypass_current_catalog_price(client, admin_user, db_session):
    source = (await client.post("/orders/create", json=draft(), headers=auth_header(admin_user))).json()
    original = await db_session.get(Order, source["id"])
    for kind in ["PRODUCT", "SERVICE"]:
        original.order_source = kind
        await db_session.commit()
        response = await client.post(
            "/orders/create", json=draft(source_order_id=source["id"]), headers=auth_header(admin_user)
        )
        assert response.status_code == 409 and response.json()["detail"]["code"] == "reorder_source_type_changed"


async def test_source_deleted_after_read_is_a_reviewable_conflict(client, admin_user, db_session, monkeypatch):
    source = (await client.post("/orders/create", json=draft(), headers=auth_header(admin_user))).json()
    user = await db_session.get(User, admin_user["user"]["id"])
    source_read, deleted = asyncio.Event(), asyncio.Event()
    original = OrderCreationMixin._validate_source_order

    async def validate(self, *args, **kwargs):
        await original(self, *args, **kwargs)
        source_read.set()
        await deleted.wait()

    monkeypatch.setattr(OrderCreationMixin, "_validate_source_order", validate)
    task = asyncio.create_task(
        get_order_service(db_session).create_order(OrderCreate(**draft(source_order_id=source["id"])), user)
    )
    await asyncio.wait_for(source_read.wait(), 3)
    try:
        async with _session_factory() as removal:
            await asyncio.wait_for(removal.execute(delete(Order).where(Order.id == source["id"])), 3)
            await removal.commit()
    finally:
        deleted.set()
    with pytest.raises(HTTPException) as failure:
        await asyncio.wait_for(task, 3)
    assert failure.value.status_code == 409 and failure.value.detail["code"] == "reorder_source_deleted"
    await db_session.rollback()
    assert await db_session.scalar(select(func.count(Order.id))) == 0
