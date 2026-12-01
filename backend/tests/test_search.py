"""Search must apply the same claimable scope as the public hall."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models.game import Game, GameCategory, GamePlatform
from app.models.order import ClaimStatus, Order, OrderStatus
from app.models.product import BoosterProduct, Product, ProductSku
from tests.conftest import auth_header


@pytest.fixture
async def search_orders(db_session, registered_user, booster_user):
    game = Game(name="搜索回归", category=GameCategory.MOBA, platform=GamePlatform.PC, service_template={})
    selected, unselected = Product(title="已选商品"), Product(title="未选商品")
    db_session.add_all([game, selected, unselected])
    await db_session.flush()
    ace = ProductSku(product_id=selected.id, name="王牌", price=Decimal("100"), required_level="ACE")
    db_session.add_all([ace, BoosterProduct(booster_id=booster_user["user"]["id"], product_id=selected.id)])
    await db_session.flush()

    def order(**overrides):
        return Order(**{
            "user_id": registered_user["user"]["id"], "game_id": game.id,
            "game_name": game.name, "description_raw": "唯一搜索备注",
            "current_rank": "钻石", "target_rank": "王者",
            "price": Decimal("100"), "service_type": "陪玩",
            "game_account": "SECRET-ACCOUNT", "boss_contact": "SECRET-CONTACT",
            "product_id": selected.id, "sku_snapshot": {"required_level": "NORMAL"},
            **overrides,
        })

    rows = {
        "normal": order(),
        "locked": order(status=OrderStatus.LOCKED, claimed_count=1, max_claims=2),
        "ace_snapshot": order(sku_snapshot={"required_level": "ACE"}),
        "ace_legacy": order(sku_id=ace.id, sku_snapshot=None),
        "unselected": order(product_id=unselected.id),
        "expired": order(deadline=datetime.now(timezone.utc) - timedelta(hours=1)),
        "paused": order(claim_status=ClaimStatus.PAUSED),
        "full": order(claimed_count=1, max_claims=1),
        "archived": order(is_archived=True),
        "completed": order(status=OrderStatus.COMPLETED),
        "designated": order(designated_booster_id=booster_user["user"]["id"]),
        "wrong_price": order(price=Decimal("300")),
        "wrong_service": order(service_type="代练"),
    }
    db_session.add_all(rows.values())
    await db_session.commit()
    return rows, game


@pytest.mark.parametrize("viewer", ["booster_user", "admin_user"])
async def test_search_matches_hall_scope_and_redacts_secrets(client, admin_user, booster_user, search_orders, viewer):
    user = admin_user if viewer == "admin_user" else booster_user
    rows, _ = search_orders
    headers = auth_header(user)
    response = await client.get("/search/", headers=headers, params={"q": "唯一搜索备注", "type": "orders", "page_size": 100})
    assert response.status_code == 200, response.text
    result = response.json()["orders"]
    actual = {item["id"] for item in result["items"]}
    expected = {rows[key].id for key in ("normal", "locked", "wrong_price", "wrong_service")}
    if viewer == "admin_user":
        expected |= {rows[key].id for key in ("ace_snapshot", "ace_legacy", "unselected")}
    else:
        expected.add(rows["designated"].id)
    assert actual == expected
    assert result["total"] == len(expected)
    assert all(item["game_account"] is None and item["boss_contact"] is None for item in result["items"])
    hall = await client.get("/orders/", headers=headers, params={"page_size": 100})
    assert hall.status_code == 200, hall.text
    assert {item["id"] for item in hall.json()["items"]} == actual


async def test_search_keeps_api_filters_and_pagination(client, booster_user, search_orders):
    rows, game = search_orders
    response = await client.get("/search/", headers=auth_header(booster_user), params={
        "q": "唯一搜索备注", "type": "orders", "game_id": game.id,
        "category": "MOBA", "platform": "PC", "price_min": 90, "price_max": 110,
        "service_type": "陪玩", "page_size": 1,
    })
    assert response.status_code == 200, response.text
    result = response.json()["orders"]
    assert result["total"] == result["pages"] == 3
    assert len(result["items"]) == 1
    assert result["items"][0]["id"] in {rows[key].id for key in ("normal", "locked", "designated")}
