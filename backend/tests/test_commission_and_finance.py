"""打手分成档位、收入月报、后台对账报表（2026-11-29）。"""

from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select, update

from app.models.platform_income import PlatformIncome
from app.models.user import User
from app.models.wallet import Wallet, WalletTransaction, WalletTransactionType
from tests.conftest import auth_header

TIERS = [
    {"name": "新手", "min_settled_orders": 0, "fee_rate": "10", "require_ace": False},
    {"name": "熟练", "min_settled_orders": 2, "fee_rate": "6", "require_ace": False},
    {"name": "王牌", "min_settled_orders": 0, "fee_rate": "4", "require_ace": True},
]


async def _fund(client, admin_user, user, amount=1000):
    resp = await client.post(
        f"/admin/wallets/{user['user']['id']}/adjust",
        json={"amount": amount, "reason": "test"},
        headers=auth_header(admin_user),
    )
    assert resp.status_code in (200, 201), resp.text


async def _fee_settings(client, admin_user, **payload):
    resp = await client.put("/admin/service-fee/settings", json=payload, headers=auth_header(admin_user))
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _order_and_settle(client, boss, booster, *, price="100.00", extra=None) -> int:
    body = {"game_name": "王者荣耀", "current_rank": "钻石", "target_rank": "王者", "price": price}
    body.update(extra or {})
    created = await client.post("/orders/create", json=body, headers=auth_header(boss))
    assert created.status_code == 201, created.text
    order_id = created.json()["id"]
    assert (await client.put(f"/orders/{order_id}/accept", headers=auth_header(booster))).status_code == 200
    assert (await client.put(f"/orders/{order_id}/deliver", headers=auth_header(booster))).status_code == 200
    claims = (await client.get(f"/orders/{order_id}/claims", headers=auth_header(boss))).json()["items"]
    reviewed = await client.put(
        f"/orders/{order_id}/claims/{claims[0]['id']}/review",
        json={"action": "approve"},
        headers=auth_header(boss),
    )
    assert reviewed.status_code == 200, reviewed.text
    return order_id


async def _income(db_session, order_id: int) -> Decimal:
    await db_session.commit()
    value = (
        await db_session.execute(
            select(WalletTransaction.amount).where(
                WalletTransaction.order_id == order_id,
                WalletTransaction.type == WalletTransactionType.ORDER_INCOME,
            )
        )
    ).scalar_one()
    return Decimal(str(value))


async def _platform_fee(db_session, order_id: int) -> Decimal:
    value = (
        await db_session.execute(select(PlatformIncome.amount).where(PlatformIncome.order_id == order_id))
    ).scalar_one_or_none()
    return Decimal(str(value or 0))


async def test_tiers_off_keeps_order_rate(client, admin_user, registered_user, booster_user, db_session):
    await _fee_settings(client, admin_user, service_fee_rate="10", tiers=TIERS, tiers_enabled=False)
    await _fund(client, admin_user, registered_user)
    order_id = await _order_and_settle(client, registered_user, booster_user)
    assert await _income(db_session, order_id) == Decimal("90.00")
    assert await _platform_fee(db_session, order_id) == Decimal("10.00")


async def test_booster_moves_up_a_tier(client, admin_user, registered_user, booster_user, db_session):
    settings = await _fee_settings(
        client, admin_user, service_fee_rate="10", tiers=TIERS, tiers_enabled=True, tier_window_days=30
    )
    assert settings["tiers_enabled"] is True and len(settings["tiers"]) == 3
    await _fund(client, admin_user, registered_user)

    status = (await client.get("/me/commission", headers=auth_header(booster_user))).json()
    assert status["current_name"] == "新手" and Decimal(status["current_rate"]) == Decimal("10")
    assert status["next_name"] == "熟练" and status["next_min_settled"] == 2

    first = await _order_and_settle(client, registered_user, booster_user)
    second = await _order_and_settle(client, registered_user, booster_user)
    assert await _income(db_session, first) == Decimal("90.00")
    assert await _income(db_session, second) == Decimal("90.00")

    # 已结算 2 单 → 熟练档 6%
    third = await _order_and_settle(client, registered_user, booster_user)
    assert await _income(db_session, third) == Decimal("94.00")
    assert await _platform_fee(db_session, third) == Decimal("6.00")
    rate = (
        await db_session.execute(select(PlatformIncome.service_fee_rate).where(PlatformIncome.order_id == third))
    ).scalar_one()
    assert Decimal(str(rate)) == Decimal("6.00")

    status = (await client.get("/me/commission", headers=auth_header(booster_user))).json()
    assert status["current_name"] == "熟练" and status["settled_count"] == 3

    # 发布人托管：三单共冻结 300，全部结转（打手净额 + 服务费），不残留冻结
    boss_wallet = (
        await db_session.execute(select(Wallet).where(Wallet.user_id == registered_user["user"]["id"]))
    ).scalar_one()
    await db_session.refresh(boss_wallet)
    assert Decimal(str(boss_wallet.frozen_balance)) == Decimal("0.00")


async def test_ace_tier_and_custom_rate_orders(client, admin_user, registered_user, booster_user, db_session):
    await _fee_settings(
        client, admin_user, service_fee_rate="10", tiers=TIERS, tiers_enabled=True,
        individual_service_fee_enabled=True,
    )
    await _fund(client, admin_user, registered_user)
    await db_session.execute(
        update(User).where(User.id == booster_user["user"]["id"]).values(booster_level="ACE")
    )
    await db_session.commit()

    global_order = await _order_and_settle(client, registered_user, booster_user)
    assert await _income(db_session, global_order) == Decimal("96.00")

    # 发布人逐单自定义 15%：不套档位
    custom = await _order_and_settle(
        client, registered_user, booster_user, extra={"service_fee_enabled": True, "service_fee_rate": "15"}
    )
    assert await _income(db_session, custom) == Decimal("85.00")
    detail = (await client.get(f"/orders/{custom}", headers=auth_header(booster_user))).json()
    assert detail["service_fee_source"] == "CUSTOM"


async def test_income_report_and_admin_finance(client, admin_user, registered_user, booster_user, db_session):
    await _fee_settings(client, admin_user, service_fee_rate="10", tiers_enabled=False)
    await _fund(client, admin_user, registered_user)
    await _order_and_settle(client, registered_user, booster_user)
    await _order_and_settle(client, registered_user, booster_user, price="50.00")

    report = (await client.get("/me/income-report?months=3", headers=auth_header(booster_user))).json()
    assert len(report["items"]) == 3
    this_month = report["items"][0]
    assert this_month["settled_orders"] == 2
    assert Decimal(this_month["income"]) == Decimal("135.00")
    assert Decimal(this_month["service_fee"]) == Decimal("15.00")
    assert Decimal(this_month["net"]) == Decimal("135.00")

    rows = (await client.get("/admin/finance/booster-income", headers=auth_header(admin_user))).json()["items"]
    me = next(row for row in rows if row["user_id"] == booster_user["user"]["id"])
    assert me["settled_orders"] == 2 and Decimal(me["income"]) == Decimal("135.00")
    # 老板不在打手报表里
    assert registered_user["user"]["id"] not in {row["user_id"] for row in rows}

    csv_resp = await client.get("/admin/finance/booster-income?format=csv", headers=auth_header(admin_user))
    assert csv_resp.status_code == 200
    assert csv_resp.headers["content-type"].startswith("text/csv")
    text = csv_resp.content.decode("utf-8")
    assert text.startswith("﻿打手ID,昵称")

    summary = (await client.get("/admin/finance/summary", headers=auth_header(admin_user))).json()
    totals = summary["totals"]
    assert Decimal(totals["escrow_hold"]) == Decimal("150.00")
    assert Decimal(totals["booster_income"]) == Decimal("135.00")
    assert Decimal(totals["service_fee"]) == Decimal("15.00")
    assert Decimal(totals["platform_income"]) == Decimal("15.00")
    assert Decimal(totals["adjust_in"]) == Decimal("1000.00")
    assert Decimal(summary["snapshot"]["frozen_total"]) == Decimal("0.00")

    monthly = await client.get(
        "/admin/finance/summary?granularity=month&format=csv", headers=auth_header(admin_user)
    )
    assert monthly.status_code == 200
    lines = monthly.content.decode("utf-8").strip().splitlines()
    assert lines[0].startswith("﻿期间,充值到账") and lines[-1].startswith("合计")


async def test_finance_endpoints_are_admin_only(client, registered_user):
    assert (await client.get("/admin/finance/summary", headers=auth_header(registered_user))).status_code == 403
    assert (await client.get("/admin/finance/booster-income", headers=auth_header(registered_user))).status_code == 403
    bad = await client.get("/admin/finance/summary?start=2026-13-01", headers=auth_header(registered_user))
    assert bad.status_code in (400, 403)
