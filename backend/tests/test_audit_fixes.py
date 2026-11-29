"""三视角巡检发现的问题（2026-11-29）。

1. 交易对方的完整邮箱不再出现在订单、名额、聊天响应里（跳单 / 钓鱼风险）；
2. 后台看板的「打手」只统计 BOOSTER，老板（USER）不再混进打手数和排行榜。
"""

from httpx import AsyncClient

from tests.conftest import auth_header


async def _fund(client: AsyncClient, admin_user: dict, user: dict, amount: int = 500) -> None:
    resp = await client.post(
        f"/admin/wallets/{user['user']['id']}/adjust",
        json={"amount": amount, "reason": "test"},
        headers=auth_header(admin_user),
    )
    assert resp.status_code in (200, 201), resp.text


async def _publish(client: AsyncClient, publisher: dict) -> dict:
    resp = await client.post(
        "/orders/create",
        json={"game_name": "王者荣耀", "current_rank": "钻石", "target_rank": "王者", "price": "100.00"},
        headers=auth_header(publisher),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _masked(full: str) -> str:
    local, _, domain = full.partition("@")
    return f"{local[:1]}***@{domain}"


async def test_counterparty_emails_are_masked(
    client: AsyncClient, admin_user: dict, registered_user: dict, booster_user: dict
):
    boss, booster = registered_user, booster_user
    boss_email, booster_email = boss["user"]["email"], booster["user"]["email"]
    await _fund(client, admin_user, boss)
    order = await _publish(client, boss)
    assert (await client.put(f"/orders/{order['id']}/accept", headers=auth_header(booster))).status_code == 200

    # 打手看订单：发布人邮箱脱敏
    detail = (await client.get(f"/orders/{order['id']}", headers=auth_header(booster))).text
    assert boss_email not in detail
    assert _masked(boss_email) in detail

    # 老板看名额：打手邮箱脱敏
    claims = (await client.get(f"/orders/{order['id']}/claims", headers=auth_header(boss))).json()["items"]
    assert claims[0]["booster_email"] == _masked(booster_email)

    # 聊天会话里的对方信息同样脱敏
    conv = await client.post(
        "/chat/conversations",
        headers=auth_header(booster),
        json={"target_user_id": boss["user"]["id"], "order_id": order["id"]},
    )
    assert conv.status_code == 200, conv.text
    assert boss_email not in conv.text
    listing = await client.get("/chat/conversations", headers=auth_header(boss))
    assert booster_email not in listing.text

    # 自己的资料仍是完整邮箱
    me = (await client.get("/auth/me", headers=auth_header(boss))).json()
    assert me["email"] == boss_email


async def test_dashboard_counts_only_boosters(
    client: AsyncClient, admin_user: dict, registered_user: dict, booster_user: dict
):
    overview = (await client.get("/admin/dashboard/overview", headers=auth_header(admin_user))).json()
    # 用户：管理员 + 老板 + 打手；打手只有 1 个
    assert overview["total_users"] == 3
    assert overview["total_boosters"] == 1

    ranking = await client.get("/admin/dashboard/booster-ranking", headers=auth_header(admin_user))
    if ranking.status_code == 200:
        ids = {item["user_id"] for item in ranking.json()["items"]}
        assert registered_user["user"]["id"] not in ids
