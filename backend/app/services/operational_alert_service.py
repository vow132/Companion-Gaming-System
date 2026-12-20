"""Site-only alerts with SQL metrics and short, targeted persistence locks."""
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import and_, case, func, literal, or_, select, union_all
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ttl_cache
from app.models.order import ClaimLifecycleStatus, ClaimStatus, Order, OrderClaim, OrderStatus, PaymentStatus
from app.models.order_after_sale import OrderAfterSale
from app.models.order_cancel_request import OrderCancelRequest, OrderCancelRequestStatus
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
    "cancellation": "发布人按已取消订单；承接人按本人已取消名额，整单取消时须有本人已通过的取消协商或裁决证据；分母为对应订单样本数",
    "refund": "发布人按财务状态REFUNDED或正金额AFTERSALE_REFUND；承接人仅按本人AFTERSALE_REFUND实际售后入账（历史单人单兼容财务状态）",
    "dispute": "发布人按整单争议或近30天售后；承接人按本人待处理名额争议或本人近30天售后；真正只有一个名额或无名额记录的历史单人单兼容整单争议；售后记录不等于已确认投诉",
    "low_sample": "低于最小样本不触发取消率/退款率；争议数量按绝对数阈值判断，保留低样本提示",
}


def _metric_members(start, end):
    """One row per subject/order; EXISTS prevents duplicate case/refund counts."""
    orders = select(Order.id, Order.user_id, Order.booster_id, Order.max_claims, Order.status, Order.payment_status).where(
        Order.created_at >= start, Order.created_at < end).cte("metric_orders")

    def refund(booster=None):
        query = select(WalletTransaction.id).where(
            WalletTransaction.order_id == orders.c.id,
            WalletTransaction.type == WalletTransactionType.AFTERSALE_REFUND, WalletTransaction.amount > 0)
        return query.where(WalletTransaction.booster_id == booster).exists() if booster is not None else query.exists()

    def dispute(booster=None):
        query = select(OrderAfterSale.id).where(OrderAfterSale.order_id == orders.c.id,
            OrderAfterSale.created_at >= start, OrderAfterSale.created_at < end)
        return query.where(OrderAfterSale.booster_id == booster).exists() if booster is not None else query.exists()

    def member(role, subject, cancelled, refunded, disputed):
        return select(literal(role).label("subject_role"), subject.label("subject_id"), orders.c.id.label("order_id"),
                      case((cancelled, 1), else_=0).label("cancelled"),
                      case((refunded, 1), else_=0).label("refunded"),
                      case((disputed, 1), else_=0).label("disputed"))

    publisher = member("PUBLISHER", orders.c.user_id, orders.c.status == OrderStatus.CANCELLED,
                       or_(orders.c.payment_status == PaymentStatus.REFUNDED, refund()),
                       or_(orders.c.status == OrderStatus.DISPUTED, dispute())).select_from(orders)
    approved_cancel = select(OrderCancelRequest.id).where(
        OrderCancelRequest.order_id == orders.c.id, OrderCancelRequest.claim_id == OrderClaim.id,
        OrderCancelRequest.status == OrderCancelRequestStatus.APPROVED).exists()
    # _cancel_order_locked terminates every unfinished slot. It does not prove
    # that each booster cancelled. _finish_cancelled_claim clears payout
    # approval fields and saves a cancellation note (also for admin decisions
    # without a proposal), unlike ordinary delivery approval.
    cancelled_claim = and_(OrderClaim.status == ClaimLifecycleStatus.CANCELLED, or_(
        orders.c.status != OrderStatus.CANCELLED, approved_cancel,
        and_(OrderClaim.approved_note.is_not(None), OrderClaim.approved_at.is_(None),
             OrderClaim.approved_payout_amount.is_(None))))
    other_claim = OrderClaim.__table__.alias("other_metric_claim")
    sole_claim_dispute = and_(orders.c.max_claims == 1, orders.c.status == OrderStatus.DISPUTED,
        ~select(other_claim.c.id).where(other_claim.c.order_id == orders.c.id,
                                       other_claim.c.id != OrderClaim.id).exists())
    claims = member("BOOSTER", OrderClaim.booster_id, cancelled_claim, refund(OrderClaim.booster_id),
                    or_(OrderClaim.dispute_pending.is_(True), dispute(OrderClaim.booster_id), sole_claim_dispute))
    claims = claims.select_from(orders.join(OrderClaim, OrderClaim.order_id == orders.c.id))
    # Pre-claim historical single-slot orders still have a sole responsible
    # booster. A multi-slot order's global outcome never identifies one.
    single = orders.c.max_claims == 1
    legacy = member("BOOSTER", orders.c.booster_id, literal(False),
                    or_(refund(orders.c.booster_id), and_(single, orders.c.payment_status == PaymentStatus.REFUNDED)),
                    or_(dispute(orders.c.booster_id), and_(single, orders.c.status == OrderStatus.DISPUTED)))
    legacy = legacy.select_from(orders).where(orders.c.booster_id.is_not(None), ~select(OrderClaim.id).where(
        OrderClaim.order_id == orders.c.id).exists())
    return union_all(publisher, claims, legacy).cte("metric_members")


async def collect_user_metrics(db, setting, *, now=None, include_details=True):
    end = utc_now(now)
    start = end - timedelta(days=30)
    members = _metric_members(start, end)
    aggregate = select(members.c.subject_role, members.c.subject_id, func.count().label("sample_count"),
                       func.sum(members.c.cancelled).label("cancelled_count"),
                       func.sum(members.c.refunded).label("refunded_count"),
                       func.sum(members.c.disputed).label("dispute_count")).group_by(
                           members.c.subject_role, members.c.subject_id).subquery("metric_totals")
    rows = (await db.execute(select(aggregate, User.username).outerjoin(User, User.id == aggregate.c.subject_id))).mappings()
    groups = {}
    for result in rows:
        item = dict(result)
        count = item["sample_count"]
        for field in ("cancelled_count", "refunded_count", "dispute_count"):
            item[field] = int(item[field])
        item.update({"username": item["username"] or "已停用用户", "low_sample": count < setting.minimum_sample,
                     "cancelled_order_ids": [], "refunded_order_ids": [], "dispute_order_ids": [],
                     "cancellation_rate": round(item["cancelled_count"] * 100 / count, 2),
                     "refund_rate": round(item["refunded_count"] * 100 / count, 2),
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
        groups[(item["subject_role"], item["subject_id"])] = item
    if include_details and groups:
        # Keep evidence only for anomalous orders, rather than materializing
        # the whole 30-day sample or constructing an unbounded order-ID IN.
        stream = await db.stream(select(members).where(or_(members.c.cancelled == 1, members.c.refunded == 1,
                                                          members.c.disputed == 1)).order_by(members.c.order_id))
        async for result in stream.mappings():
            item = groups.get((result["subject_role"], result["subject_id"]))
            if item is None:
                continue
            for flag, field in (("cancelled", "cancelled_order_ids"), ("refunded", "refunded_order_ids"),
                                ("disputed", "dispute_order_ids")):
                if result[flag]:
                    item[field].append(result["order_id"])
    return sorted(groups.values(), key=lambda row: (not bool(row["reasons"]), -row["sample_count"], row["subject_id"]))


async def cached_user_metrics(db, setting):
    # A threshold edit gets a new key immediately. Each worker serves the
    # configured aggregate TTL (30s by default); page changes reuse it.
    key = "operational-metrics:" + repr(settings_payload(setting))
    return await ttl_cache.get_or_compute(key, lambda: collect_user_metrics(db, setting, include_details=False))


async def _record(db, alert, action, now, *, actor_id=None, note=None):
    db.add(RiskAlertAction(alert_id=alert.id, episode=alert.episode, action=action,
                           actor_id=actor_id, note=note, snapshot=alert.snapshot, created_at=now))


async def scan_operational_alerts(
    db: AsyncSession, *, now: datetime | None = None,
    kinds: set[str] | None = None, metrics_db: AsyncSession | None = None,
) -> dict:
    """Call inside the caller's transaction; commit before publishing any result.

    Compute before locking. The settings PK serializes only reconciliation;
    active alerts and matching historical dedup keys are locked in batches.
    """
    requested_kinds = {"UNCLAIMED", "USER_RISK"} if kinds is None else kinds
    moment = utc_now(now)
    setting = await get_settings(db)
    original_settings = settings_payload(setting)
    enabled_kinds = set()
    if setting.unclaimed_enabled and "UNCLAIMED" in requested_kinds:
        enabled_kinds.add("UNCLAIMED")
    if setting.risk_enabled and "USER_RISK" in requested_kinds:
        enabled_kinds.add("USER_RISK")
    desired = {}
    if setting.unclaimed_enabled and "UNCLAIMED" in requested_kinds:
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
    metrics = (await collect_user_metrics(metrics_db if metrics_db is not None else db, setting, now=moment)
               if "USER_RISK" in enabled_kinds else [])
    for metric in metrics:
        if metric["reasons"]:
            desired[f"USER_RISK:{metric['subject_role']}:{metric['subject_id']}"] = {
                "kind": "USER_RISK", "subject_id": metric["subject_id"], "subject_role": metric["subject_role"],
                "order_id": None, "title": f"{metric['username']}近30天异常指标", "snapshot": metric}
    # Thresholds may have been edited while SQL aggregation ran. Do not
    # reconcile stale results; the next scheduler/manual scan uses the edit.
    setting = await get_settings(db, lock=True)
    if settings_payload(setting) != original_settings:
        return {"created": 0, "reopened": 0, "recovered": 0, "active": 0,
                "checked_subjects": len(metrics), "skipped": "SETTINGS_CHANGED"}
    rows = (await db.scalars(select(RiskAlert).where(RiskAlert.is_active.is_(True),
        RiskAlert.kind.in_(enabled_kinds)).order_by(RiskAlert.id).with_for_update()
        .execution_options(populate_existing=True))).all()
    existing = {row.dedup_key: row for row in rows}
    missing_keys = sorted(set(desired) - existing.keys())
    for offset in range(0, len(missing_keys), 500):
        matches = (await db.scalars(select(RiskAlert).where(RiskAlert.dedup_key.in_(missing_keys[offset:offset + 500]))
            .order_by(RiskAlert.id).with_for_update().execution_options(populate_existing=True))).all()
        existing.update({row.dedup_key: row for row in matches})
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
