"""跨模块验收：暂停预警与业务恢复有不同含义。"""
from datetime import UTC, datetime, timedelta

import pytest

from app.models.order import ClaimStatus, Order, OrderStatus
from tests.conftest import auth_header


@pytest.mark.parametrize("kind, setting_key", [("UNCLAIMED", "unclaimed_enabled"), ("USER_RISK", "risk_enabled")])
@pytest.mark.parametrize("manual_close", [False, True])
async def test_pausing_alerts_preserves_episode_and_manual_decision(client, db_session, admin_user, kind, setting_key, manual_close):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    orders = []
    for _ in range(1 if kind == "UNCLAIMED" else 10):
        order = Order(user_id=admin_user["user"]["id"], game_name="验收游戏", current_rank="一", target_rank="二",
                      price=10, status=OrderStatus.PENDING if kind == "UNCLAIMED" else OrderStatus.CANCELLED,
                      created_at=now - timedelta(minutes=11))
        db_session.add(order)
        orders.append(order)
    await db_session.commit()
    headers = auth_header(admin_user)
    assert (await client.post("/admin/operational-alerts/scan", headers=headers)).status_code == 200
    async def current():
        response = await client.get("/admin/operational-alerts", headers=headers)
        assert response.status_code == 200
        return next(item for item in response.json()["items"] if item["kind"] == kind)
    alert = await current()
    if manual_close:
        closed = await client.post(f"/admin/operational-alerts/{alert['id']}/handle", headers=headers,
                                   json={"action": "CLOSE", "note": "已经联系用户处理"})
        assert closed.status_code == 200
        alert = await current()
    settings = (await client.get("/admin/operational-alerts/settings", headers=headers)).json()
    settings.pop("metric_scope")
    settings[setting_key] = False
    assert (await client.put("/admin/operational-alerts/settings", headers=headers, json=settings)).status_code == 200
    paused = await client.post("/admin/operational-alerts/scan", headers=headers)
    assert paused.json()["recovered"] == 0
    assert {field: (await current())[field] for field in ("status", "is_active", "episode", "closed_by")} == {
        field: alert[field] for field in ("status", "is_active", "episode", "closed_by")}
    settings[setting_key] = True
    assert (await client.put("/admin/operational-alerts/settings", headers=headers, json=settings)).status_code == 200
    resumed = await client.post("/admin/operational-alerts/scan", headers=headers)
    assert resumed.json()["reopened"] == 0
    assert (await current())["status"] == alert["status"]
    assert (await current())["closed_by"] == alert["closed_by"]
    for order in orders:
        if kind == "UNCLAIMED":
            order.claim_status, order.claimed_count = ClaimStatus.FULL, 1
        else:
            order.status = OrderStatus.COMPLETED
    await db_session.commit()
    assert (await client.post("/admin/operational-alerts/scan", headers=headers)).json()["recovered"] == 1
    for order in orders:
        if kind == "UNCLAIMED":
            order.claim_status, order.claimed_count = ClaimStatus.OPEN, 0
        else:
            order.status = OrderStatus.CANCELLED
    await db_session.commit()
    assert (await client.post("/admin/operational-alerts/scan", headers=headers)).json()["reopened"] == 1
    repeated = await current()
    assert repeated["episode"] == alert["episode"] + 1 and repeated["closed_by"] is None
