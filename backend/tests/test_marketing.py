"""营销：优惠券、新人首单立减、邀请返利（2026-11-29）。

重点验证资金：老板只付差价、平台补贴进托管、结算不受影响、
取消 / 关闭名额按比例收回补贴，补贴永远不进老板可用余额。
"""

import asyncio
from decimal import Decimal
from uuid import uuid4

from httpx import AsyncClient
from sqlalchemy import select

from app.models.wallet import Wallet
from tests.conftest import auth_header


async def _fund(client, admin_user, user, amount=1000):
    resp = await client.post(
        f"/admin/wallets/{user['user']['id']}/adjust",
        json={"amount": amount, "reason": "test"},
        headers=auth_header(admin_user),
    )
    assert resp.status_code in (200, 201), resp.text


async def _template(client, admin_user, **overrides) -> dict:
    payload = {
        "name": "满100减20", "discount_amount": "20", "min_order_amount": "100", "valid_days": 7,
        "scope": "ALL", "per_user_limit": 1, "claimable": True, "auto_issue": "NONE",
        "first_order_only": False, "is_active": True,
    }
    payload.update(overrides)
    resp = await client.post("/admin/marketing/templates", json=payload, headers=auth_header(admin_user))
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _claim(client, user, template_id) -> dict:
    resp = await client.post(f"/marketing/coupon-center/{template_id}/claim", headers=auth_header(user))
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _wallet(db_session, user) -> tuple[Decimal, Decimal]:
    await db_session.commit()
    wallet = (await db_session.execute(select(Wallet).where(Wallet.user_id == user["user"]["id"]))).scalar_one()
    await db_session.refresh(wallet)
    return Decimal(str(wallet.available_balance)), Decimal(str(wallet.frozen_balance))


async def _publish(client, boss, *, price="100.00", coupon_id=None, max_claims=1):
    body = {"game_name": "王者荣耀", "current_rank": "钻石", "target_rank": "王者", "price": price, "max_claims": max_claims}
    if coupon_id is not None:
        body["coupon_id"] = coupon_id
    return await client.post("/orders/create", json=body, headers=auth_header(boss))


async def test_custom_checkout_confirms_coupon_and_replays_once(client, admin_user, registered_user, booster_user, db_session):
    await _fund(client, admin_user, registered_user, amount=100)
    template = await _template(client, admin_user, discount_amount="2", min_order_amount="5", scope="CUSTOM")
    coupon = await _claim(client, registered_user, template["id"])
    headers = auth_header(registered_user)
    form = {
        "game_name": "验收", "price": "10.01", "max_claims": 3, "coupon_id": coupon["id"],
        "title": f"指定{booster_user['user']['username']}", "designated_booster_id": None,
        "checkout": {"intent_id": str(uuid4()), "unit_price": "10.01", "payable": "30.03"},
    }
    stale = await client.post("/orders/create", headers=headers, json=form)
    assert stale.status_code == 409, stale.text
    assert stale.json()["detail"]["code"] == "quote_changed"
    assert Decimal(stale.json()["detail"]["payable"]) == Decimal("28.03")
    assert await _wallet(db_session, registered_user) == (Decimal("100.00"), Decimal("0.00"))

    form["checkout"]["payable"] = "28.03"
    first, retry = await asyncio.gather(*(client.post("/orders/create", headers=headers, json=form) for _ in range(2)))
    assert first.status_code == retry.status_code == 201, (first.text, retry.text)
    assert first.json()["id"] == retry.json()["id"]
    assert first.json()["max_claims"] == 3 and first.json()["designated_booster_id"] is None
    assert await _wallet(db_session, registered_user) == (Decimal("71.97"), Decimal("30.03"))
    conflict = await client.post("/orders/create", headers=headers, json={**form, "title": "另一份订单"})
    assert conflict.status_code == 409 and conflict.json()["detail"]["order_id"] == first.json()["id"]


async def test_admin_custom_checkout_confirms_zero_payable_at_one_cent(client, admin_user):
    headers = auth_header(admin_user)
    form = {"game_name": "验收", "price": "0.01",
            "checkout": {"intent_id": str(uuid4()), "unit_price": "0.01", "payable": "0.01"}}
    stale = await client.post("/orders/create", headers=headers, json=form)
    assert stale.status_code == 409 and Decimal(stale.json()["detail"]["payable"]) == 0
    form["checkout"]["payable"] = "0.00"
    first = await client.post("/orders/create", headers=headers, json=form)
    replay = await client.post("/orders/create", headers=headers, json=form)
    assert first.status_code == replay.status_code == 201, (first.text, replay.text)
    assert first.json()["id"] == replay.json()["id"]


async def _settle_one(client, boss, booster, order_id):
    assert (await client.put(f"/orders/{order_id}/accept", headers=auth_header(booster))).status_code == 200
    assert (await client.put(f"/orders/{order_id}/deliver", headers=auth_header(booster))).status_code == 200
    claims = (await client.get(f"/orders/{order_id}/claims", headers=auth_header(boss))).json()["items"]
    claim = next(c for c in claims if c["booster_id"] == booster["user"]["id"])
    resp = await client.put(
        f"/orders/{order_id}/claims/{claim['id']}/review", json={"action": "approve"}, headers=auth_header(boss)
    )
    assert resp.status_code == 200, resp.text


async def test_coupon_discount_is_platform_funded(client, admin_user, registered_user, booster_user, db_session):
    await client.put("/admin/service-fee/settings", json={"service_fee_rate": "10"}, headers=auth_header(admin_user))
    template = await _template(client, admin_user)
    await _fund(client, admin_user, registered_user, 1000)
    coupon = await _claim(client, registered_user, template["id"])

    options = (
        await client.get("/marketing/checkout-coupons?scope=CUSTOM&total=100", headers=auth_header(registered_user))
    ).json()
    assert options[0]["usable"] is True and Decimal(options[0]["discount"]) == Decimal("20.00")

    created = await _publish(client, registered_user, coupon_id=coupon["id"])
    assert created.status_code == 201, created.text
    order = created.json()
    assert Decimal(order["coupon_discount"]) == Decimal("20.00")
    available, frozen = await _wallet(db_session, registered_user)
    assert available == Decimal("920.00")  # 只付差价 80
    assert frozen == Decimal("100.00")     # 托管仍是整单 100（含平台补贴 20）

    mine = (await client.get("/marketing/coupons", headers=auth_header(registered_user))).json()
    assert mine[0]["status"] == "USED" and mine[0]["order_id"] == order["id"]

    await _settle_one(client, registered_user, booster_user, order["id"])
    booster_available, _ = await _wallet(db_session, booster_user)
    assert booster_available == Decimal("90.00")  # 打手按原价结算，不受优惠影响
    available, frozen = await _wallet(db_session, registered_user)
    assert (available, frozen) == (Decimal("920.00"), Decimal("0.00"))

    summary = (await client.get("/admin/finance/summary", headers=auth_header(admin_user))).json()["totals"]
    assert Decimal(summary["coupon_subsidy"]) == Decimal("20.00")
    assert Decimal(summary["platform_net"]) == Decimal("-10.00")  # 服务费 10 - 补贴 20
    overview = (await client.get("/admin/marketing/overview", headers=auth_header(admin_user))).json()
    assert overview["used"] == 1 and Decimal(overview["subsidy_total"]) == Decimal("20.00")


async def test_cancel_returns_only_what_the_boss_paid_and_restores_coupon(
    client, admin_user, registered_user, db_session
):
    template = await _template(client, admin_user)
    await _fund(client, admin_user, registered_user, 100)
    coupon = await _claim(client, registered_user, template["id"])
    order = (await _publish(client, registered_user, coupon_id=coupon["id"])).json()

    cancelled = await client.put(f"/orders/{order['id']}/cancel", headers=auth_header(registered_user))
    assert cancelled.status_code == 200, cancelled.text
    available, frozen = await _wallet(db_session, registered_user)
    # 原有 100，付了 80，退回 80：补贴 20 收回平台，没有进老板余额
    assert (available, frozen) == (Decimal("100.00"), Decimal("0.00"))
    mine = (await client.get("/marketing/coupons", headers=auth_header(registered_user))).json()
    assert mine[0]["status"] == "UNUSED" and mine[0]["order_id"] is None


async def test_multi_claim_order_shares_subsidy_proportionally(
    client, admin_user, registered_user, booster_user, db_session
):
    template = await _template(client, admin_user, name="立减10", discount_amount="10", min_order_amount="0")
    await _fund(client, admin_user, registered_user, 200)
    coupon = await _claim(client, registered_user, template["id"])
    order = (await _publish(client, registered_user, price="50.00", max_claims=2, coupon_id=coupon["id"])).json()
    available, frozen = await _wallet(db_session, registered_user)
    assert (available, frozen) == (Decimal("110.00"), Decimal("100.00"))

    await _settle_one(client, registered_user, booster_user, order["id"])
    closed = await client.put(
        f"/orders/{order['id']}/claim-control", json={"action": "close"}, headers=auth_header(admin_user)
    )
    assert closed.status_code == 200, closed.text
    available, frozen = await _wallet(db_session, registered_user)
    # 剩余一个名额 50 退回：其中补贴占 10/100 → 收回 5，老板拿回 45
    assert (available, frozen) == (Decimal("155.00"), Decimal("0.00"))
    mine = (await client.get("/marketing/coupons", headers=auth_header(registered_user))).json()
    assert mine[0]["status"] == "USED"  # 已经有打款，券不退


async def test_coupon_rules(client, admin_user, registered_user, db_session):
    await _fund(client, admin_user, registered_user, 1000)
    product_only = await _template(client, admin_user, name="商品券", scope="PRODUCT", min_order_amount="0", discount_amount="5")
    threshold = await _template(client, admin_user, name="满200减30", discount_amount="30", min_order_amount="200")
    c1 = await _claim(client, registered_user, product_only["id"])
    c2 = await _claim(client, registered_user, threshold["id"])

    wrong_scope = await _publish(client, registered_user, coupon_id=c1["id"])
    assert wrong_scope.status_code == 400 and "平台商品" in wrong_scope.text
    below = await _publish(client, registered_user, coupon_id=c2["id"])
    assert below.status_code == 400 and "满 ¥200" in below.text

    # 每人限领 1 张
    again = await client.post(f"/marketing/coupon-center/{threshold['id']}/claim", headers=auth_header(registered_user))
    assert again.status_code == 400

    # 用过的券不能再用
    ok = await _publish(client, registered_user, price="250.00", coupon_id=c2["id"])
    assert ok.status_code == 201, ok.text
    reuse = await _publish(client, registered_user, price="250.00", coupon_id=c2["id"])
    assert reuse.status_code == 400

    # 管理员发单不能用券
    admin_coupon = await client.post(
        f"/admin/marketing/templates/{product_only['id']}/grant",
        json={"user_id": admin_user["user"]["id"]},
        headers=auth_header(admin_user),
    )
    assert admin_coupon.status_code == 200
    blocked = await _publish(client, admin_user, coupon_id=admin_coupon.json()["id"])
    assert blocked.status_code == 400


async def test_total_quantity_limit(client, admin_user, registered_user, booster_user):
    template = await _template(client, admin_user, total_quantity=1)
    await _claim(client, registered_user, template["id"])
    sold_out = await client.post(f"/marketing/coupon-center/{template['id']}/claim", headers=auth_header(booster_user))
    assert sold_out.status_code == 400
    center = (await client.get("/marketing/coupon-center", headers=auth_header(booster_user))).json()
    assert center[0]["remaining"] == 0


async def test_new_user_first_order_coupon_and_invite_rebate(
    client, admin_user, booster_user, make_captcha, db_session
):
    await _template(
        client, admin_user, name="新人首单立减", discount_amount="15", min_order_amount="0",
        claimable=False, auto_issue="NEW_USER", first_order_only=True,
    )
    await _template(
        client, admin_user, name="邀请奖励", discount_amount="10", min_order_amount="0",
        claimable=False, auto_issue="INVITE_INVITER",
    )
    await _template(
        client, admin_user, name="好友专享", discount_amount="5", min_order_amount="0",
        claimable=False, auto_issue="INVITE_INVITEE",
    )

    async def register(email, name, invite=None):
        body = {"email": email, "username": name, "password": "TestPass123", **make_captcha()}
        if invite:
            body["invite_code"] = invite
        resp = await client.post("/auth/register", json=body)
        assert resp.status_code == 201, resp.text
        return resp.json()

    inviter = await register("inviter@example.com", "邀请人")
    invite = (await client.get("/marketing/invite", headers=auth_header(inviter))).json()
    assert len(invite["code"]) == 8 and invite["inviter_rewards"] == ["邀请奖励（立减 ¥10）"]

    invitee = await register("invitee@example.com", "被邀请人", invite=invite["code"])
    coupons = (await client.get("/marketing/coupons", headers=auth_header(invitee))).json()
    assert sorted(c["name"] for c in coupons) == ["好友专享", "新人首单立减"]
    first_order_coupon = next(c for c in coupons if c["name"] == "新人首单立减")

    await _fund(client, admin_user, invitee, 500)
    order = (await _publish(client, invitee, coupon_id=first_order_coupon["id"])).json()
    assert Decimal(order["coupon_discount"]) == Decimal("15.00")

    # 首单券只能首单用：再领一张同类券（后台发放）也用不了
    granted = await client.post(
        "/admin/marketing/templates/1/grant", json={"user_id": invitee["user"]["id"]}, headers=auth_header(admin_user)
    )
    assert granted.status_code == 200
    second = await _publish(client, invitee, coupon_id=granted.json()["id"])
    assert second.status_code == 400 and "首单" in second.text

    # 被邀请人首单完成 → 邀请人拿到返利券；再完成一单不重复返
    await _settle_one(client, invitee, booster_user, order["id"])
    # 邀请人注册时也拿到了新人券；这里只看返利券
    rewards = [c for c in (await client.get("/marketing/coupons", headers=auth_header(inviter))).json() if c["source"] == "INVITE"]
    assert [c["name"] for c in rewards] == ["邀请奖励"]
    another = (await _publish(client, invitee)).json()
    await _settle_one(client, invitee, booster_user, another["id"])
    rewards = [c for c in (await client.get("/marketing/coupons", headers=auth_header(inviter))).json() if c["source"] == "INVITE"]
    assert len(rewards) == 1
    invite = (await client.get("/marketing/invite", headers=auth_header(inviter))).json()
    assert invite["invited"] == 1 and invite["rewarded"] == 1


async def test_self_invite_and_unknown_code_are_ignored(client, make_captcha):
    resp = await client.post(
        "/auth/register",
        json={"email": "solo@example.com", "username": "独行", "password": "TestPass123",
              "invite_code": "NOSUCHCODE", **make_captcha()},
    )
    assert resp.status_code == 201, resp.text


async def test_marketing_admin_endpoints_require_admin(client, registered_user):
    assert (await client.get("/admin/marketing/templates", headers=auth_header(registered_user))).status_code == 403
    bad = await client.post(
        "/admin/marketing/templates",
        json={"name": "x", "discount_amount": "50", "min_order_amount": "20"},
        headers=auth_header(registered_user),
    )
    assert bad.status_code in (403, 422)


async def test_after_sale_cannot_refund_the_platform_subsidy(
    client, admin_user, registered_user, booster_user, db_session
):
    template = await _template(client, admin_user)
    await _fund(client, admin_user, registered_user, 100)
    coupon = await _claim(client, registered_user, template["id"])
    order = (await _publish(client, registered_user, coupon_id=coupon["id"])).json()
    await _settle_one(client, registered_user, booster_user, order["id"])

    too_much = await client.post(
        f"/orders/{order['id']}/after-sales",
        json={"reason": "服务没有按约完成，申请退款", "amount": "100.00", "images": []},
        headers=auth_header(registered_user),
    )
    assert too_much.status_code == 400 and "实付 ¥80.00" in too_much.text
    ok = await client.post(
        f"/orders/{order['id']}/after-sales",
        json={"reason": "服务没有按约完成，申请退款", "amount": "80.00", "images": []},
        headers=auth_header(registered_user),
    )
    assert ok.status_code in (200, 201), ok.text

async def test_three_coupon_slots_distribute_exact_cash_cents(
    client, admin_user, registered_user, booster_user, db_session, make_captcha
):
    from tests.test_settlement_pause_dispute import _register_booster
    template = await _template(client, admin_user, discount_amount="1", min_order_amount="10")
    await _fund(client, admin_user, registered_user, 30)
    coupon = await _claim(client, registered_user, template["id"])
    response = await _publish(client, registered_user, price="10", max_claims=3, coupon_id=coupon["id"])
    assert response.status_code == 201, response.text
    oid = response.json()["id"]
    workers = [booster_user]
    for n in (2, 3):
        workers.append(await _register_booster(client, db_session, make_captcha, f"slot{n}@example.com", f"SlotUser{n}"))
    for worker in workers:
        await _settle_one(client, registered_user, worker, oid)
    detail = await client.get(f"/orders/{oid}", headers=auth_header(registered_user))
    caps = detail.json()["after_sale_max_amount_by_booster"]
    assert [Decimal(caps[str(w["user"]["id"])]) for w in workers] == [Decimal("9.67"), Decimal("9.67"), Decimal("9.66")]
