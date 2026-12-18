"""Booster service creation cap and rate limit tests."""

from app.api.endpoints import services as services_endpoint
from app.models.game import Game, GameCategory, GamePlatform
from tests.conftest import auth_header


async def _seed_active_game(db_session) -> Game:
    game = Game(
        name="王者荣耀",
        category=GameCategory.MOBA,
        platform=GamePlatform.MOBILE,
        service_template={"service_types": ["陪玩"]},
        is_active=True,
    )
    db_session.add(game)
    await db_session.commit()
    await db_session.refresh(game)
    return game


async def test_create_service_enforces_booster_cap(
    client, booster_user: dict, db_session, monkeypatch
):
    game = await _seed_active_game(db_session)
    monkeypatch.setattr(services_endpoint, "MAX_SERVICES_PER_BOOSTER", 2)
    headers = auth_header(booster_user)

    for idx in range(2):
        resp = await client.post(
            "/services/create",
            json={
                "game_id": game.id,
                "title": f"服务卡 {idx + 1}",
                "service_type": "陪玩",
                "price_per_hour": "30.00",
                "price_unit": "ORDER",
            },
            headers=headers,
        )
        assert resp.status_code == 201, resp.text

    blocked = await client.post(
        "/services/create",
        json={
            "game_id": game.id,
            "title": "服务卡 3",
            "service_type": "陪玩",
            "price_per_hour": "30.00",
            "price_unit": "ORDER",
        },
        headers=headers,
    )
    assert blocked.status_code == 400
    assert "最多创建" in blocked.json()["detail"]


async def test_create_service_rate_limited(
    client, booster_user: dict, db_session, rate_limits_enabled
):
    game = await _seed_active_game(db_session)
    headers = auth_header(booster_user)
    payload = {
        "game_id": game.id,
        "title": "高频创建测试",
        "service_type": "陪玩",
        "price_per_hour": "30.00",
        "price_unit": "ORDER",
    }

    for _ in range(10):
        resp = await client.post("/services/create", json=payload, headers=headers)
        assert resp.status_code == 201, resp.text

    limited = await client.post("/services/create", json=payload, headers=headers)
    assert limited.status_code == 429
    assert limited.json()["detail"]["code"] == "service_rate_limited"
