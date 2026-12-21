"""Publisher badges, service coupons and month-scoped personal statements."""

import csv
import io
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.models.booster_service import BoosterService
from app.models.game import Game, GameCategory, GamePlatform
from app.models.marketing import UserCoupon
from app.models.order import ClaimLifecycleStatus, Order, OrderClaim, OrderStatus
from app.models.order_after_sale import AfterSaleStatus, OrderAfterSale
from app.models.wallet import Wallet, WalletTransaction, WalletTransactionType
from tests.conftest import auth_header
from tests.test_marketing import _claim, _fund, _template, _wallet


async def test_badges_match_each_published_list_and_do_not_count_other_publishers(
    client, registered_user, booster_user, db_session,
):
    owner = registered_user["user"]["id"]
    booster = booster_user["user"]["id"]
    rows = [Order(user_id=owner, game_name="测试", current_rank="A", target_rank="B", price=10, status=status)
            for status in (OrderStatus.PENDING, OrderStatus.LOCKED, OrderStatus.LOCKED, OrderStatus.COMPLETED, OrderStatus.CANCELLED)]
    rows.append(Order(user_id=booster, game_name="他人", current_rank="A", target_rank="B", price=10))
    db_session.add_all(rows)
    await db_session.flush()
    db_session.add(OrderClaim(order_id=rows[2].id, booster_id=booster, status=ClaimLifecycleStatus.DELIVERED))
    for _ in range(2):
        db_session.add(OrderAfterSale(order_id=rows[3].id, requester_id=owner, booster_id=booster, reason="待处理",
                                     amount=1, status=AfterSaleStatus.PENDING))
    await db_session.commit()
    response = await client.get("/orders/my-counts", headers=auth_header(registered_user))
    assert response.status_code == 200, response.text
    assert response.json() == {"PENDING": 1, "LOCKED": 1, "DELIVERED": 1, "COMPLETED": 1, "AFTER_SALE": 1}
    for status, count in response.json().items():
        listed = await client.get("/orders/", params={"mine_published": True, "status": status, "page_size": 1},
                                  headers=auth_header(registered_user))
        assert listed.status_code == 200, listed.text
        assert listed.json()["total"] == count


async def test_empty_badges_are_zero_and_require_auth(client, registered_user):
    response = await client.get("/orders/my-counts", headers=auth_header(registered_user))
    assert response.status_code == 200
    assert response.json() == dict.fromkeys(("PENDING", "LOCKED", "DELIVERED", "COMPLETED", "AFTER_SALE"), 0)
    assert (await client.get("/orders/my-counts")).status_code == 401


@pytest.mark.parametrize("scope,discount,payable", [("SERVICE", "20", "20"), ("ALL", "40", "0")])
async def test_service_coupon_cash_conservation_cancel_and_idempotency(
    client, registered_user, booster_user, admin_user, db_session, scope, discount, payable,
):
    await _fund(client, admin_user, registered_user, 100)
    game = Game(name="优惠服务", category=GameCategory.MOBA, platform=GamePlatform.PC, service_template={})
    db_session.add(game)
    await db_session.flush()
    service = BoosterService(booster_id=booster_user["user"]["id"], game_id=game.id, title="优惠服务卡",
                             service_type="陪玩", price_per_hour=40, price_unit="ORDER", is_available=True)
    db_session.add(service)
    await db_session.commit()
    coupon = await _claim(client, registered_user, (await _template(client, admin_user, name="服务券", scope=scope,
                         discount_amount=discount, min_order_amount="0"))["id"])
    listing = await client.get("/marketing/checkout-coupons", params={"scope": "SERVICE", "total": 40},
                               headers=auth_header(registered_user))
    assert listing.status_code == 200, listing.text
    assert listing.json()[0]["usable"] is True
    body = {"coupon_id": coupon["id"], "checkout": {"intent_id": str(uuid4()), "unit_price": "40", "payable": payable}}
    response = await client.post(f"/services/{service.id}/order", json=body, headers=auth_header(registered_user))
    assert response.status_code == 201, response.text
    order = response.json()
    assert Decimal(order["coupon_discount"]) == Decimal(discount)
    assert (await _wallet(db_session, registered_user)) == (100 - Decimal(payable), Decimal("40"))
    replay = await client.post(f"/services/{service.id}/order", json=body, headers=auth_header(registered_user))
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == order["id"]
    assert (await _wallet(db_session, registered_user)) == (100 - Decimal(payable), Decimal("40"))
    cancelled = await client.put(f"/orders/{order['id']}/cancel", headers=auth_header(registered_user))
    assert cancelled.status_code == 200, cancelled.text
    assert (await _wallet(db_session, registered_user)) == (Decimal("100"), Decimal("0"))
    used = await db_session.get(UserCoupon, coupon["id"])
    await db_session.refresh(used)
    assert used.status == "UNUSED"


async def test_statement_is_cash_only_and_uses_shanghai_month_and_user_scope(
    client, registered_user, booster_user, db_session,
):
    mine = Wallet(user_id=registered_user["user"]["id"])
    other = Wallet(user_id=booster_user["user"]["id"])
    db_session.add_all([mine, other])
    await db_session.flush()
    for wallet, date, kind, amount, note in (
        (mine, datetime(2026, 11, 30, 15, 59, 59), WalletTransactionType.ESCROW_HOLD, -9, "上月"),
        (mine, datetime(2026, 11, 30, 16), WalletTransactionType.ESCROW_HOLD, -10, '=HYPERLINK("bad")'),
        (mine, datetime(2026, 12, 31, 15, 59, 59), WalletTransactionType.AFTERSALE_REFUND, 2, "退款"),
        (mine, datetime(2026, 12, 31, 16), WalletTransactionType.ESCROW_HOLD, -99, "下月"),
        (mine, datetime(2026, 12, 10), WalletTransactionType.ORDER_PAYMENT, -10, "结算不重复记账"),
        (other, datetime(2026, 12, 10), WalletTransactionType.ESCROW_HOLD, -100, "他人"),
    ):
        db_session.add(WalletTransaction(wallet_id=wallet.id, created_at=date, type=kind, amount=amount,
                                         balance_before=100, balance_after=100, remark=note))
    await db_session.commit()
    response = await client.get("/wallet/spending-statement", params={"month": "2026-12"}, headers=auth_header(registered_user))
    assert response.status_code == 200, response.text
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert len(rows) == 3
    assert rows[1][0] == "2026-12-01 00:00:00"
    assert rows[1][3] == "10.00" and rows[1][4].startswith("'=")
    assert rows[2][3] == "-2.00"
    assert "no-store" in response.headers["cache-control"]
    assert (await client.get("/wallet/spending-statement", params={"month": "2026-13"}, headers=auth_header(registered_user))).status_code == 422
    assert (await client.get("/wallet/spending-statement", params={"month": "2026-12"})).status_code == 401


async def test_hall_filters_apply_before_pagination_and_count(client, registered_user, booster_user, db_session):
    game = Game(name="筛选游戏", category=GameCategory.MOBA, platform=GamePlatform.PC, service_template={})
    db_session.add(game)
    await db_session.flush()
    orders = [Order(user_id=registered_user["user"]["id"], game_id=game.id, game_name=game.name,
                    current_rank="A", target_rank="B", price=price, max_claims=slots)
              for price, slots in ((10, 1), (30, 3), (50, 2))]
    designated = Order(user_id=registered_user["user"]["id"], game_id=game.id, game_name=game.name,
                       current_rank="A", target_rank="B", price=20, designated_booster_id=booster_user["user"]["id"])
    db_session.add_all([*orders, designated])
    await db_session.commit()
    response = await client.get("/orders/", params={"price_min": 20, "price_max": 40, "category": "MOBA", "claim_mode": "multi", "page_size": 1},
                                headers=auth_header(booster_user))
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1 and response.json()["items"][0]["id"] == orders[1].id
    response = await client.get("/orders/", params={"designated_only": True}, headers=auth_header(booster_user))
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1 and response.json()["items"][0]["id"] == designated.id
    assert (await client.get("/orders/", params={"price_min": 40, "price_max": 10}, headers=auth_header(booster_user))).status_code == 422
