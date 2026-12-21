"""Bounded, idempotent archival copies with a transactional checksum manifest."""

import calendar
import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum
from uuid import uuid4

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.admin_audit import AdminAuditLog
from app.models.archive import ARCHIVES, ArchiveBatch
from app.models.chat import Conversation, ConversationParticipant, Message, MessageDeletion
from app.models.chat_risk import ChatRiskEvent
from app.models.order import ClaimLifecycleStatus, Order, OrderClaim, OrderStatus
from app.models.order_after_sale import AfterSaleStatus, OrderAfterSale
from app.models.order_cancel_request import OrderCancelRequest, OrderCancelRequestStatus
from app.models.wallet import WalletTransaction


def months_ago(now: datetime, count: int) -> datetime:
    months = now.year * 12 + now.month - 1 - count
    year, month = months // 12, months % 12 + 1
    return now.replace(year=year, month=month, day=min(now.day, calendar.monthrange(year, month)[1]))


def _json_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (Decimal, Enum)):
        return str(value.value if isinstance(value, Enum) else value)
    return value


def _digest(rows: list[dict]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _settled_orders(cutoff):
    return select(Order.id).where(
        Order.status == OrderStatus.COMPLETED, Order.completed_at < cutoff,
        ~exists(select(OrderClaim.id).where(OrderClaim.order_id == Order.id, or_(
            OrderClaim.status.not_in((ClaimLifecycleStatus.SETTLED, ClaimLifecycleStatus.CANCELLED)),
            and_(OrderClaim.status == ClaimLifecycleStatus.SETTLED, OrderClaim.settled_at.is_(None)),
            OrderClaim.dispute_pending.is_(True), OrderClaim.settlement_paused.is_(True),
        ))),
        ~exists(select(OrderAfterSale.id).where(OrderAfterSale.order_id == Order.id, OrderAfterSale.status == AfterSaleStatus.PENDING)),
        ~exists(select(OrderCancelRequest.id).where(OrderCancelRequest.order_id == Order.id, OrderCancelRequest.status == OrderCancelRequestStatus.PENDING)),
        ~exists(select(ChatRiskEvent.id).where(ChatRiskEvent.order_id == Order.id, ChatRiskEvent.status == "PENDING")),
    )


async def copy_history_batch(db: AsyncSession, source: str, *, now: datetime | None = None, batch_size: int = 500) -> int:
    if source not in ARCHIVES or not 1 <= batch_size <= 1000:
        raise ValueError("Unknown archive source or batch size")
    now = (now or datetime.now(UTC)).replace(tzinfo=None)
    cutoff = months_ago(now, 6 if source == "messages" else 12)
    models = {"messages": Message, "admin_audit_logs": AdminAuditLog, "orders": Order,
              "order_claims": OrderClaim, "wallet_transactions": WalletTransaction}
    table, archive = models[source].__table__, ARCHIVES[source]
    conditions = [~exists(select(archive.c.id).where(archive.c.id == table.c.id))]
    if source == "orders":
        conditions.append(table.c.id.in_(_settled_orders(cutoff)))
    elif source in ("order_claims", "wallet_transactions"):
        conditions.append(table.c.order_id.in_(_settled_orders(cutoff)))
    elif source == "messages":
        conditions.extend([
            table.c.created_at < cutoff,
            table.c.conversation_id.in_(select(Conversation.id).where(or_(
                Conversation.order_id.is_(None), Conversation.order_id.in_(_settled_orders(months_ago(now, 12))),
            ))),
            ~exists(select(ChatRiskEvent.id).where(ChatRiskEvent.conversation_id == table.c.conversation_id,
                                                 ChatRiskEvent.status.in_(("PENDING", "CONFIRMED")))),
        ])
    else:
        conditions.append(table.c.created_at < cutoff)
    rows = list((await db.execute(select(table).where(*conditions).order_by(table.c.id).limit(batch_size)
                                  .with_for_update(skip_locked=True))).mappings())
    if not rows:
        return 0
    payloads = [{key: _json_value(value) for key, value in row.items()} for row in rows]
    if source == "messages":
        ids = [row["id"] for row in payloads]
        conversations = {row["conversation_id"] for row in payloads}
        deletions = list((await db.execute(select(MessageDeletion.__table__).where(MessageDeletion.message_id.in_(ids)))).mappings())
        participants = list((await db.execute(select(ConversationParticipant.__table__).where(ConversationParticipant.conversation_id.in_(conversations)))).mappings())
        for payload in payloads:
            payload["__deletions"] = [{k: _json_value(v) for k, v in row.items()} for row in deletions if row["message_id"] == payload["id"]]
            payload["__participants"] = [{k: _json_value(v) for k, v in row.items()} for row in participants if row["conversation_id"] == payload["conversation_id"]]
    batch_id = uuid4().hex
    await db.execute(archive.insert(), [{"id": row["id"], "payload": row, "batch_id": batch_id, "archived_at": now} for row in payloads])
    copied = list((await db.execute(select(archive.c.payload).where(archive.c.batch_id == batch_id).order_by(archive.c.id))).scalars())
    digest = _digest(payloads)
    if len(copied) != len(payloads) or _digest(copied) != digest:
        raise ValueError("Archive checksum mismatch; transaction must roll back")
    total = sum((Decimal(str(row.get("amount") or "0")) for row in payloads), Decimal("0"))
    db.add(ArchiveBatch(batch_id=batch_id, source_table=source, cutoff=cutoff, first_id=payloads[0]["id"],
                        last_id=payloads[-1]["id"], row_count=len(payloads), sha256=digest,
                        amount_total=str(total), verified_at=now))
    await db.flush()
    return len(payloads)


async def archive_history_once() -> dict[str, int]:
    from app.db import session as session_module

    result = {}
    for source in ARCHIVES:
        async with session_module.async_session_factory() as db:
            async with db.begin():
                result[source] = await copy_history_batch(db, source)
    return result
