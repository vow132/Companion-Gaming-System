"""Keyset ledger pages bind filters/user and handle tied timestamps."""

from datetime import datetime
from decimal import Decimal

from app.models.wallet import WalletTransaction, WalletTransactionType
from app.services.wallet_service import get_wallet_service
from tests.conftest import auth_header


async def test_wallet_cursor_pages_use_keyset_and_reject_changed_scope(client, db_session, registered_user, booster_user):
    wallet = await get_wallet_service(db_session).get_or_create_wallet(registered_user["user"]["id"])
    for index in range(7):
        db_session.add(WalletTransaction(wallet_id=wallet.id, type=WalletTransactionType.RECHARGE, amount=Decimal("1"),
                                         balance_before=index, balance_after=index + 1, created_at=datetime(2026, 1, 1)))
    await db_session.commit()
    first = await client.get("/wallet/transactions", params={"page_size": 3}, headers=auth_header(registered_user))
    assert first.status_code == 200, first.text
    cursor = first.json()["next_cursor"]
    assert cursor
    second = await client.get("/wallet/transactions", params={"page_size": 3, "page": 2, "cursor": cursor}, headers=auth_header(registered_user))
    assert second.status_code == 200, second.text
    assert {item["id"] for item in first.json()["items"]}.isdisjoint(item["id"] for item in second.json()["items"])
    assert first.json()["total"] == second.json()["total"] == 7
    for params, user in [({"category": "income"}, registered_user), ({}, booster_user), ({"cursor": cursor + "x"}, registered_user)]:
        response = await client.get("/wallet/transactions", params={"page_size": 3, "page": 2, "cursor": cursor, **params}, headers=auth_header(user))
        assert response.status_code == 400, response.text
