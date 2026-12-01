"""Public discovery obeys privacy without breaking private/order workflows."""

import pytest

from app.core import ttl_cache
from app.core.config import settings
from app.models.booster_service import BoosterService
from app.models.game import Game, GameCategory, GamePlatform
from app.models.notification import UserPreference
from app.models.order import Order, OrderClaim, OrderStatus
from app.models.user import User, UserRole
from tests.conftest import auth_header


@pytest.fixture
async def privacy_accounts(db_session, booster_user):
    owner = await db_session.get(User, booster_user["user"]["id"])
    visible = User(email="visible@test.com", username="Visible", hashed_password="x", role=UserRole.BOOSTER)
    inactive = User(
        email="inactive@test.com", username="Inactive", hashed_password="x", role=UserRole.BOOSTER, is_active=False
    )
    explicit = User(email="explicit@test.com", username="Explicit", hashed_password="x", role=UserRole.BOOSTER)
    db_session.add_all([visible, inactive, explicit])
    await db_session.flush()
    db_session.add_all(
        [
            UserPreference(user_id=owner.id, profile_visible=False),
            UserPreference(user_id=explicit.id, profile_visible=True),
        ]
    )
    game = Game(name="Privacy Game", category=GameCategory.MOBA, platform=GamePlatform.PC, service_template={})
    db_session.add(game)
    await db_session.flush()
    services = []
    for account in [owner, visible, inactive, explicit]:
        service = BoosterService(
            booster_id=account.id, game_id=game.id, title=account.username, service_type="rank", price_per_hour=10
        )
        db_session.add(service)
        services.append(service)
    await db_session.commit()
    return owner, visible, inactive, explicit, services


async def test_profile_visibility_api_and_private_access(
    client, privacy_accounts, booster_user, admin_user, registered_user
):
    owner, visible, inactive, explicit, services = privacy_accounts
    for path in [
        f"/users/{owner.id}/profile",
        f"/boosters/{owner.id}",
        f"/services/{services[0].id}",
        f"/users/{owner.id}/reviews",
    ]:
        assert (await client.get(path)).status_code == 404
        assert (await client.get(path, headers=auth_header(registered_user))).status_code == 404
        assert (await client.get(path, headers=auth_header(booster_user))).status_code == 200
        assert (await client.get(path, headers=auth_header(admin_user))).status_code == 200
    for account in [visible, explicit]:
        for path in [f"/users/{account.id}/profile", f"/boosters/{account.id}", f"/users/{account.id}/reviews"]:
            assert (await client.get(path)).status_code == 200
    for path in [
        f"/users/{inactive.id}/profile",
        f"/boosters/{inactive.id}",
        f"/services/{services[2].id}",
        f"/users/{inactive.id}/reviews",
    ]:
        assert (await client.get(path)).status_code == 404
        assert (await client.get(path, headers=auth_header(admin_user))).status_code == 200
    assert (await client.get(f"/users/{owner.id}/services")).json() == []
    assert len((await client.get(f"/users/{owner.id}/services", headers=auth_header(booster_user))).json()) == 1
    assert (
        await client.put("/boosters/me/profile", json={"bio": "Private bio"}, headers=auth_header(booster_user))
    ).status_code == 200
    assert (await client.get("/services/my", headers=auth_header(booster_user))).json()["total"] == 1
    # Known targets remain usable for repeat/private assignments despite discovery privacy.
    created = await client.post(
        "/orders/create",
        headers=auth_header(admin_user),
        json={
            "title": "Private repeat",
            "game_name": "Game",
            "current_rank": "A",
            "target_rank": "B",
            "price": "100",
            "designated_booster_id": owner.id,
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["designated_booster_id"] == owner.id
    assert (await client.get(f"/orders/{created.json()['id']}", headers=auth_header(booster_user))).status_code == 200


async def test_public_pagination_counts_only_visible_profiles(client, privacy_accounts):
    _, visible, _, explicit, services = privacy_accounts
    for path, expected in [("/boosters", {visible.id, explicit.id}), ("/services/", {services[1].id, services[3].id})]:
        ids = set()
        for page in [1, 2, 3]:
            response = await client.get(path, params={"page_size": 1, "page": page})
            assert response.status_code == 200, response.text
            data = response.json()
            assert data["total"] == 2
            assert data["pages"] == 2
            ids.update(item["id"] for item in data["items"])
        assert ids == expected
    result = await client.get("/search/", params={"type": "services", "page_size": 1})
    assert result.status_code == 200, result.text
    assert result.json()["services"]["total"] == 2
    assert result.json()["services"]["pages"] == 2


async def test_cached_booster_and_customer_boards_recheck_privacy(client, db_session, booster_user, registered_user, monkeypatch):
    monkeypatch.setattr(settings, "AGGREGATE_CACHE_SECONDS", 30)
    ttl_cache.clear()
    booster = await db_session.get(User, booster_user["user"]["id"])
    customer = await db_session.get(User, registered_user["user"]["id"])
    order = Order(
        user_id=customer.id,
        booster_id=booster.id,
        game_name="Game",
        current_rank="A",
        target_rank="B",
        title="Existing order",
        price=100,
        status=OrderStatus.LOCKED,
        max_claims=1,
        claimed_count=1,
    )
    db_session.add(order)
    await db_session.flush()
    db_session.add(OrderClaim(order_id=order.id, booster_id=booster.id))
    await db_session.commit()
    headers = auth_header(booster_user)
    board_path = "/leaderboard?period=all"
    board = await client.get(board_path, headers=headers)
    assert board.status_code == 200, board.text
    assert len(board.json()["items"]) == 1
    assert len((await client.get("/products/leaderboard/customers?period=all")).json()["items"]) == 1
    for account in [booster_user, registered_user]:
        updated = await client.put(
            "/notifications/settings", json={"profile_visible": False}, headers=auth_header(account)
        )
        assert updated.status_code == 200, updated.text
    board = await client.get(board_path, headers=headers)
    assert board.json()["items"] == []
    assert board.json()["me"]["amount"] == 100
    assert (await client.get("/products/leaderboard/customers?period=all")).json()["items"] == []
    # Privacy has no effect on an existing participant's order access.
    assert (await client.get(f"/orders/{order.id}", headers=headers)).status_code == 200
    assert (await client.get(f"/orders/{order.id}", headers=auth_header(registered_user))).status_code == 200
    ttl_cache.clear()
