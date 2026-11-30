"""
老板端（2026-11-29，docs/ROADMAP.md）：角色拆分、平台商品目录、达人、商品下单。
"""

from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from tests.conftest import auth_header


def _checkout(unit_price, quantity=1):
    from uuid import uuid4

    return {"intent_id": str(uuid4()), "unit_price": str(unit_price),
            "payable": str(Decimal(str(unit_price)) * Decimal(str(quantity)))}


async def _fund(client: AsyncClient, admin: dict, user_id: int, amount: str = "500.00") -> None:
    resp = await client.post(
        f"/admin/users/{user_id}/adjust-balance",
        json={"amount": amount, "reason": "测试充值"},
        headers=auth_header(admin),
    )
    assert resp.status_code == 200, resp.text


async def _create_product(client: AsyncClient, admin: dict, **overrides) -> dict:
    category = await client.post(
        "/admin/product-categories", json={"name": "手游大神"}, headers=auth_header(admin)
    )
    assert category.status_code == 201, category.text
    payload = {
        "title": "机密 30 保底 500W",
        "subtitle": "体验单",
        "category_id": category.json()["id"],
        "tags": ["体验单"],
        "detail": "<p>只打机密</p><script>alert(1)</script>",
        "skus": [
            {"name": "普通打手", "price": "30.00"},
            {"name": "王牌打手", "price": "45.00", "required_level": "ACE"},
        ],
        **overrides,
    }
    resp = await client.post("/admin/products", json=payload, headers=auth_header(admin))
    assert resp.status_code == 201, resp.text
    return resp.json()


def _sku(product: dict, name: str) -> dict:
    return next(s for s in product["skus"] if s["name"] == name)


# ── 角色拆分 ─────────────────────────────────────────────────────────────


async def test_registered_user_is_boss_and_cannot_use_hall(
    client: AsyncClient, registered_user: dict
):
    assert registered_user["user"]["role"] == "USER"
    me = await client.get("/auth/me", headers=auth_header(registered_user))
    assert me.json()["role"] == "USER"
    assert me.json()["display_role"] == "USER"

    hall = await client.get("/orders/", headers=auth_header(registered_user))
    assert hall.status_code == 403
    digest = await client.get("/orders/hall-digest", headers=auth_header(registered_user))
    assert digest.status_code == 403
    # 「我的派单」仍可访问
    mine = await client.get("/orders/?mine_published=true", headers=auth_header(registered_user))
    assert mine.status_code == 200


async def test_boss_cannot_accept_but_booster_can(
    client: AsyncClient, registered_user: dict, booster_user: dict, admin_user: dict
):
    created = await client.post(
        "/orders/create",
        json={"game_name": "测试游戏", "price": "20.00"},
        headers=auth_header(admin_user),
    )
    assert created.status_code == 201, created.text
    order_id = created.json()["id"]

    boss_accept = await client.put(f"/orders/{order_id}/accept", headers=auth_header(registered_user))
    assert boss_accept.status_code == 403
    assert "入驻" in boss_accept.json()["detail"]

    booster_accept = await client.put(f"/orders/{order_id}/accept", headers=auth_header(booster_user))
    assert booster_accept.status_code == 200, booster_accept.text


async def test_admin_can_promote_and_demote_booster(
    client: AsyncClient, registered_user: dict, admin_user: dict
):
    user_id = registered_user["user"]["id"]
    resp = await client.put(
        f"/admin/boosters/{user_id}",
        json={"role": "BOOSTER", "booster_level": "ACE"},
        headers=auth_header(admin_user),
    )
    assert resp.status_code == 200
    assert (await client.get("/auth/me", headers=auth_header(registered_user))).status_code == 401
    login = await client.post("/auth/login", json={"email": registered_user["user"]["email"], "password": "TestPass123"})
    assert login.status_code == 200
    registered_user = login.json()
    me = await client.get("/auth/me", headers=auth_header(registered_user))
    assert me.json()["role"] == "BOOSTER"
    assert me.json()["booster_level"] == "ACE"

    resp = await client.put(
        f"/admin/boosters/{user_id}", json={"role": "USER"}, headers=auth_header(admin_user)
    )
    assert resp.status_code == 200
    assert (await client.get("/auth/me", headers=auth_header(registered_user))).status_code == 401
    login = await client.post("/auth/login", json={"email": registered_user["user"]["email"], "password": "TestPass123"})
    assert login.status_code == 200
    registered_user = login.json()
    me = await client.get("/auth/me", headers=auth_header(registered_user))
    assert me.json()["role"] == "USER"


async def test_non_admin_cannot_manage_catalog(client: AsyncClient, registered_user: dict):
    resp = await client.post(
        "/admin/product-categories", json={"name": "x"}, headers=auth_header(registered_user)
    )
    assert resp.status_code == 403


# ── 商品目录 ─────────────────────────────────────────────────────────────


async def test_public_catalog_lists_active_products_and_sanitizes_detail(
    client: AsyncClient, admin_user: dict
):
    product = await _create_product(client, admin_user)
    assert "<script>" not in (product["detail"] or "")

    categories = await client.get("/products/categories")
    assert categories.status_code == 200
    assert categories.json()[0]["product_count"] == 1

    listing = await client.get("/products")
    assert listing.status_code == 200
    item = listing.json()["items"][0]
    assert item["title"] == "机密 30 保底 500W"
    assert Decimal(item["min_price"]) == Decimal("30.00")

    detail = await client.get(f"/products/{product['id']}")
    assert detail.status_code == 200
    assert detail.json()["today_ordered"] is None  # 未登录

    # 下架后公开接口不可见，管理端仍可见
    await client.delete(f"/admin/products/{product['id']}", headers=auth_header(admin_user))
    assert (await client.get(f"/products/{product['id']}")).status_code == 404
    assert (await client.get("/products")).json()["total"] == 0
    admin_detail = await client.get(f"/admin/products/{product['id']}", headers=auth_header(admin_user))
    assert admin_detail.status_code == 200


async def test_update_product_skus_deactivates_missing_ones(client: AsyncClient, admin_user: dict):
    product = await _create_product(client, admin_user)
    normal = _sku(product, "普通打手")
    resp = await client.put(
        f"/admin/products/{product['id']}",
        json={"skus": [{"id": normal["id"], "name": "普通打手", "price": "35.00"}]},
        headers=auth_header(admin_user),
    )
    assert resp.status_code == 200, resp.text
    skus = {s["name"]: s for s in resp.json()["skus"]}
    assert Decimal(skus["普通打手"]["price"]) == Decimal("35.00")
    assert skus["王牌打手"]["is_active"] is False  # 未出现的规格只下架不删除

    public = await client.get(f"/products/{product['id']}")
    assert [s["name"] for s in public.json()["skus"]] == ["普通打手"]


# ── 达人 ─────────────────────────────────────────────────────────────────


async def test_booster_profile_and_product_selection(
    client: AsyncClient, booster_user: dict, registered_user: dict, admin_user: dict
):
    product = await _create_product(client, admin_user)

    resp = await client.put(
        "/boosters/me/profile",
        json={"work_status": "BUSY", "gender": "FEMALE", "bio": "熟图大坝"},
        headers=auth_header(booster_user),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["work_status"] == "BUSY"

    resp = await client.put(
        "/boosters/me/products",
        json={"product_ids": [product["id"]]},
        headers=auth_header(booster_user),
    )
    assert resp.json()["product_ids"] == [product["id"]]

    # 老板不能改达人资料
    denied = await client.put(
        "/boosters/me/profile", json={"work_status": "BUSY"}, headers=auth_header(registered_user)
    )
    assert denied.status_code == 403

    listing = await client.get("/boosters", params={"product_id": product["id"]})
    assert listing.status_code == 200
    cards = listing.json()["items"]
    assert len(cards) == 1
    assert cards[0]["bio"] == "熟图大坝"
    assert cards[0]["services"][0]["kind"] == "PRODUCT"
    assert "email" not in cards[0]

    # 老板不出现在达人列表
    usernames = {c["username"] for c in (await client.get("/boosters")).json()["items"]}
    assert registered_user["user"]["username"] not in usernames


# ── 商品下单 ─────────────────────────────────────────────────────────────


async def test_boss_orders_product_with_escrow_and_hall_scope(
    client: AsyncClient,
    db_session: AsyncSession,
    registered_user: dict,
    booster_user: dict,
    admin_user: dict,
):
    product = await _create_product(client, admin_user, daily_limit=2)
    boss_id = registered_user["user"]["id"]
    await _fund(client, admin_user, boss_id, "100.00")

    # 打手未勾选该商品时看不到商品单
    ace_sku = _sku(product, "王牌打手")
    resp = await client.post(
        f"/products/{product['id']}/order",
        json={"checkout": _checkout(ace_sku["price"]), "sku_id": ace_sku["id"], "boss_contact": "wx_boss"},
        headers=auth_header(registered_user),
    )
    assert resp.status_code == 201, resp.text
    order = resp.json()
    assert order["order_source"] == "PRODUCT"
    assert order["sku_snapshot"]["sku_name"] == "王牌打手"
    assert Decimal(order["price"]) == Decimal("45.00")

    wallet = (await client.get("/wallet", headers=auth_header(registered_user))).json()
    assert Decimal(wallet["available_balance"]) == Decimal("55.00")
    assert Decimal(wallet["frozen_balance"]) == Decimal("45.00")

    def hall_ids(data: dict) -> list[int]:
        return [o["id"] for o in data["items"]]

    hall = (await client.get("/orders/", headers=auth_header(booster_user))).json()
    assert order["id"] not in hall_ids(hall)

    # 下单后运营将实时规格改为普通，原单仍按购买时的王牌档履约。
    from app.models.product import ProductSku
    sku_row = await db_session.get(ProductSku, ace_sku["id"])
    sku_row.required_level = "NORMAL"
    await db_session.commit()

    # 勾选商品后仍看不到：规格要求王牌，打手是普通等级
    await client.put(
        "/boosters/me/products", json={"product_ids": [product["id"]]}, headers=auth_header(booster_user)
    )
    hall = (await client.get("/orders/", headers=auth_header(booster_user))).json()
    assert order["id"] not in hall_ids(hall)
    denied = await client.put(f"/orders/{order['id']}/accept", headers=auth_header(booster_user))
    assert denied.status_code == 403

    detail_path = f"/orders/{order['id']}"
    assert (await client.get(detail_path, headers=auth_header(booster_user))).status_code == 403
    consult = {"target_user_id": boss_id, "order_id": order["id"]}
    assert (await client.post("/chat/conversations", json=consult, headers=auth_header(booster_user))).status_code == 403

    # 升为王牌后可见、可接
    booster = (
        await db_session.execute(select(User).where(User.email == "booster@example.com"))
    ).scalar_one()
    booster.booster_level = "ACE"
    await db_session.commit()
    hall = (await client.get("/orders/", headers=auth_header(booster_user))).json()
    assert order["id"] in hall_ids(hall)
    assert (await client.get(detail_path, headers=auth_header(booster_user))).status_code == 200
    assert (await client.post("/chat/conversations", json=consult, headers=auth_header(booster_user))).status_code == 200
    accepted = await client.put(f"/orders/{order['id']}/accept", headers=auth_header(booster_user))
    assert accepted.status_code == 200, accepted.text

    # 已售 +1；每日限购 2 次：再下 1 单可以，第 3 单被拒
    detail = (await client.get(f"/products/{product['id']}", headers=auth_header(registered_user))).json()
    assert detail["sold_count"] == 1
    assert detail["today_ordered"] == 1
    normal_sku = _sku(product, "普通打手")
    second = await client.post(
        f"/products/{product['id']}/order",
        json={"checkout": _checkout(normal_sku["price"]), "sku_id": normal_sku["id"], "boss_contact": "wx_boss"},
        headers=auth_header(registered_user),
    )
    assert second.status_code == 201, second.text
    third = await client.post(
        f"/products/{product['id']}/order",
        json={"checkout": _checkout(normal_sku["price"]), "sku_id": normal_sku["id"], "boss_contact": "wx_boss"},
        headers=auth_header(registered_user),
    )
    assert third.status_code == 400
    assert "限购" in third.json()["detail"]


async def test_product_order_rejects_insufficient_balance_and_bad_designation(
    client: AsyncClient, registered_user: dict, booster_user: dict, admin_user: dict
):
    product = await _create_product(client, admin_user)
    normal_sku = _sku(product, "普通打手")

    broke = await client.post(
        f"/products/{product['id']}/order",
        json={"checkout": _checkout(normal_sku["price"]), "sku_id": normal_sku["id"], "boss_contact": "wx_boss"},
        headers=auth_header(registered_user),
    )
    assert broke.status_code == 400
    assert "余额不足" in broke.json()["detail"]

    await _fund(client, admin_user, registered_user["user"]["id"])
    booster_id = (await client.get("/auth/me", headers=auth_header(booster_user))).json()["id"]

    # 达人没勾选该商品，不能被指定
    not_offered = await client.post(
        f"/products/{product['id']}/order",
        json={"checkout": _checkout(normal_sku["price"]), "sku_id": normal_sku["id"], "boss_contact": "wx_boss", "designated_booster_id": booster_id},
        headers=auth_header(registered_user),
    )
    assert not_offered.status_code == 400

    await client.put(
        "/boosters/me/products", json={"product_ids": [product["id"]]}, headers=auth_header(booster_user)
    )
    designated = await client.post(
        f"/products/{product['id']}/order",
        json={"checkout": _checkout(normal_sku["price"]), "sku_id": normal_sku["id"], "boss_contact": "wx_boss", "designated_booster_id": booster_id},
        headers=auth_header(registered_user),
    )
    assert designated.status_code == 201, designated.text
    assert designated.json()["designated_booster_id"] == booster_id

    # 管理员不能买商品
    admin_buy = await client.post(
        f"/products/{product['id']}/order",
        json={"checkout": _checkout(normal_sku["price"]), "sku_id": normal_sku["id"], "boss_contact": "x"},
        headers=auth_header(admin_user),
    )
    assert admin_buy.status_code == 403


async def test_customer_rank_masks_names(
    client: AsyncClient, registered_user: dict, admin_user: dict
):
    product = await _create_product(client, admin_user)
    await _fund(client, admin_user, registered_user["user"]["id"])
    bought = await client.post(
        f"/products/{product['id']}/order",
        json={"checkout": _checkout("30", 2), "quantity": 2, "sku_id": _sku(product, "普通打手")["id"], "boss_contact": "wx"},
        headers=auth_header(registered_user),
    )
    assert bought.status_code == 201, bought.text
    from tests.test_marketing import _claim, _publish, _template
    template = await _template(client, admin_user)
    coupon = await _claim(client, registered_user, template["id"])
    two_seats = await _publish(client, registered_user, price="55", max_claims=2, coupon_id=coupon["id"])
    assert two_seats.status_code == 201, two_seats.text
    rank = await client.get("/products/leaderboard/customers", params={"period": "all"})
    assert rank.status_code == 200
    items = rank.json()["items"]
    assert items[0]["display_name"] != registered_user["user"]["username"]
    assert "*" in items[0]["display_name"]
    assert Decimal(items[0]["total_amount"]) == Decimal("150.00")  # 30 × 2 items + 55 × 2 seats − 20


async def test_admin_can_upload_product_image(
    client: AsyncClient, admin_user: dict, registered_user: dict, tmp_path, monkeypatch
):
    import struct
    import zlib

    from app.core.config import settings

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))

    def tiny_png() -> bytes:
        rows = b"".join(b"\x00" + b"\x10\x20\x30" * 4 for _ in range(4))

        def chunk(tag: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows))
            + chunk(b"IEND", b"")
        )

    files = {"image": ("cover.png", tiny_png(), "image/png")}
    denied = await client.post(
        "/admin/products/upload-image", files=files, headers=auth_header(registered_user)
    )
    assert denied.status_code == 403

    files = {"image": ("cover.png", tiny_png(), "image/png")}
    resp = await client.post("/admin/products/upload-image", files=files, headers=auth_header(admin_user))
    assert resp.status_code == 200, resp.text
    assert resp.json()["url"].startswith("/uploads/products/")


# ── 2026-11-29 全面检查补充的回归用例 ─────────────────────────────────────


async def test_booster_list_puts_ace_before_normal(
    client: AsyncClient, db_session: AsyncSession, booster_user: dict, registered_user: dict
):
    """等级排序按业务高低（ACE 在前），不能按字符串 DESC（"NORMAL" > "ACE"）。"""
    from app.models.user import UserRole

    ace = await db_session.get(User, registered_user["user"]["id"])
    ace.role = UserRole.BOOSTER
    ace.booster_level = "ACE"
    normal = await db_session.get(User, booster_user["user"]["id"])
    normal.booster_level = "NORMAL"
    await db_session.commit()

    items = (await client.get("/boosters")).json()["items"]
    ids = [card["id"] for card in items]
    assert ids.index(ace.id) < ids.index(normal.id)


async def test_directory_ranks_all_aces_before_paginating(client: AsyncClient, db_session: AsyncSession):
    from app.models.user import UserRole

    for name, level, status in (
        ("normal_available", "NORMAL", "AVAILABLE"),
        ("ace_resting", "ACE", "RESTING"),
        ("ace_busy_z", "ACE", "BUSY"),
        ("normal_busy", "NORMAL", "BUSY"),
        ("ace_busy_a", "ACE", "BUSY"),
    ):
        db_session.add(
            User(
                username=name,
                email=f"{name}@example.com",
                hashed_password="x",
                role=UserRole.BOOSTER,
                booster_level=level,
                work_status=status,
            )
        )
    await db_session.commit()

    async def usernames(**params):
        response = await client.get("/boosters", params=params)
        assert response.status_code == 200, response.text
        return [card["username"] for card in response.json()["items"]]

    assert await usernames(sort="level", page=1, page_size=2) == ["ace_busy_z", "ace_busy_a"]
    assert await usernames(sort="level", page=2, page_size=2) == ["ace_resting", "normal_available"]
    assert await usernames(sort="level", page=3, page_size=2) == ["normal_busy"]
    assert await usernames(sort="level", level="NORMAL") == ["normal_available", "normal_busy"]
    assert await usernames(sort="level", level="ACE") == ["ace_busy_z", "ace_busy_a", "ace_resting"]
    assert await usernames(sort="level", work_status="BUSY") == ["ace_busy_z", "ace_busy_a", "normal_busy"]
    assert await usernames(page_size=1) == ["normal_available"]


async def test_product_sold_count_adds_quantity_atomically(
    client: AsyncClient, admin_user: dict, registered_user: dict
):
    product = await _create_product(client, admin_user)
    await _fund(client, admin_user, registered_user["user"]["id"])
    sku = _sku(product, "普通打手")
    for quantity in (2, 3):
        resp = await client.post(
            f"/products/{product['id']}/order",
            json={"checkout": _checkout(sku["price"], quantity), "sku_id": sku["id"], "quantity": quantity, "boss_contact": "wx_boss"},
            headers=auth_header(registered_user),
        )
        assert resp.status_code == 201, resp.text
    detail = (await client.get(f"/products/{product['id']}")).json()
    assert detail["sold_count"] == 5


async def test_default_admin_email_is_not_auto_promoted(
    db_session: AsyncSession, monkeypatch
):
    """抢注 DEFAULT_ADMIN_EMAIL 的普通账号，重启引导时不能被提成管理员。"""
    from app.core.config import settings
    from app.models.user import UserRole
    from app.services.user_service import get_user_service

    monkeypatch.setattr(settings, "DEFAULT_ADMIN_EMAIL", "squatter@example.com")
    db_session.add(
        User(
            email="squatter@example.com",
            username="Squatter",
            hashed_password="x",
            role=UserRole.USER,
            is_active=True,
        )
    )
    await db_session.commit()

    assert await get_user_service(db_session).ensure_default_admin() is None
    user = (
        await db_session.execute(select(User).where(User.email == "squatter@example.com"))
    ).scalar_one()
    assert user.role == UserRole.USER


async def test_integrity_and_data_errors_are_not_reported_as_503():
    """IntegrityError/DataError 是 DBAPIError 子类，不能落进「数据库不可用」503。"""
    from sqlalchemy.exc import DataError, IntegrityError
    from starlette.requests import Request

    from app.main import app

    request = Request({"type": "http", "method": "POST", "path": "/x", "headers": []})
    conflict = await app.exception_handlers[IntegrityError](
        request, IntegrityError("INSERT", {}, Exception("Duplicate entry"))
    )
    assert conflict.status_code == 409
    bad = await app.exception_handlers[DataError](
        request, DataError("INSERT", {}, Exception("Data too long"))
    )
    assert bad.status_code == 400


async def test_daily_limit_counts_units_not_orders(
    client: AsyncClient, admin_user: dict, registered_user: dict
):
    product = await _create_product(client, admin_user, daily_limit=3)
    await _fund(client, admin_user, registered_user["user"]["id"])
    sku = _sku(product, "普通打手")

    async def buy(quantity: int):
        return await client.post(
            f"/products/{product['id']}/order",
            json={"checkout": _checkout(sku["price"], quantity), "sku_id": sku["id"], "quantity": quantity, "boss_contact": "wx_boss"},
            headers=auth_header(registered_user),
        )

    assert (await buy(2)).status_code == 201
    over = await buy(2)
    assert over.status_code == 400
    assert "还可购买 1 件" in over.json()["detail"]
    assert (await buy(1)).status_code == 201
    detail = (
        await client.get(f"/products/{product['id']}", headers=auth_header(registered_user))
    ).json()
    assert detail["today_ordered"] == 3


async def test_daily_limit_holds_under_concurrent_orders(
    client: AsyncClient, admin_user: dict, registered_user: dict
):
    import asyncio

    product = await _create_product(client, admin_user, daily_limit=1)
    await _fund(client, admin_user, registered_user["user"]["id"])
    sku = _sku(product, "普通打手")
    responses = await asyncio.gather(
        *(
            client.post(
                f"/products/{product['id']}/order",
                json={"checkout": _checkout(sku["price"]), "sku_id": sku["id"], "boss_contact": "wx_boss"},
                headers=auth_header(registered_user),
            )
            for _ in range(3)
        )
    )
    assert sorted(r.status_code for r in responses) == [201, 400, 400], [r.text for r in responses]


async def test_hourly_service_order_requires_min_one_hour(
    client: AsyncClient,
    db_session: AsyncSession,
    admin_user: dict,
    registered_user: dict,
    booster_user: dict,
):
    from app.models.booster_service import BoosterService
    from app.models.game import Game, GameCategory, GamePlatform

    game = Game(name="时长校验游戏", category=GameCategory.MOBA, platform=GamePlatform.PC, service_template={})
    db_session.add(game)
    await db_session.commit()
    service = BoosterService(
        booster_id=booster_user["user"]["id"],
        game_id=game.id,
        title="按小时陪玩",
        service_type="陪玩",
        price_per_hour=Decimal("40.00"),
        is_available=True,
        order_count=0,
    )
    db_session.add(service)
    await db_session.commit()
    await _fund(client, admin_user, registered_user["user"]["id"])

    for hours in ("0.01", "0.5", "1.2"):
        resp = await client.post(
            f"/services/{service.id}/order",
            json={"estimated_hours": hours, "checkout": _checkout(40)},
            headers=auth_header(registered_user),
        )
        assert resp.status_code == 400, (hours, resp.text)
        assert "至少 1 小时" in resp.json()["detail"]

    ok = await client.post(
        f"/services/{service.id}/order",
        json={"estimated_hours": "1.5", "checkout": _checkout(40, "1.5")},
        headers=auth_header(registered_user),
    )
    assert ok.status_code == 201, ok.text
    assert Decimal(ok.json()["price"]) == Decimal("60.00")


async def test_hall_digest_snapshot_matches_sql_path(
    client: AsyncClient,
    db_session: AsyncSession,
    admin_user: dict,
    registered_user: dict,
    booster_user: dict,
    monkeypatch,
):
    """大厅摘要共享快照实现与 SQL 实现逐项一致（商品资格 / ACE / 指定单）。"""
    from app.core import ttl_cache
    from app.core.config import settings
    from app.models.user import UserRole
    from app.services.order_service import get_order_service

    product = await _create_product(client, admin_user)
    other = await _create_product(client, admin_user, title="另一个商品")
    await _fund(client, admin_user, registered_user["user"]["id"], "1000.00")
    await client.put(
        "/boosters/me/products", json={"product_ids": [product["id"]]}, headers=auth_header(booster_user)
    )
    for prod, sku_name in ((product, "普通打手"), (product, "王牌打手"), (other, "普通打手")):
        resp = await client.post(
            f"/products/{prod['id']}/order",
            json={"checkout": _checkout(_sku(prod, sku_name)["price"]), "sku_id": _sku(prod, sku_name)["id"], "boss_contact": "wx"},
            headers=auth_header(registered_user),
        )
        assert resp.status_code == 201, resp.text
    extra = await client.post(
        f"/products/{other['id']}/order",
        json={"checkout": _checkout(_sku(other, "普通打手")["price"]), "sku_id": _sku(other, "普通打手")["id"], "boss_contact": "wx"},
        headers=auth_header(registered_user),
    )
    assert extra.status_code == 201

    async def both(user: User) -> tuple:
        service = get_order_service(db_session)
        monkeypatch.setattr(settings, "HALL_DIGEST_CACHE_SECONDS", 0)
        sql = await service.hall_digest(user)
        monkeypatch.setattr(settings, "HALL_DIGEST_CACHE_SECONDS", 60)
        ttl_cache.clear()
        snap = await service.hall_digest(user)
        return sql, snap

    booster = await db_session.get(User, booster_user["user"]["id"])
    admin = await db_session.get(User, admin_user["user"]["id"])
    sql, snap = await both(booster)
    assert sql == snap
    assert sql[0] == 1  # 只有已勾选商品的普通规格单
    booster.booster_level = "ACE"
    await db_session.commit()
    sql, snap = await both(booster)
    assert sql == snap and sql[0] == 2
    assert admin.role == UserRole.ADMIN
    sql, snap = await both(admin)
    assert sql == snap and sql[0] == 4
    ttl_cache.clear()


async def test_checkout_retries_match_price_and_charge_once(client, admin_user, registered_user):
    import asyncio

    product = await _create_product(client, admin_user)
    await _fund(client, admin_user, registered_user["user"]["id"])
    sku = _sku(product, "普通打手")
    path = f"/products/{product['id']}/order"
    auth = auth_header(registered_user)
    form = {"sku_id": sku["id"], "boss_contact": "test"}
    missing = await client.post(path, headers=auth, json=form)
    assert missing.status_code == 409 and missing.json()["detail"]["code"] == "checkout_upgrade_required"
    form["checkout"] = _checkout("20")
    changed = await client.post(path, headers=auth, json=form)
    assert changed.status_code == 409 and changed.json()["detail"]["code"] == "quote_changed"
    before = (await client.get("/wallet", headers=auth)).json()["available_balance"]
    form["checkout"].update(unit_price=sku["price"], payable=sku["price"])
    ordered = await asyncio.gather(*(client.post(path, headers=auth, json=form) for _ in range(2)))
    assert [resp.status_code for resp in ordered] == [201, 201], [r.text for r in ordered]
    assert ordered[0].json()["id"] == ordered[1].json()["id"]
    after = (await client.get("/wallet", headers=auth)).json()["available_balance"]
    assert Decimal(before) - Decimal(after) == Decimal(sku["price"])
    conflict = await client.post(path, headers=auth, json={**form, "boss_contact": "other"})
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["order_id"] == ordered[0].json()["id"]
