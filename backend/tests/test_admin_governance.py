"""Real transactions for independent reviews, private exports and support scope."""
import asyncio
import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.models.admin_governance import AdminExportJob, AdminGovernanceSetting
from app.models.chat import Conversation, ConversationParticipant, ConversationType, Message, MessageType
from app.models.notification import Notification
from app.models.order import ClaimLifecycleStatus, Order, OrderClaim, OrderStatus
from app.models.order_after_sale import AfterSaleStatus, OrderAfterSale
from app.models.user import User, UserRole
from app.models.wallet import Wallet, WalletTransaction, WalletTransactionType
from app.db import session as session_module
from app.models.withdrawal import WithdrawalChannel, WithdrawalRequest, WithdrawalStatus
from app.models.withdrawal_payout_batch import WithdrawalPayoutBatch, WithdrawalPayoutCategory
from app.services import admin_export_service, fund_approval_service, support_queue_service
from app.services.admin_security import authorize_admin_business, permitted
from app.services.wallet_service import WalletService
from app.services.withdrawal_payout_service import WithdrawalPayoutService
from tests.conftest import auth_header


async def actors(db, threshold="100"):
    users = [User(email=f"gov-{i}@example.com", username=f"Gov{i}", hashed_password="unused",
                  role=UserRole.ADMIN if i else UserRole.BOOSTER,
                  admin_role="FINANCE" if i else "OPERATOR") for i in range(3)]
    db.add_all(users)
    db.add(AdminGovernanceSetting(id=1, review_threshold=Decimal(threshold), export_threshold=100,
                                  reply_timeout_minutes=15))
    await db.commit()
    return users


def test_support_role_is_a_strict_allowlist():
    admin = SimpleNamespace(role=UserRole.ADMIN, admin_role="SUPPORT")
    for path in ("/admin/orders", "/admin/orders/3", "/admin/after-sales", "/admin/users/3",
                 "/admin/moderation/chat-risk/events", "/admin/support/queue"):
        assert permitted(admin, "/api/v1" + path, "GET")
    for path in ("/admin/payment", "/admin/storage", "/admin/site", "/admin/finance/summary",
                 "/admin/users/3/transactions", "/admin/governance/exports", "/admin/moderation/chat-risk/settings"):
        assert not permitted(admin, "/api/v1" + path, "GET")
    assert not permitted(admin, "/api/v1/admin/users/3", "PATCH")
    assert not permitted(admin, "/api/v1/admin/users/3/adjust-balance", "POST")
    assert permitted(admin, "/api/v1/admin/after-sales/3/review", "POST")
    assert not permitted(admin, "/api/v1/admin/after-sales", "POST")
    assert not permitted(admin, "/api/v1/admin/after-sales/3/review", "DELETE")
    assert not permitted(admin, "/api/v1/admin/after-sales/3/transfer", "POST")
    assert not permitted(admin, "/api/v1/admin/after-sales-payments", "GET")


@pytest.mark.parametrize("role", ["SUPPORT", "OPERATOR"])
@pytest.mark.parametrize("path", [
    "/api/v1/orders/+123/refund",
    "/api/v1/orders/1_23/cancel",
    "/api/v1/orders/%20123/refund",
    "/api/v1/orders/123%20/cancel",
])
async def test_authorize_admin_business_blocks_coerced_order_ids(role, path):
    admin = SimpleNamespace(id=1, role=UserRole.ADMIN, admin_role=role, token_version=1)
    with pytest.raises(HTTPException) as exc:
        await authorize_admin_business(admin, path, "PUT", "sid-test")
    assert exc.value.status_code == 403


async def test_support_http_can_query_basics_but_cannot_see_wallet(client, admin_user, db_session):
    admin = await db_session.get(User, admin_user["user"]["id"])
    admin.admin_role = "SUPPORT"
    db_session.add(Wallet(user_id=admin.id, available_balance=Decimal("999")))
    await db_session.commit()
    response = await client.get("/admin/users", headers=auth_header(admin_user))
    assert response.status_code == 200, response.text
    assert all(Decimal(row["wallet"]["available"]) == 0 for row in response.json()["items"])
    assert (await client.get(f"/admin/users/{admin.id}/transactions", headers=auth_header(admin_user))).status_code == 403
    assert (await client.get("/admin/governance/settings", headers=auth_header(admin_user))).status_code == 403


async def after_sale_review_fixture(db, boss, booster):
    order = Order(user_id=boss["user"]["id"], booster_id=booster["user"]["id"], title="退款权限边界",
                  game_name="权限测试游戏", current_rank="钻石", target_rank="王者", price=Decimal("100"),
                  status=OrderStatus.COMPLETED, service_fee_rate=Decimal("0"))
    db.add(order)
    await db.flush()
    db.add(OrderClaim(order_id=order.id, booster_id=booster["user"]["id"],
                      status=ClaimLifecycleStatus.SETTLED, settled_at=datetime.now(UTC).replace(tzinfo=None)))
    db.add_all([Wallet(user_id=boss["user"]["id"], available_balance=Decimal("40")),
                Wallet(user_id=booster["user"]["id"], available_balance=Decimal("10"), deposit_balance=Decimal("50"))])
    item = OrderAfterSale(order_id=order.id, requester_id=boss["user"]["id"], booster_id=booster["user"]["id"],
                          reason="未按约定完成服务", amount=Decimal("30"), images=[], status=AfterSaleStatus.PENDING)
    db.add(item)
    await db.commit()
    return item


async def after_sale_wallet_snapshot(db):
    return list((await db.execute(select(Wallet.user_id, Wallet.available_balance, Wallet.frozen_balance,
                                        Wallet.deposit_balance).order_by(Wallet.user_id))).all())


async def test_support_cannot_approve_after_sale_refund_or_change_any_funds(
    client, admin_user, registered_user, booster_user, db_session,
):
    admin = await db_session.get(User, admin_user["user"]["id"])
    admin.admin_role = "SUPPORT"
    item = await after_sale_review_fixture(db_session, registered_user, booster_user)
    item_id = item.id
    before = await after_sale_wallet_snapshot(db_session)
    before_transactions = await db_session.scalar(select(func.count(WalletTransaction.id)))
    listed = await client.get("/admin/after-sales", headers=auth_header(admin_user))
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 1
    response = await client.post(f"/admin/after-sales/{item_id}/review", json={"action": "approve"},
                                 headers=auth_header(admin_user))
    assert response.status_code == 403, response.text
    assert response.json()["detail"] == "售后退款划账仅限财务或超级管理员处理"
    assert await after_sale_wallet_snapshot(db_session) == before
    assert await db_session.scalar(select(func.count(WalletTransaction.id))) == before_transactions
    await db_session.refresh(item)
    assert item.status == AfterSaleStatus.PENDING
    assert item.reviewed_by is None and item.resolved_at is None


@pytest.mark.parametrize("action,status", [("reject", AfterSaleStatus.REJECTED), ("close", AfterSaleStatus.CLOSED)])
async def test_support_can_review_after_sale_without_moving_funds(
    client, admin_user, registered_user, booster_user, db_session, action, status,
):
    admin = await db_session.get(User, admin_user["user"]["id"])
    admin.admin_role = "SUPPORT"
    item = await after_sale_review_fixture(db_session, registered_user, booster_user)
    before = await after_sale_wallet_snapshot(db_session)
    response = await client.post(f"/admin/after-sales/{item.id}/review",
                                 json={"action": action, "reason": "凭证不足，双方继续协商"},
                                 headers=auth_header(admin_user))
    assert response.status_code == 200, response.text
    assert response.json()["status"] == status.value
    assert await after_sale_wallet_snapshot(db_session) == before
    assert await db_session.scalar(select(func.count(WalletTransaction.id))) == 0


@pytest.mark.parametrize("role", ["FINANCE", "SUPER_ADMIN"])
async def test_finance_and_super_admin_keep_after_sale_refund_behavior(
    client, admin_user, registered_user, booster_user, db_session, role,
):
    admin = await db_session.get(User, admin_user["user"]["id"])
    admin.admin_role = role
    item = await after_sale_review_fixture(db_session, registered_user, booster_user)
    response = await client.post(f"/admin/after-sales/{item.id}/review", json={"action": "approve"},
                                 headers=auth_header(admin_user))
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "APPROVED"
    wallet = await db_session.scalar(select(Wallet).where(Wallet.user_id == registered_user["user"]["id"]))
    await db_session.refresh(wallet)
    assert wallet.available_balance == Decimal("70")
    booster_wallet = await db_session.scalar(select(Wallet).where(Wallet.user_id == booster_user["user"]["id"]))
    await db_session.refresh(booster_wallet)
    assert booster_wallet.available_balance == Decimal("0")
    assert booster_wallet.deposit_balance == Decimal("30")
    assert await db_session.scalar(select(func.count(WalletTransaction.id))) == 3


async def test_direct_service_rejects_support_refund_before_mutating_the_record(
    db_session, admin_user, registered_user, booster_user,
):
    from app.services.after_sale_service import review_after_sale

    admin = await db_session.get(User, admin_user["user"]["id"])
    admin.admin_role = "SUPPORT"
    item = await after_sale_review_fixture(db_session, registered_user, booster_user)
    before = await after_sale_wallet_snapshot(db_session)
    with pytest.raises(HTTPException) as exc:
        await review_after_sale(db_session, after_sale=item, admin=admin, action="approve", reason="越权退款")
    assert exc.value.status_code == 403
    assert exc.value.detail == "售后退款划账仅限财务或超级管理员处理"
    assert item.reviewed_by is None and item.decision_reason is None and item.status == AfterSaleStatus.PENDING
    assert await after_sale_wallet_snapshot(db_session) == before
    assert await db_session.scalar(select(func.count(WalletTransaction.id))) == 0


async def test_self_review_blocked_second_reviewer_posts_once(db_session):
    target, submitter, reviewer = await actors(db_session)
    target_id, reviewer_id = target.id, reviewer.id
    row = await fund_approval_service.submit_fund_approval(db_session, submitter, "BALANCE", target.id,
                                                          Decimal("150"), {"reason": "补发奖金"}, "one")
    await db_session.commit()
    approval_id = row.id
    with pytest.raises(HTTPException, match="") as exc:
        await fund_approval_service.review_fund_approval(db_session, submitter, approval_id, True, "本人审核")
    assert exc.value.status_code == 403
    await db_session.rollback()
    reviewer = await db_session.get(User, reviewer_id)
    row = await fund_approval_service.review_fund_approval(db_session, reviewer, approval_id, True, "独立核对通过")
    await db_session.commit()
    assert row.status == "APPROVED" and row.submitted_by != row.reviewed_by
    await fund_approval_service.review_fund_approval(db_session, reviewer, approval_id, True, "重复审核")
    await db_session.commit()
    wallet = await db_session.scalar(select(Wallet).where(Wallet.user_id == target_id))
    assert wallet.available_balance == Decimal("150")
    assert await db_session.scalar(select(func.count(WalletTransaction.id)).where(
        WalletTransaction.type == WalletTransactionType.ADMIN_ADJUST)) == 1


async def test_concurrent_independent_reviewers_post_exactly_once(db_session):
    target, submitter, reviewer = await actors(db_session)
    second_reviewer = User(email="second-reviewer@example.com", username="SecondReviewer", hashed_password="unused",
                           role=UserRole.ADMIN, admin_role="FINANCE")
    db_session.add(second_reviewer)
    await db_session.commit()
    row = await fund_approval_service.submit_fund_approval(db_session, submitter, "BALANCE", target.id,
                                                          Decimal("150"), {"reason": "并发复核奖金"}, "race")
    await db_session.commit()
    approval_id = row.id
    async def review(reviewer_id):
        async with session_module.async_session_factory() as db:
            actor = await db.get(User, reviewer_id)
            result = await fund_approval_service.review_fund_approval(db, actor, approval_id, True, "独立核对通过")
            await db.commit()
            return result.status
    assert await asyncio.gather(review(reviewer.id), review(second_reviewer.id)) == ["APPROVED", "APPROVED"]
    assert await db_session.scalar(select(func.count(WalletTransaction.id)).where(
        WalletTransaction.type == WalletTransactionType.ADMIN_ADJUST)) == 1


async def test_concurrent_missing_key_submissions_share_one_pending_request(db_session):
    target, submitter, _ = await actors(db_session)
    target_id, submitter_id = target.id, submitter.id
    async def submit():
        async with session_module.async_session_factory() as db:
            actor = await db.get(User, submitter_id)
            row = await fund_approval_service.submit_fund_approval(db, actor, "BALANCE", target_id,
                                                                   Decimal("150"), {"reason": "并发请求奖金"})
            await db.commit()
            return row.id
    assert len(set(await asyncio.gather(*(submit() for _ in range(5))))) == 1


async def test_request_key_cannot_change_payload_and_deduplicates(db_session):
    target, submitter, _ = await actors(db_session)
    first = await fund_approval_service.submit_fund_approval(db_session, submitter, "BALANCE", target.id,
                                                            Decimal("150"), {"reason": "补发奖金"}, "one")
    again = await fund_approval_service.submit_fund_approval(db_session, submitter, "BALANCE", target.id,
                                                            Decimal("150"), {"reason": "补发奖金"}, "one")
    assert again.id == first.id
    with pytest.raises(HTTPException) as exc:
        await fund_approval_service.submit_fund_approval(db_session, submitter, "BALANCE", target.id,
                                                         Decimal("151"), {"reason": "补发奖金"}, "one")
    assert exc.value.status_code == 409


async def test_identical_adjustment_can_be_resubmitted_after_completion(db_session):
    target, submitter, reviewer = await actors(db_session)
    target_id = target.id
    first = await fund_approval_service.submit_fund_approval(db_session, submitter, "BALANCE", target_id,
                                                            Decimal("150"), {"reason": "月度奖金"}, "first-form")
    await db_session.commit()
    await fund_approval_service.review_fund_approval(db_session, reviewer, first.id, True, "奖金核对通过")
    await db_session.commit()
    retry = await fund_approval_service.submit_fund_approval(db_session, submitter, "BALANCE", target_id,
                                                            Decimal("150"), {"reason": "月度奖金"}, "first-form")
    assert retry.id == first.id and retry.status == "APPROVED"
    second = await fund_approval_service.submit_fund_approval(db_session, submitter, "BALANCE", target_id,
                                                             Decimal("150"), {"reason": "月度奖金"}, "second-form")
    assert second.id != first.id and second.status == "PENDING"
    await db_session.commit()
    await fund_approval_service.review_fund_approval(db_session, reviewer, second.id, True, "次月奖金核对")
    await db_session.commit()
    wallet = await db_session.scalar(select(Wallet).where(Wallet.user_id == target_id))
    assert wallet.available_balance == Decimal("300")


async def test_legacy_missing_key_reuses_pending_but_allows_rejection_retry(db_session):
    target, submitter, reviewer = await actors(db_session)
    payload = {"reason": "请求人工核对"}
    first = await fund_approval_service.submit_fund_approval(db_session, submitter, "BALANCE", target.id,
                                                            Decimal("150"), payload)
    again = await fund_approval_service.submit_fund_approval(db_session, submitter, "BALANCE", target.id,
                                                            Decimal("150"), payload)
    assert again.id == first.id
    await db_session.commit()
    await fund_approval_service.review_fund_approval(db_session, reviewer, first.id, False, "退回补充资料")
    await db_session.commit()
    second = await fund_approval_service.submit_fund_approval(db_session, submitter, "BALANCE", target.id,
                                                             Decimal("150"), payload)
    assert second.id != first.id and second.status == "PENDING"


async def test_threshold_change_does_not_turn_retry_into_direct_adjustment(db_session):
    target, submitter, _ = await actors(db_session)
    request = await fund_approval_service.queue_large_change(db_session, submitter, "BALANCE", target.id,
                                                             Decimal("150"), {"reason": "人工补发"}, "stable-form")
    await db_session.commit()
    config = await db_session.get(AdminGovernanceSetting, 1)
    config.review_threshold = Decimal("500")
    await db_session.commit()
    retry = await fund_approval_service.queue_large_change(db_session, submitter, "BALANCE", target.id,
                                                           Decimal("150"), {"reason": "人工补发"}, "stable-form")
    assert retry["approval_id"] == request["approval_id"] and retry["status"] == "PENDING"
    assert await db_session.scalar(select(func.count(WalletTransaction.id))) == 0


async def test_service_boundary_cannot_bypass_large_review(db_session):
    target, submitter, _ = await actors(db_session)
    wallet = await WalletService(db_session).get_or_create_wallet(target.id)
    with pytest.raises(HTTPException) as exc:
        await WalletService(db_session).admin_adjust(wallet, amount=Decimal("150"),
                                                     operator_id=submitter.id, reason="绕过复核")
    assert exc.value.status_code == 409
    assert await db_session.scalar(select(func.count(WalletTransaction.id))) == 0


async def test_large_adjustment_http_returns_pending_without_fund_changes(client, admin_user, registered_user, db_session):
    db_session.add(AdminGovernanceSetting(id=1, review_threshold=100, export_threshold=100, reply_timeout_minutes=15))
    await db_session.commit()
    target_id = registered_user["user"]["id"]
    response = await client.post(f"/admin/users/{target_id}/adjust-balance", json={"amount": "150", "reason": "人工补发"},
                                  headers={**auth_header(admin_user), "Idempotency-Key": "http-one"})
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "PENDING"
    assert await db_session.scalar(select(func.count(WalletTransaction.id)).where(
        WalletTransaction.type == WalletTransactionType.ADMIN_ADJUST)) == 0


async def test_withdrawal_review_preserves_frozen_until_independent_approval(db_session):
    target, submitter, reviewer = await actors(db_session)
    db_session.add(Wallet(user_id=target.id, frozen_balance=Decimal("150")))
    withdrawal = WithdrawalRequest(user_id=target.id, amount=150, net_amount=150,
                                    channel=WithdrawalChannel.ALIPAY, account_name="测试", account_no="test-account",
                                    status=WithdrawalStatus.APPROVED)
    db_session.add(withdrawal)
    await db_session.commit()
    row = await fund_approval_service.submit_fund_approval(db_session, submitter, "WITHDRAWAL", withdrawal.id,
                                                          Decimal("150"), {"payment_reference": "PAY-1"}, "withdrawal-key")
    await db_session.commit()
    assert withdrawal.status == WithdrawalStatus.APPROVED
    await fund_approval_service.review_fund_approval(db_session, reviewer, row.id, True, "已核实打款凭证")
    await db_session.commit()
    await db_session.refresh(withdrawal)
    assert withdrawal.status == WithdrawalStatus.PAID
    wallet = await db_session.scalar(select(Wallet).where(Wallet.user_id == target.id))
    assert wallet.frozen_balance == 0 and wallet.total_withdrawn == Decimal("150")
    retry = await fund_approval_service.submit_fund_approval(db_session, submitter, "WITHDRAWAL", withdrawal.id,
                                                            Decimal("150"), {"payment_reference": "PAY-1"}, "withdrawal-key")
    assert retry.id == row.id and retry.status == "APPROVED"


async def test_batch_export_needs_review_before_in_transit(db_session):
    target, submitter, reviewer = await actors(db_session)
    batch = WithdrawalPayoutBatch(category=WithdrawalPayoutCategory.ALIPAY, remark="测试批次", created_by=submitter.id)
    db_session.add(batch)
    await db_session.flush()
    withdrawal = WithdrawalRequest(user_id=target.id, amount=150, net_amount=150,
                                    channel=WithdrawalChannel.ALIPAY, account_name="测试", account_no="test-account",
                                    status=WithdrawalStatus.APPROVED, payout_batch_id=batch.id)
    db_session.add(withdrawal)
    await db_session.commit()
    with pytest.raises(HTTPException) as exc:
        await WithdrawalPayoutService(db_session).export_batch_xls(batch.id, submitter.id)
    assert exc.value.status_code == 409 and withdrawal.in_transit_at is None
    row = await fund_approval_service.submit_fund_approval(db_session, submitter, "PAYOUT_BATCH", batch.id,
                                                          Decimal("0"), {"reason": "核对批次名单"})
    await db_session.commit()
    await fund_approval_service.review_fund_approval(db_session, reviewer, row.id, True, "独立核对名单")
    await db_session.commit()
    payload, _ = await WithdrawalPayoutService(db_session).export_batch_xls(batch.id, submitter.id)
    assert payload and withdrawal.in_transit_at is not None


async def test_small_csv_escapes_formulas_and_pending_export_is_bounded(db_session):
    _, submitter, _ = await actors(db_session)
    submitter.admin_role = "SUPER_ADMIN"
    submitter.username = "=danger"
    await db_session.commit()
    text = await admin_export_service.request_export(db_session, submitter, "USERS", {})
    assert "'=danger" in text
    job = await admin_export_service.request_export(db_session, submitter, "USERS", {}, always_async=True)
    max_id = job.max_id
    db_session.add(User(email="late@example.com", username="Later", hashed_password="unused"))
    await db_session.commit()
    output = io.StringIO()
    await admin_export_service.write_csv(db_session, "USERS", {}, max_id, output)
    assert "Later" not in output.getvalue()


@pytest.mark.parametrize("no_current_boosters", [False, True])
async def test_booster_income_export_keeps_former_highest_id_booster(db_session, no_current_boosters):
    target, submitter, _ = await actors(db_session)
    if no_current_boosters:
        target.role = UserRole.USER
    former = User(email="former-booster@example.com", username="FormerBooster", hashed_password="unused",
                  role=UserRole.USER)
    db_session.add(former)
    await db_session.flush()
    wallet = Wallet(user_id=former.id, available_balance=120)
    db_session.add(wallet)
    await db_session.flush()
    db_session.add(WalletTransaction(wallet_id=wallet.id, type=WalletTransactionType.ORDER_INCOME,
                                     amount=120, balance_before=0, balance_after=120, created_at=datetime(2026, 12, 10)))
    await db_session.commit()
    text = await admin_export_service.request_export(db_session, submitter, "BOOSTER_INCOME", {"month": "2026-12"})
    assert "FormerBooster" in text and "120.00" in text
    job = await admin_export_service.request_export(db_session, submitter, "BOOSTER_INCOME", {"month": "2026-12"},
                                                     always_async=True)
    assert job.max_id == former.id
    output = io.StringIO()
    assert await admin_export_service.write_csv(db_session, job.kind, job.filters, job.max_id, output) == 1
    assert "FormerBooster" in output.getvalue()


async def test_monthly_income_export_rejects_ignored_date_filters(db_session):
    _, submitter, _ = await actors(db_session)
    with pytest.raises(HTTPException) as exc:
        await admin_export_service.request_export(db_session, submitter, "BOOSTER_INCOME",
                                                   {"month": "2026-12", "start": "2026-12-10"})
    assert exc.value.status_code == 400


async def test_scheduler_private_export_and_owner_notification(db_session, monkeypatch):
    _, submitter, _ = await actors(db_session)
    submitter.admin_role = "SUPER_ADMIN"
    job = await admin_export_service.request_export(db_session, submitter, "USERS", {}, always_async=True)
    await db_session.commit()
    saved = []
    async def config(db):
        return SimpleNamespace(mode="COS", bucket="test")
    async def upload(path, key, cfg):
        saved.append((key, path.read_text(encoding="utf-8-sig")))
    monkeypatch.setattr("app.services.storage_service.get_cos_config", config)
    monkeypatch.setattr(admin_export_service, "private_upload", upload)
    await admin_export_service.process_export_jobs()
    await db_session.refresh(job)
    assert job.status == "SUCCESS" and job.row_count == 3
    assert saved[0][0].startswith(f"_private/admin-exports/{submitter.id}/")
    assert await db_session.scalar(select(func.count(Notification.id)).where(Notification.user_id == submitter.id)) == 1


async def test_export_download_denies_other_actor(client, admin_user, db_session):
    other = User(email="export-other@example.com", username="ExportOther", hashed_password="unused")
    db_session.add(other)
    await db_session.flush()
    job = AdminExportJob(requested_by=other.id, kind="USERS", filters={}, max_id=1, status="SUCCESS")
    db_session.add(job)
    await db_session.commit()
    response = await client.get(f"/admin/governance/exports/{job.id}/download", headers=auth_header(admin_user))
    assert response.status_code == 404


async def test_support_queue_excludes_private_chat_and_clears_after_reply(db_session):
    target, admin, _ = await actors(db_session)
    public = Conversation(type=ConversationType.PRIVATE)
    private = Conversation(type=ConversationType.PRIVATE)
    db_session.add_all([public, private])
    await db_session.flush()
    db_session.add(ConversationParticipant(conversation_id=public.id, user_id=admin.id, role_snapshot="ADMIN"))
    for conversation in (public, private):
        db_session.add(Message(conversation_id=conversation.id, sender_id=target.id, message_type=MessageType.TEXT,
                               content="需要客服帮助", created_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=20)))
    db_session.add(Message(conversation_id=public.id, sender_id=target.id, message_type=MessageType.TEXT,
                           content="补充说明", created_at=datetime.now(UTC).replace(tzinfo=None)))
    await db_session.commit()
    queue = await support_queue_service.support_queue(db_session)
    assert [row["id"] for row in queue["items"]] == [public.id]
    assert queue["items"][0]["overdue"]
    db_session.add(Message(conversation_id=public.id, sender_id=admin.id, message_type=MessageType.TEXT, content="正在处理"))
    await db_session.commit()
    assert not (await support_queue_service.support_queue(db_session))["items"]
