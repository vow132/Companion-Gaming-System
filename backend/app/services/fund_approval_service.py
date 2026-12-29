"""A second, independent administrator executes reviewed fund changes once."""
import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert

from app.models.admin_audit import AdminAuditLog
from app.models.admin_governance import AdminGovernanceSetting, FundApproval
from app.models.recharge import RechargeOrder, RechargeStatus
from app.models.user import User, UserRole
from app.models.wallet import WalletTransactionType
from app.models.withdrawal import WithdrawalRequest, WithdrawalStatus
from app.models.withdrawal_payout_batch import WithdrawalPayoutBatch
from app.services.admin_security import admin_role


def ensure_finance(admin) -> None:
    if admin.role != UserRole.ADMIN or admin_role(admin) not in ("SUPER_ADMIN", "FINANCE"):
        raise HTTPException(403, "资金复核仅限财务或超级管理员")


async def get_governance_settings(db) -> AdminGovernanceSetting:
    row = await db.get(AdminGovernanceSetting, 1)
    if row is None:
        await db.execute(insert(AdminGovernanceSetting).values(
            id=1, review_threshold=Decimal("5000"), export_threshold=5000, reply_timeout_minutes=15,
        ).on_duplicate_key_update(id=1))
        row = await db.get(AdminGovernanceSetting, 1)
    return row


async def enforce_fund_review(db, action: str, target_id: int, amount: Decimal) -> None:
    """Service-level guard also covers batch receipts and alternate API paths."""
    threshold = (await get_governance_settings(db)).review_threshold
    if abs(amount) <= threshold:
        return
    approved = db.info.get("fund_review_authorization")
    if approved == (action, target_id, amount):
        return
    if action == "WITHDRAWAL" and db.info.get("fund_review_batch_authorization", {}).get(target_id) == amount:
        return
    raise HTTPException(409, "大额资金操作需先提交双人复核，请到资金复核队列处理")


def approval_response(row) -> dict:
    return {"id": row.id, "approval_id": row.id, "action": row.action, "target_id": row.target_id,
            "amount": str(row.amount), "payload": row.payload, "submitted_by": row.submitted_by,
            "reviewed_by": row.reviewed_by, "status": row.status, "review_reason": row.review_reason,
            "transaction_id": row.transaction_id,
            "created_at": row.created_at.replace(tzinfo=UTC).isoformat() if row.created_at else None,
            "message": "已提交双人复核，资金尚未变动" if row.status == "PENDING" else "复核请求已处理"}


async def submit_fund_approval(db, admin, action: str, target_id: int, amount: Decimal,
                               payload: dict, request_key: str | None = None) -> FundApproval:
    ensure_finance(admin)
    amount = Decimal(amount).quantize(Decimal("0.01"))
    if not amount.is_finite() or (amount == 0 and action not in ("PAYOUT_BATCH", "RECHARGE")):
        raise HTTPException(400, "调整金额必须为有效非零数值")
    if action not in ("BALANCE", "DEPOSIT", "WITHDRAWAL", "PAYOUT_BATCH", "RECHARGE"):
        raise HTTPException(400, "不支持的复核操作")
    if request_key is not None:
        key = hashlib.sha256(f"{admin.id}:{request_key}".encode()).hexdigest()
        previous = await db.scalar(select(FundApproval).where(FundApproval.request_key == key))
        if previous is not None:
            if action == "RECHARGE":
                incoming_status = (payload.get("status") or "").strip().upper()
                incoming_reason = (payload.get("reason") or "").strip()
                prev_reason = str(previous.payload.get("reason") or "")
                reason_matches = incoming_reason == prev_reason or (
                    not incoming_reason and prev_reason.startswith("人工改判充值单 ")
                )
                if (
                    previous.action != "RECHARGE"
                    or previous.target_id != target_id
                    or previous.payload.get("status") != incoming_status
                    or not reason_matches
                ):
                    raise HTTPException(409, "同一请求编号不能用于不同的资金操作")
                return previous
            comparable = {"reason": previous.payload.get("reason")} if action == "PAYOUT_BATCH" else previous.payload
            if (previous.action, previous.target_id, comparable) != (action, target_id, payload) or (
                action in ("BALANCE", "DEPOSIT") and previous.amount != amount
            ):
                raise HTTPException(409, "同一请求编号不能用于不同的资金操作")
            return previous
    if action == "PAYOUT_BATCH":
        batch = await db.get(WithdrawalPayoutBatch, target_id)
        if batch is None:
            raise HTTPException(404, "打款批次不存在")
        items = (await db.scalars(select(WithdrawalRequest).where(WithdrawalRequest.payout_batch_id == target_id)
                                  .order_by(WithdrawalRequest.id))).all()
        if not items:
            raise HTTPException(400, "批次没有可复核的提现")
        amount = sum((item.amount for item in items), Decimal("0.00"))
        payload = {"reason": payload["reason"], "fingerprint": batch_fingerprint(batch, items)}
    elif action == "WITHDRAWAL":
        withdrawal = await db.get(WithdrawalRequest, target_id)
        if withdrawal is None:
            raise HTTPException(404, "提现记录不存在")
        if withdrawal.status != WithdrawalStatus.APPROVED or withdrawal.in_transit_at is not None:
            raise HTTPException(409, "仅未进入渠道代付的已审核提现可提交复核")
        amount = withdrawal.amount
    elif action == "RECHARGE":
        recharge = await db.get(RechargeOrder, target_id)
        if recharge is None:
            raise HTTPException(404, "支付记录不存在")
        target_status = (payload.get("status") or "").strip().upper()
        if target_status not in ("SUCCESS", "FAILED"):
            raise HTTPException(400, "只能改为成功或失败")
        valid_transition = (
            (target_status == "SUCCESS" and recharge.status in (RechargeStatus.PENDING, RechargeStatus.FAILED))
            or (target_status == "FAILED" and recharge.status == RechargeStatus.SUCCESS)
        )
        if not valid_transition:
            raise HTTPException(409, "该支付记录当前状态无需大额资金复核")
        amount = Decimal(str(recharge.amount)).quantize(Decimal("0.01"))
        payload = {
            "status": target_status,
            "reason": (payload.get("reason") or "").strip() or f"人工改判充值单 {recharge.trade_no} 为 {target_status}",
        }
    elif await db.get(User, target_id) is None:
        raise HTTPException(404, "用户不存在")
    canonical = json.dumps([action, target_id, str(amount), payload], sort_keys=True, ensure_ascii=False)
    token = request_key or uuid4().hex
    key = hashlib.sha256(f"{admin.id}:{token}".encode()).hexdigest()
    active_key = hashlib.sha256(f"{admin.id}:{canonical}".encode()).hexdigest()
    await db.execute(insert(FundApproval).values(
        request_key=key, active_key=active_key if request_key is None else None,
        action=action, target_id=target_id, amount=amount, payload=payload,
        submitted_by=admin.id, status="PENDING",
    ).on_duplicate_key_update(id=FundApproval.id))
    row = await db.scalar(select(FundApproval).where(FundApproval.request_key == key)
                          .execution_options(populate_existing=True))
    if row is None:
        row = await db.scalar(select(FundApproval).where(FundApproval.active_key == active_key)
                              .execution_options(populate_existing=True))
    if (row.action, row.target_id, row.amount, row.payload) != (action, target_id, amount, payload):
        raise HTTPException(409, "同一请求编号不能用于不同的资金操作")
    db.add(AdminAuditLog(actor_id=admin.id, method="POST", path="/admin/governance/approvals",
                         reason=f"提交资金复核 #{row.id}", target_ids={"approval_id": row.id},
                         changes=[{"action": action, "amount": str(amount), "target_id": target_id}]))
    return row


async def queue_large_change(db, admin, action: str, target_id: int, amount: Decimal,
                             payload: dict, request_key: str | None = None) -> dict | None:
    if request_key is not None:
        key = hashlib.sha256(f"{admin.id}:{request_key}".encode()).hexdigest()
        if await db.scalar(select(FundApproval.id).where(FundApproval.request_key == key)) is not None:
            # A configuration change cannot turn a retry into another posting.
            return approval_response(await submit_fund_approval(db, admin, action, target_id, amount, payload, request_key))
    if abs(amount) <= (await get_governance_settings(db)).review_threshold:
        return None
    return approval_response(await submit_fund_approval(db, admin, action, target_id, amount, payload, request_key))


async def review_fund_approval(db, admin, approval_id: int, approve: bool, reason: str) -> FundApproval:
    ensure_finance(admin)
    row = await db.get(FundApproval, approval_id)
    if row is None:
        raise HTTPException(404, "复核请求不存在")
    user_ids = {admin.id, row.submitted_by}
    if row.action in ("BALANCE", "DEPOSIT"):
        user_ids.add(row.target_id)
    elif row.action == "WITHDRAWAL":
        withdrawal = await db.get(WithdrawalRequest, row.target_id)
        if withdrawal is None:
            raise HTTPException(404, "提现记录不存在")
        user_ids.add(withdrawal.user_id)
    elif row.action == "RECHARGE":
        recharge = await db.get(RechargeOrder, row.target_id)
        if recharge is None:
            raise HTTPException(404, "支付记录不存在")
        user_ids.add(recharge.user_id)
    elif row.action == "PAYOUT_BATCH":
        user_ids.update((await db.scalars(select(WithdrawalRequest.user_id).where(
            WithdrawalRequest.payout_batch_id == row.target_id))).all())
    # Every participant is locked together in the same ID order as ledger code.
    users = (await db.scalars(select(User).where(User.id.in_(user_ids)).order_by(User.id)
                              .with_for_update().execution_options(populate_existing=True))).all()
    row = await db.scalar(select(FundApproval).where(FundApproval.id == approval_id)
                          .with_for_update().execution_options(populate_existing=True))
    if row.submitted_by == admin.id:
        raise HTTPException(403, "提交人不能复核自己的资金请求")
    if row.status != "PENDING":
        return row  # Repeat approvals cannot post another ledger entry.
    actors = [user for user in users if user.id in (admin.id, row.submitted_by)]
    for actor in actors:
        if not actor.is_active:
            raise HTTPException(403, "提交人或审核人账号已停用")
        ensure_finance(actor)
    if len(actors) != 2:
        raise HTTPException(403, "提交人或审核人账号不可用")
    if approve:
        from app.services.wallet_service import get_wallet_service
        wallet_service = get_wallet_service(db)
        db.info["fund_review_authorization"] = (row.action, row.target_id, row.amount)
        try:
            if row.action == "BALANCE":
                _, transaction = await wallet_service.adjust_user_balance(
                    row.target_id, amount=row.amount, operator_id=admin.id, reason=row.payload["reason"],
                )
                row.transaction_id = transaction.id
            elif row.action == "DEPOSIT":
                user = await db.get(User, row.target_id)
                if row.amount > 0 and user.role != UserRole.BOOSTER:
                    raise HTTPException(403, "仅打手账号可以存入保证金")
                wallet = await wallet_service.get_or_create_wallet(row.target_id)
                transaction = await wallet_service.adjust_deposit(
                    wallet, delta=row.amount, operator_id=admin.id, remark=row.payload["reason"],
                    tx_type=WalletTransactionType.ADMIN_DEPOSIT_IN if row.amount > 0 else WalletTransactionType.ADMIN_DEPOSIT_OUT,
                )
                row.transaction_id = transaction.id
            elif row.action == "WITHDRAWAL":
                withdrawal = await db.get(WithdrawalRequest, row.target_id)
                if withdrawal.amount != row.amount:
                    raise HTTPException(409, "提现金额已变化，请重新提交复核")
                await wallet_service.mark_withdrawal_paid(row.target_id, admin,
                                                         payment_reference=row.payload["payment_reference"])
            elif row.action == "RECHARGE":
                from app.services import recharge_service

                recharge = await db.get(RechargeOrder, row.target_id)
                if recharge is None:
                    raise HTTPException(404, "支付记录不存在")
                if Decimal(str(recharge.amount)).quantize(Decimal("0.01")) != row.amount:
                    raise HTTPException(409, "充值金额已变化，请重新提交复核")
                updated, delta = await recharge_service.admin_update_status(
                    db,
                    recharge_id=row.target_id,
                    target_status=row.payload["status"],
                    operator=admin,
                    reason=row.payload.get("reason"),
                )
                if delta != 0:
                    await recharge_service.notify_recharge_updated(
                        db, order=updated, delta=delta, reason=row.payload.get("reason")
                    )
            else:
                batch = await db.get(WithdrawalPayoutBatch, row.target_id)
                items = (await db.scalars(select(WithdrawalRequest).where(
                    WithdrawalRequest.payout_batch_id == row.target_id).order_by(WithdrawalRequest.id))).all()
                if batch is None or batch_fingerprint(batch, items) != row.payload["fingerprint"]:
                    raise HTTPException(409, "打款批次成员或金额已变化，请重新提交复核")
        finally:
            db.info.pop("fund_review_authorization", None)
    row.status = "APPROVED" if approve else "REJECTED"
    row.active_key = None
    row.reviewed_by = admin.id
    row.review_reason = reason
    row.reviewed_at = datetime.now(UTC).replace(tzinfo=None)
    db.add(AdminAuditLog(actor_id=admin.id, method="POST", path=f"/admin/governance/approvals/{row.id}/review",
                         reason=reason, target_ids={"approval_id": row.id},
                         changes=[{"submitted_by": row.submitted_by, "reviewed_by": admin.id,
                                   "status": row.status, "transaction_id": row.transaction_id}]))
    await db.flush()
    return row


def batch_fingerprint(batch, items) -> str:
    details = [getattr(batch.category, "value", batch.category),
               [[item.id, item.user_id, str(item.amount), str(item.net_amount), item.account_name, item.account_no]
                for item in sorted(items, key=lambda item: item.id)]]
    return hashlib.sha256(json.dumps(details, ensure_ascii=False).encode()).hexdigest()


async def authorize_batch_payment(db, batch, items, admin_id: int) -> None:
    total = sum((item.amount for item in items), Decimal("0.00"))
    if total <= (await get_governance_settings(db)).review_threshold:
        return
    fingerprint = batch_fingerprint(batch, items)
    rows = (await db.scalars(select(FundApproval).where(
        FundApproval.action == "PAYOUT_BATCH", FundApproval.target_id == batch.id,
        FundApproval.status == "APPROVED").order_by(FundApproval.id.desc()))).all()
    approved = next((row for row in rows if row.payload.get("fingerprint") == fingerprint
                     and admin_id in (row.submitted_by, row.reviewed_by)), None)
    if approved is None:
        raise HTTPException(409, "大额打款批次需先在资金双人复核中提交批次编号，另一位管理员通过后方可导出或核销")
    actors = (await db.scalars(select(User).where(User.id.in_([approved.submitted_by, approved.reviewed_by])))).all()
    if len(actors) != 2 or any(not actor.is_active for actor in actors):
        raise HTTPException(403, "批次复核人员账号不可用，请重新复核")
    for actor in actors:
        ensure_finance(actor)
    db.info["fund_review_batch_authorization"] = {item.id: item.amount for item in items}
