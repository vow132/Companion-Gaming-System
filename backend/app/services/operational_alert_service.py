"""Site-only alerts. A transaction lock serializes scanners across workers."""
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import ClaimLifecycleStatus, ClaimStatus, Order, OrderClaim, OrderStatus, PaymentStatus
from app.models.order_after_sale import OrderAfterSale
from app.models.risk_alert import OperationalSettings, RiskAlert, RiskAlertAction
from app.models.user import User
from app.models.wallet import WalletTransaction, WalletTransactionType


def utc_now(now=None):
    now = now or datetime.now(UTC)
    return now.astimezone(UTC).replace(tzinfo=None) if now.tzinfo else now


def date_text(value):
    return value.replace(tzinfo=UTC).isoformat() if value else None


async def get_settings(db, *, lock=False):
    # Upsert does not overwrite operator values and handles first-run races.
    if await db.get(OperationalSettings, 1) is None:
        stmt = insert(OperationalSettings).values(id=1)
        await db.execute(stmt.on_duplicate_key_update(id=stmt.inserted.id))
    query = select(OperationalSettings).where(OperationalSettings.id == 1).execution_options(populate_existing=True)
    return await db.scalar(query.with_for_update() if lock else query)


def settings_payload(row):
    return {name: getattr(row, name) for name in (
        "unclaimed_enabled", "unclaimed_minutes", "risk_enabled", "minimum_sample", "cancellation_rate", "refund_rate", "dispute_count")}


METRIC_SCOPE = {
    "window": "最近30天创建的订单，UTC时间[start,end)；发布人与承接人分别统计，订单去重",
    "sample": "发布人：期间创建订单数；承接人：这些订单中有名额记录或历史接单人关联的订单数",
    "cancellation": "分子：已取消订单（承接人另含其已取消名额）；分母：对应订单样本数；按当前结果统计",
    "refund": "分子：财务状态REFUNDED或有正金额AFTERSALE_REFUND实际售后入账的订单；分母：对应订单样本数",
    "dispute": "期间订单内，近30天创建的售后申请或当前DISPUTED订单/待处理名额争议的去重订单数；售后含待审、通过、驳回、关闭，不等于已确认投诉",
    "low_sample": "低于最小样本不触发取消率/退款率；争议数量按绝对数阈值判断，保留低样本提示",
}


async def collect_user_metrics(db, setting, *, now=None):
    end = utc_now(now)
    start = end - timedelta(days=30)
    orders = (await db.execute(select(Order.id, Order.user_id, Order.booster_id, Order.status, Order.payment_status)
                              .where(Order.created_at >= start, Order.created_at < end))).all()
    if not orders:
        return []
    order_ids = [row.id for row in orders]
    claims = (await db.execute(select(OrderClaim.order_id, OrderClaim.booster_id, OrderClaim.status, OrderClaim.dispute_pending)
                              .where(OrderClaim.order_id.in_(order_ids)))).all()
    refund_rows = (await db.execute(select(WalletTransaction.order_id, WalletTransaction.booster_id).where(
        WalletTransaction.order_id.in_(order_ids), WalletTransaction.type == WalletTransactionType.AFTERSALE_REFUND,
        WalletTransaction.amount > 0))).all()
    refunds = {row.order_id for row in refund_rows}
    booster_refunds = {(row.order_id, row.booster_id) for row in refund_rows}
    after_sales = (await db.execute(select(OrderAfterSale.order_id, OrderAfterSale.booster_id).where(
        OrderAfterSale.order_id.in_(order_ids), OrderAfterSale.created_at >= start, OrderAfterSale.created_at < end))).all()
    case_orders = {row.order_id for row in after_sales}
    booster_cases = {(row.order_id, row.booster_id) for row in after_sales}
    claim_map = {}
    for claim in claims:
        claim_map.setdefault(claim.order_id, []).append(claim)
    groups = {}
    for order in orders:
        associations = {("PUBLISHER", order.user_id): None}
        if order.booster_id:
            associations[("BOOSTER", order.booster_id)] = None
        for claim in claim_map.get(order.id, []):
            associations[("BOOSTER", claim.booster_id)] = claim
        for (role, uid), claim in associations.items():
            item = groups.setdefault((role, uid), {"subject_id": uid, "subject_role": role,
                "order_ids": [], "cancelled_order_ids": [], "refunded_order_ids": [], "dispute_order_ids": []})
            item["order_ids"].append(order.id)
            if order.status == OrderStatus.CANCELLED or (claim and claim.status == ClaimLifecycleStatus.CANCELLED):
                item["cancelled_order_ids"].append(order.id)
            refunded = order.id in refunds if role == "PUBLISHER" else (order.id, uid) in booster_refunds
            if order.payment_status == PaymentStatus.REFUNDED or refunded:
                item["refunded_order_ids"].append(order.id)
            case = order.id in case_orders if role == "PUBLISHER" else (order.id, uid) in booster_cases
            if case or order.status == OrderStatus.DISPUTED or (claim and claim.dispute_pending):
                item["dispute_order_ids"].append(order.id)
    users = {uid: name for uid, name in (await db.execute(select(User.id, User.username).where(
        User.id.in_({key[1] for key in groups})))).all()}
    for item in groups.values():
        count = len(item["order_ids"])
        item.update({"username": users.get(item["subject_id"], "已停用用户"), "sample_count": count,
                     "cancelled_count": len(item["cancelled_order_ids"]), "refunded_count": len(item["refunded_order_ids"]),
                     "dispute_count": len(item["dispute_order_ids"]), "low_sample": count < setting.minimum_sample,
                     "cancellation_rate": round(len(item["cancelled_order_ids"]) * 100 / count, 2),
                     "refund_rate": round(len(item["refunded_order_ids"]) * 100 / count, 2),
                     "window_start": date_text(start), "window_end": date_text(end)})
        reasons = []
        if not item["low_sample"]:
            # Compare unrounded counts: display rounding cannot trip a threshold.
            if item["cancelled_count"] * 100 >= setting.cancellation_rate * count:
                reasons.append("CANCELLATION_RATE")
            if item["refunded_count"] * 100 >= setting.refund_rate * count:
                reasons.append("REFUND_RATE")
        if item["dispute_count"] >= setting.dispute_count:
            reasons.append("DISPUTE_COUNT")
        item["reasons"] = reasons
    return sorted(groups.values(), key=lambda row: (not bool(row["reasons"]), -row["sample_count"], row["subject_id"]))


async def _record(db, alert, action, now, *, actor_id=None, note=None):
    db.add(RiskAlertAction(alert_id=alert.id, episode=alert.episode, action=action,
                           actor_id=actor_id, note=note, snapshot=alert.snapshot, created_at=now))


async def scan_operational_alerts(db: AsyncSession, *, now: datetime | None = None) -> dict:
    """Call inside the caller's transaction; commit before publishing any result.

    Locking the settings PK serializes every scanner, including first-run
    creation, and the unique dedup key is a second persistent invariant.
    """
    moment = utc_now(now)
    setting = await get_settings(db, lock=True)
    enabled_kinds = set()
    if setting.unclaimed_enabled:
        enabled_kinds.add("UNCLAIMED")
    if setting.risk_enabled:
        enabled_kinds.add("USER_RISK")
    desired = {}
    if setting.unclaimed_enabled:
        orders = (await db.scalars(select(Order).where(
            Order.status.in_([OrderStatus.PENDING, OrderStatus.LOCKED, OrderStatus.DELIVERED]),
            Order.claim_status == ClaimStatus.OPEN, Order.is_archived.is_(False), Order.claimed_count < Order.max_claims,
            Order.created_at <= moment - timedelta(minutes=setting.unclaimed_minutes),
            or_(Order.deadline.is_(None), Order.deadline > moment)))).unique().all()
        for order in orders:
            snapshot = {"order_id": order.id, "order_title": order.title or order.game_name,
                "claimed_count": order.claimed_count, "max_claims": order.max_claims,
                "remaining_slots": order.max_claims - order.claimed_count,
                "waiting_minutes": int((moment - order.created_at).total_seconds() // 60),
                "threshold_minutes": setting.unclaimed_minutes,
                "reason": "NO_CLAIMS" if order.claimed_count == 0 else "REMAINING_SLOTS"}
            desired[f"UNCLAIMED:{order.id}"] = {"kind": "UNCLAIMED", "subject_id": order.id, "subject_role": "ORDER",
                "order_id": order.id, "title": "超时无人接单" if not order.claimed_count else "多人单剩余名额超时", "snapshot": snapshot}
    metrics = await collect_user_metrics(db, setting, now=moment) if setting.risk_enabled else []
    for metric in metrics:
        if metric["reasons"]:
            desired[f"USER_RISK:{metric['subject_role']}:{metric['subject_id']}"] = {
                "kind": "USER_RISK", "subject_id": metric["subject_id"], "subject_role": metric["subject_role"],
                "order_id": None, "title": f"{metric['username']}近30天异常指标", "snapshot": metric}
    rows = (await db.scalars(select(RiskAlert).with_for_update().execution_options(populate_existing=True))).all()
    existing = {row.dedup_key: row for row in rows}
    result = {"created": 0, "reopened": 0, "recovered": 0, "active": len(desired), "checked_subjects": len(metrics)}
    for key, values in desired.items():
        row = existing.get(key)
        if row is None:
            row = RiskAlert(dedup_key=key, **values, status="OPEN", is_active=True, episode=1,
                            first_triggered_at=moment, last_triggered_at=moment)
            db.add(row)
            await db.flush()
            await _record(db, row, "TRIGGERED", moment)
            result["created"] += 1
        else:
            for name, value in values.items():
                setattr(row, name, value)
            row.last_triggered_at = moment
            if not row.is_active:
                row.is_active, row.status = True, "OPEN"
                row.episode += 1
                row.recovered_at = row.closed_at = row.closed_by = None
                await _record(db, row, "REOPENED", moment)
                result["reopened"] += 1
            # Manually closed alerts remain closed during this episode.
    for row in rows:
        # 暂停检测并不表示问题已恢复；保留当前轮次与人工处理记录。
        if row.kind in enabled_kinds and row.dedup_key not in desired and row.is_active:
            row.is_active, row.recovered_at = False, moment
            if row.status != "CLOSED":
                row.status = "RECOVERED"
            await _record(db, row, "RECOVERED", moment)
            result["recovered"] += 1
    await db.flush()
    return result


def alert_payload(row):
    return {"id": row.id, "kind": row.kind, "subject_id": row.subject_id, "subject_role": row.subject_role,
            "order_id": row.order_id, "title": row.title, "status": row.status, "is_active": row.is_active,
            "episode": row.episode, "snapshot": row.snapshot, "first_triggered_at": date_text(row.first_triggered_at),
            "last_triggered_at": date_text(row.last_triggered_at), "recovered_at": date_text(row.recovered_at),
            "closed_at": date_text(row.closed_at), "closed_by": row.closed_by}


async def handle_alert(db, alert_id, action, note, actor_id):
    row = await db.scalar(select(RiskAlert).where(RiskAlert.id == alert_id).with_for_update()
                          .execution_options(populate_existing=True))
    if row is None:
        raise HTTPException(404, "预警不存在")
    if row.status in ("CLOSED", "RECOVERED"):
        raise HTTPException(409, "预警已经关闭或恢复，请刷新后查看")
    now = utc_now()
    if action == "CLOSE":
        row.status, row.closed_by, row.closed_at = "CLOSED", actor_id, now
    else:
        row.status = "PROCESSING"
    await _record(db, row, action, now, actor_id=actor_id, note=note)
    await db.flush()
    return alert_payload(row)
