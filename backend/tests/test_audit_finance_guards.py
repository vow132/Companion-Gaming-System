"""Cash conservation, subsidy recovery, and designated service acceptance."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.models.booster_service import BoosterService
from app.models.game import Game, GameCategory, GamePlatform
from app.models.marketing import InviteReward, UserCoupon
from app.models.order import Order, OrderClaim
from app.models.platform_income import PlatformIncome
from app.services.payout_scheduler import close_expired_claim_intake
from tests.test_after_sale_service_fee import _register
from tests.conftest import auth_header
from tests.test_after_sale_service_fee import _set_global_fee
from tests.test_marketing import _claim, _fund, _publish, _settle_one, _template, _wallet


async def test_coupon_full_after_sale_unwinds_all_booster_income(client, admin_user, registered_user, booster_user, db_session):
    await _set_global_fee(client, admin_user, "10")
    await _fund(client, admin_user, registered_user, 100)
    coupon = await _claim(client, registered_user, (await _template(client, admin_user))["id"])
    order = (await _publish(client, registered_user, coupon_id=coupon["id"])).json()
    await _settle_one(client, registered_user, booster_user, order["id"])
    assert (await _wallet(db_session, booster_user))[0] == Decimal("90")
    created = await client.post(f"/orders/{order['id']}/after-sales", headers=auth_header(registered_user),
                                json={"reason": "服务未达要求申请全额退款", "amount": "80", "images": []})
    assert created.status_code == 201, created.text
    assert Decimal(created.json()["booster_payable_amount"]) == Decimal("90")
    approved = await client.post(f"/orders/{order['id']}/after-sales/{created.json()['id']}/accept", headers=auth_header(booster_user))
    assert approved.status_code == 200, approved.text
    assert (await _wallet(db_session, booster_user))[0] == Decimal("0")
    assert (await _wallet(db_session, registered_user)) == (Decimal("100"), Decimal("0"))
    rows = list((await db_session.scalars(select(PlatformIncome).where(PlatformIncome.order_id == order["id"]))).all())
    assert {r.source: r.amount for r in rows} == {
        "SERVICE_FEE": Decimal("10"), "AFTERSALE_FEE_REFUND": Decimal("-10"),
        "AFTERSALE_SUBSIDY_RECOVERY": Decimal("20"),
    }
    overview = await client.get("/admin/marketing/overview", headers=auth_header(admin_user))
    assert Decimal(overview.json()["subsidy_total"]) == Decimal("0")


async def test_partial_admin_award_returns_unawarded_principal(client, admin_user, registered_user, booster_user, db_session):
    await _set_global_fee(client, admin_user, "10")
    await _fund(client, admin_user, registered_user, 100)
    order = (await _publish(client, registered_user)).json()
    assert (await client.put(f"/orders/{order['id']}/accept", headers=auth_header(booster_user))).status_code == 200
    assert (await client.put(f"/orders/{order['id']}/deliver", headers=auth_header(booster_user))).status_code == 200
    confirmed = await client.put(f"/orders/{order['id']}/confirm", headers=auth_header(admin_user), json={"amount": "40"})
    assert confirmed.status_code == 200, confirmed.text
    assert (await _wallet(db_session, booster_user))[0] == Decimal("40")
    assert (await _wallet(db_session, registered_user)) == (Decimal("60"), Decimal("0"))
    assert list((await db_session.scalars(select(PlatformIncome).where(PlatformIncome.order_id == order["id"]))).all()) == []
    detail = await client.get(f"/orders/{order['id']}", headers=auth_header(registered_user))
    assert Decimal(detail.json()["after_sale_max_amount_by_booster"][str(booster_user["user"]["id"])]) == Decimal("40")


async def test_service_order_waits_for_acceptance_and_can_be_rejected(client, admin_user, registered_user, booster_user, db_session):
    await _fund(client, admin_user, registered_user, 100)
    game = Game(name="确认服务", category=GameCategory.MOBA, platform=GamePlatform.PC, service_template={})
    db_session.add(game)
    await db_session.flush()
    service = BoosterService(booster_id=booster_user["user"]["id"], game_id=game.id, title="确认服务卡",
                             service_type="陪玩", price_per_hour=Decimal("40"), price_unit="ORDER", is_available=True)
    db_session.add(service)
    await db_session.commit()
    response = await client.post(f"/services/{service.id}/order", headers=auth_header(registered_user),
                                 json={"checkout": {"intent_id": str(uuid4()), "unit_price": "40", "payable": "40"}})
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["status"] == "PENDING" and order["booster_id"] is None
    assert order["designated_booster_id"] == booster_user["user"]["id"]
    await db_session.rollback()
    assert not await db_session.scalar(select(OrderClaim.id).where(OrderClaim.order_id == order["id"]))
    rejected = await client.post(f"/orders/{order['id']}/reject-designation", headers=auth_header(booster_user),
                                 json={"reason": "当前无法承接", "block_publisher": True})
    assert rejected.status_code == 200, rejected.text
    assert (await _wallet(db_session, registered_user)) == (Decimal("100"), Decimal("0"))
    repeat = await client.post(f"/services/{service.id}/order", headers=auth_header(registered_user),
                               json={"checkout": {"intent_id": str(uuid4()), "unit_price": "40", "payable": "40"}})
    assert repeat.status_code == 403, repeat.text


async def test_pending_service_timeout_releases_cash(client, admin_user, registered_user, booster_user, db_session):
    await _fund(client, admin_user, registered_user, 100)
    response = await _publish(client, registered_user)
    order = await db_session.get(Order, response.json()["id"])
    order.designated_booster_id = booster_user["user"]["id"]
    order.deadline = datetime.now(timezone.utc) - timedelta(minutes=1)
    await db_session.commit()
    await close_expired_claim_intake(db_session, now=datetime.now(timezone.utc))
    await db_session.commit()
    assert (await _wallet(db_session, registered_user)) == (Decimal("100"), Decimal("0"))


async def test_invite_rebate_is_revoked_after_qualifying_order_refund(
    client, admin_user, registered_user, booster_user, db_session, make_captcha
):
    await _template(client, admin_user, name="邀请返利", discount_amount="10", min_order_amount="0",
                    claimable=False, auto_issue="INVITE_INVITER")
    publisher = await _register(client, make_captcha, "reward-invitee@example.com", "RewardInvitee")
    from app.models.user import User
    user = await db_session.get(User, publisher["user"]["id"])
    user.invited_by_id = registered_user["user"]["id"]
    await db_session.commit()
    await _fund(client, admin_user, publisher, 100)
    order = (await _publish(client, publisher)).json()
    await _settle_one(client, publisher, booster_user, order["id"])
    await db_session.rollback()
    reward = await db_session.scalar(select(InviteReward).where(InviteReward.order_id == order["id"]))
    assert reward and len(reward.coupon_ids) == 1
    reward_id = reward.id
    created = await client.post(f"/orders/{order['id']}/after-sales", headers=auth_header(publisher),
                                json={"reason": "服务未完成申请退款", "amount": "100", "images": []})
    assert created.status_code == 201, created.text
    accepted = await client.post(f"/orders/{order['id']}/after-sales/{created.json()['id']}/accept", headers=auth_header(booster_user))
    assert accepted.status_code == 200, accepted.text
    await db_session.rollback()
    reward = await db_session.get(InviteReward, reward_id, populate_existing=True)
    coupon = await db_session.get(UserCoupon, reward.coupon_ids[0], populate_existing=True)
    assert reward.revoked_at is not None and coupon.status == "REVOKED"
    response = await _publish(client, registered_user, coupon_id=coupon.id)
    assert response.status_code == 400


async def test_invite_reward_minimum_paid_and_shared_device_gate(
    client, admin_user, registered_user, booster_user, db_session, make_captcha
):
    from app.models.user import User
    from app.models.user_session import UserSession

    await _template(client, admin_user, name="邀请返利", discount_amount="10", min_order_amount="0",
                    claimable=False, auto_issue="INVITE_INVITER")
    publisher = await _register(client, make_captcha, "risk-invitee@example.com", "RiskInvitee")
    publisher_id = publisher["user"]["id"]
    user = await db_session.get(User, publisher_id)
    user.invited_by_id = registered_user["user"]["id"]
    await db_session.commit()
    await _fund(client, admin_user, publisher, 150)
    cheap = (await _publish(client, publisher, price="10")).json()
    await _settle_one(client, publisher, booster_user, cheap["id"])
    await db_session.rollback()
    assert not await db_session.scalar(select(InviteReward.id).where(InviteReward.invitee_id == publisher_id))
    sessions = list((await db_session.scalars(select(UserSession).where(
        UserSession.user_id.in_((publisher_id, registered_user["user"]["id"])),
    ))).all())
    for session in sessions:
        session.device_id = "same-observed-device"
    await db_session.commit()
    costly = (await _publish(client, publisher)).json()
    await _settle_one(client, publisher, booster_user, costly["id"])
    await db_session.rollback()
    reward = await db_session.scalar(select(InviteReward).where(InviteReward.order_id == costly["id"]))
    assert reward and reward.revoked_at is not None and "相同设备" in reward.risk_reason
    assert reward.coupons_issued == 0


async def test_used_invite_rebate_reserves_debt_and_escrow_return_prevents_double_recovery(
    client, admin_user, registered_user, booster_user, db_session, make_captcha
):
    from app.models.user import User
    await _template(client, admin_user, name="邀请返利", discount_amount="10", min_order_amount="0",
                    claimable=False, auto_issue="INVITE_INVITER")
    publisher = await _register(client, make_captcha, "spent-invitee@example.com", "SpentInvitee")
    user = await db_session.get(User, publisher["user"]["id"])
    user.invited_by_id = registered_user["user"]["id"]
    await db_session.commit()
    await _fund(client, admin_user, publisher, 100)
    original = (await _publish(client, publisher)).json()
    await _settle_one(client, publisher, booster_user, original["id"])
    await db_session.rollback()
    reward = await db_session.scalar(select(InviteReward).where(InviteReward.order_id == original["id"]))
    await _fund(client, admin_user, registered_user, 10)
    spent = await _publish(client, registered_user, price="20", coupon_id=reward.coupon_ids[0])
    assert spent.status_code == 201, spent.text
    created = await client.post(f"/orders/{original['id']}/after-sales", headers=auth_header(publisher),
                                json={"reason": "服务不符申请全额退款", "amount": "100", "images": []})
    accepted = await client.post(f"/orders/{original['id']}/after-sales/{created.json()['id']}/accept",
                                 headers=auth_header(booster_user))
    assert accepted.status_code == 200, accepted.text
    recovery = await client.get("/marketing/invite/recovery", headers=auth_header(registered_user))
    assert Decimal(recovery.json()["recovery_due"]) == Decimal("10")
    await _fund(client, admin_user, registered_user, 5)
    blocked = await _publish(client, registered_user, price="1")
    assert blocked.status_code == 400 and "需保留" in blocked.text
    await _fund(client, admin_user, registered_user, 5)
    repaid = await client.post("/marketing/invite/recovery", headers=auth_header(registered_user), json={"amount": "10"})
    assert repaid.status_code == 200, repaid.text
    cancelled = await client.put(f"/orders/{spent.json()['id']}/cancel", headers=auth_header(registered_user))
    assert cancelled.status_code == 200, cancelled.text
    assert (await _wallet(db_session, registered_user)) == (Decimal("20"), Decimal("0"))
    reward = await db_session.get(InviteReward, reward.id, populate_existing=True)
    assert reward.recovery_due == reward.recovery_collected == Decimal("0")
    coupon = await db_session.get(UserCoupon, reward.coupon_ids[0], populate_existing=True)
    assert coupon.status == "REVOKED"


async def test_service_acceptance_enforces_tier_wait_and_compensation_hold(
    client, admin_user, registered_user, booster_user, db_session
):
    from tests.test_deposit_gate import _enable_deposit
    await _enable_deposit(client, admin_user, default_compensation="20", tiers=[{
        "threshold": 0, "wait_seconds": 60, "exempt_compensation": False,
        "settle_hours": 0, "enabled": True,
    }])
    await _fund(client, admin_user, registered_user, 100)
    game = Game(name="保证金服务", category=GameCategory.MOBA, platform=GamePlatform.PC, service_template={})
    db_session.add(game)
    await db_session.flush()
    service = BoosterService(booster_id=booster_user["user"]["id"], game_id=game.id, title="保证金服务卡",
                             service_type="陪玩", price_per_hour=Decimal("40"), price_unit="ORDER", is_available=True)
    db_session.add(service)
    await db_session.commit()
    response = await client.post(f"/services/{service.id}/order", headers=auth_header(registered_user),
                                 json={"checkout": {"intent_id": str(uuid4()), "unit_price": "40", "payable": "40"}})
    assert response.status_code == 201, response.text
    oid = response.json()["id"]
    early = await client.put(f"/orders/{oid}/accept", headers=auth_header(booster_user))
    assert early.status_code == 400 and "等待" in early.text
    await db_session.rollback()
    order = await db_session.get(Order, oid)
    order.created_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    await db_session.commit()
    unfunded = await client.put(f"/orders/{oid}/accept", headers=auth_header(booster_user))
    assert unfunded.status_code == 400, unfunded.text
    await _fund(client, admin_user, booster_user, 20)
    accepted = await client.put(f"/orders/{oid}/accept", headers=auth_header(booster_user))
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "LOCKED" and accepted.json()["claimed_count"] == 1
    assert (await _wallet(db_session, booster_user)) == (Decimal("0"), Decimal("20"))


async def test_invite_recovery_does_not_charge_subsidy_already_returned_by_after_sale(
    client, admin_user, registered_user, booster_user, db_session, make_captcha
):
    from app.models.user import User
    await _template(client, admin_user, name="邀请返利", discount_amount="10", min_order_amount="0",
                    claimable=False, auto_issue="INVITE_INVITER")
    publisher = await _register(client, make_captcha, "returned-invitee@example.com", "ReturnedInvitee")
    user = await db_session.get(User, publisher["user"]["id"])
    user.invited_by_id = registered_user["user"]["id"]
    await db_session.commit()
    await _fund(client, admin_user, publisher, 100)
    original = (await _publish(client, publisher)).json()
    await _settle_one(client, publisher, booster_user, original["id"])
    reward = await db_session.scalar(select(InviteReward).where(InviteReward.order_id == original["id"]))
    reward_id = reward.id
    await _fund(client, admin_user, registered_user, 10)
    spent = (await _publish(client, registered_user, price="20", coupon_id=reward.coupon_ids[0])).json()
    await _settle_one(client, registered_user, booster_user, spent["id"])
    for buyer, order, amount in ((registered_user, spent, "10"), (publisher, original, "100")):
        case = await client.post(f"/orders/{order['id']}/after-sales", headers=auth_header(buyer),
                                 json={"reason": "服务不符申请全額退款", "amount": amount, "images": []})
        assert case.status_code == 201, case.text
        accepted = await client.post(f"/orders/{order['id']}/after-sales/{case.json()['id']}/accept", headers=auth_header(booster_user))
        assert accepted.status_code == 200, accepted.text
    assert (await _wallet(db_session, registered_user))[0] == Decimal("10")
    reward = await db_session.get(InviteReward, reward_id, populate_existing=True)
    assert reward.recovery_due == reward.recovery_collected == Decimal("0")


async def test_marketing_threshold_changes_do_not_rewrite_existing_reward_terms(
    client, admin_user, registered_user, booster_user, db_session, make_captcha
):
    from app.models.user import User
    await _template(client, admin_user, name="邀请返利", discount_amount="10", min_order_amount="0",
                    claimable=False, auto_issue="INVITE_INVITER")
    publisher = await _register(client, make_captcha, "terms-invitee@example.com", "TermsInvitee")
    user = await db_session.get(User, publisher["user"]["id"])
    user.invited_by_id = registered_user["user"]["id"]
    await db_session.commit()
    await _fund(client, admin_user, publisher, 100)
    original = (await _publish(client, publisher)).json()
    await _settle_one(client, publisher, booster_user, original["id"])
    policy = await client.put("/admin/marketing/settings", headers=auth_header(admin_user),
                              json={"invite_min_paid": "200", "block_shared_device": True, "block_shared_ip": False})
    assert policy.status_code == 200, policy.text
    case = await client.post(f"/orders/{original['id']}/after-sales", headers=auth_header(publisher),
                             json={"reason": "服务不足申请部分退款", "amount": "30", "images": []})
    accepted = await client.post(f"/orders/{original['id']}/after-sales/{case.json()['id']}/accept", headers=auth_header(booster_user))
    assert accepted.status_code == 200, accepted.text
    await db_session.rollback()
    reward = await db_session.scalar(select(InviteReward).where(InviteReward.order_id == original["id"]))
    assert reward.min_paid_snapshot == Decimal("20") and reward.revoked_at is None
