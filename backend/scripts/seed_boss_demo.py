"""
老板端演示数据（2026-11-29）：商品分类、平台商品与规格、演示打手、演示老板。

只用于本地开发 / 演示，可重复执行（按名称 / 邮箱幂等）。
在 backend 目录运行：  .venv/Scripts/python.exe -m scripts.seed_boss_demo

演示账号（密码都是 Demo@123456）：
- 老板：boss01@gameboost.com（余额 1000）
- 打手：ace01@gameboost.com（王牌）、pro01@gameboost.com（普通）、pro02@gameboost.com（普通，休息中）
"""

import asyncio
from decimal import Decimal

from sqlalchemy import select

import app.main  # noqa: F401  先加载应用，规避 services 包的循环导入
from app.core.security import hash_password
from app.db.session import async_session_factory
from app.models.booster_service import BoosterService
from app.models.game import Game
from app.models.product import BoosterProduct, Product, ProductCategory, ProductSku
from app.models.user import BoosterApplicationStatus, User, UserRole
from app.services.wallet_service import get_wallet_service

DEMO_PASSWORD = "Demo@123456"

CATEGORIES = ["PC大神", "手游大神", "PC娱乐", "手游娱乐", "电竞导师"]

# (分类, 标题, 副标题, 标签, 每日限购, 已售, 推荐, [(规格, 价格, 等级要求)], 详情)
PRODUCTS = [
    ("手游大神", "手游机密 30 保底 500W（体验单）", "默认双护，打手选图，机密航天任选其一",
     ["体验单", "新人特惠"], 3, 103, True,
     [("普通打手", "30", None), ("王牌打手", "45", "ACE")],
     "<p>只打机密，不卡保底。</p><p>30 保 500W，五套五弹起步，包所有钥匙卡。</p>"
     "<p>出非洲之心、海洋之泪免费给。</p>"),
    ("手游大神", "手游 炸撤离点单 88 保底 1000W", "撤离点单，保底 1000W 不出一直打",
     ["保底"], None, 56, True,
     [("普通打手", "88", None), ("王牌打手", "118", "ACE")],
     "<p>保底 1000W，不出一直打。</p><p>老板死亡即为炸单，需老板配合进图。</p>"),
    ("PC大神", "PC 绝密航天 单局 1000W", "PC 端绝密航天，单局保底",
     ["PC", "保底"], None, 186, True,
     [("普通打手", "398", None), ("王牌打手", "498", "ACE")],
     "<p>首单特惠，单局 1000W 不出一直打。</p>"),
    ("PC大神", "勇敢者行动 588 保 1200W", "暗星燃料单元 + 勇敢者之证",
     ["活动"], None, 45, False,
     [("王牌打手", "588", "ACE")],
     "<p>活动单，包暗星燃料单元与勇敢者之证。</p>"),
    ("电竞导师", "娱乐电竞导师 · 1 小时", "陪玩聊天不冷场，熟图教学",
     ["娱乐", "教学"], None, 652, True,
     [("男导师", "59", None), ("女导师", "59", None)],
     "<p>性格开朗，熟图大坝、巴克什、航天。按小时计费。</p>"),
    ("手游娱乐", "手游娱乐陪玩 · 3 局", "轻松上分，娱乐为主",
     ["娱乐"], None, 88, False,
     [("普通", "39", None)],
     "<p>三局娱乐陪玩，不保战绩。</p>"),
]

BOOSTERS = [
    # (邮箱, 昵称, 性别, 等级, 状态, 简介)
    ("ace01@gameboost.com", "DL王牌·淋雨", "MALE", "ACE", "AVAILABLE", "绝航一条龙，五年老打手，稳如老狗"),
    ("pro01@gameboost.com", "DL手游·晓天", "MALE", "NORMAL", "BUSY", "手游导师，熟图带飞"),
    ("pro02@gameboost.com", "DL导师·星星", "FEMALE", "NORMAL", "RESTING", "娱乐女陪，熟图大坝 AZ3，话多不冷场"),
]


async def _get_or_create_user(db, email, username, role) -> User:
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        user = User(
            email=email,
            username=username,
            hashed_password=hash_password(DEMO_PASSWORD),
            role=role,
            is_active=True,
            can_publish=True,
            can_accept=True,
        )
        db.add(user)
        await db.flush()
    return user


async def main() -> None:
    async with async_session_factory() as db:
        game = (
            await db.execute(select(Game).where(Game.name.like("%三角洲%")).limit(1))
        ).scalar_one_or_none()

        categories: dict[str, ProductCategory] = {}
        for index, name in enumerate(CATEGORIES):
            category = (
                await db.execute(select(ProductCategory).where(ProductCategory.name == name))
            ).scalar_one_or_none()
            if category is None:
                category = ProductCategory(name=name, sort_order=index, is_active=True)
                db.add(category)
                await db.flush()
            categories[name] = category

        products: list[Product] = []
        for order, (cat, title, subtitle, tags, limit, sold, featured, skus, detail) in enumerate(PRODUCTS):
            product = (
                await db.execute(select(Product).where(Product.title == title))
            ).unique().scalar_one_or_none()
            if product is None:
                product = Product(
                    category_id=categories[cat].id,
                    game_id=game.id if game else None,
                    title=title,
                    subtitle=subtitle,
                    cover_images=[],
                    detail=detail,
                    tags=tags,
                    sold_count=sold,
                    daily_limit=limit,
                    is_featured=featured,
                    is_active=True,
                    sort_order=order,
                    skus=[
                        ProductSku(name=n, price=Decimal(p), required_level=lvl, sort_order=i)
                        for i, (n, p, lvl) in enumerate(skus)
                    ],
                )
                db.add(product)
                await db.flush()
            products.append(product)

        for email, username, gender, level, work_status, bio in BOOSTERS:
            booster = await _get_or_create_user(db, email, username, UserRole.BOOSTER)
            booster.role = UserRole.BOOSTER
            booster.gender = gender
            booster.booster_level = level
            booster.work_status = work_status
            booster.bio = bio
            booster.booster_application_status = BoosterApplicationStatus.APPROVED
            selected = products if level == "ACE" else [
                p for p in products if any(s.required_level != "ACE" for s in p.skus)
            ]
            for product in selected:
                exists = (
                    await db.execute(
                        select(BoosterProduct.id).where(
                            BoosterProduct.booster_id == booster.id,
                            BoosterProduct.product_id == product.id,
                        )
                    )
                ).scalar_one_or_none()
                if exists is None:
                    db.add(BoosterProduct(booster_id=booster.id, product_id=product.id))
            if game is not None and level == "ACE":
                has_card = (
                    await db.execute(
                        select(BoosterService.id).where(BoosterService.booster_id == booster.id)
                    )
                ).first()
                if has_card is None:
                    db.add(
                        BoosterService(
                            booster_id=booster.id,
                            game_id=game.id,
                            title="淋雨 · 私人定制护航",
                            description="按你的需求定制路线，私聊沟通",
                            service_type=(game.service_template or {}).get("service_types", ["护航"])[0]
                            if isinstance(game.service_template, dict)
                            else "护航",
                            price_per_hour=Decimal("128"),
                            price_unit="ORDER",
                            tags=["定制"],
                            is_available=True,
                        )
                    )

        boss = await _get_or_create_user(db, "boss01@gameboost.com", "演示老板", UserRole.USER)
        wallet_service = get_wallet_service(db)
        wallet = await wallet_service.get_or_create_wallet(boss.id)
        if Decimal(wallet.available_balance) < Decimal("1000"):
            await wallet_service.admin_adjust(
                wallet,
                amount=Decimal("1000") - Decimal(wallet.available_balance),
                operator_id=boss.id,
                reason="演示数据初始余额",
            )

        await db.commit()
        print(f"OK: {len(categories)} 个分类、{len(products)} 个商品、{len(BOOSTERS)} 个打手、1 个老板")


if __name__ == "__main__":
    async def _run() -> None:
        from app.db.session import engine

        try:
            await main()
        finally:
            await engine.dispose()

    asyncio.run(_run())
