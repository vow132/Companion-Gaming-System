"""Customer-service queue, without granting access to unrelated private chats."""
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import exists, func, select
from sqlalchemy.orm import aliased

from app.models.chat import Conversation, ConversationParticipant, Message, MessageType
from app.models.chat_risk import ChatRiskEvent
from app.models.order_after_sale import AfterSaleStatus, OrderAfterSale
from app.models.user import User, UserRole
from app.services.fund_approval_service import get_governance_settings


def service_scope(conversation_id):
    participant = aliased(ConversationParticipant)
    admin = aliased(User)
    return exists(select(participant.id).join(admin, admin.id == participant.user_id).where(
        participant.conversation_id == conversation_id, admin.role == UserRole.ADMIN, admin.is_active.is_(True),
    ))


async def support_queue(db, limit: int = 50) -> dict:
    last = aliased(Message)
    author = aliased(User)
    last_id = select(func.max(last.id)).where(last.conversation_id == Conversation.id,
                                             last.message_type != MessageType.SYSTEM,
                                             last.recalled_at.is_(None)).correlate(Conversation).scalar_subquery()
    reply, reply_author = aliased(Message), aliased(User)
    last_reply_id = select(func.max(reply.id)).join(reply_author, reply_author.id == reply.sender_id).where(
        reply.conversation_id == Conversation.id, reply_author.role == UserRole.ADMIN,
        reply.message_type != MessageType.SYSTEM, reply.recalled_at.is_(None),
    ).correlate(Conversation).scalar_subquery()
    pending, pending_author = aliased(Message), aliased(User)
    waiting_since = select(func.min(pending.created_at)).join(pending_author, pending_author.id == pending.sender_id).where(
        pending.conversation_id == Conversation.id, pending_author.role != UserRole.ADMIN,
        pending.id > func.coalesce(last_reply_id, 0), pending.message_type != MessageType.SYSTEM,
        pending.recalled_at.is_(None),
    ).correlate(Conversation).scalar_subquery()
    messages = (await db.execute(select(Conversation.id, Message.id.label("message_id"), Message.content,
                                       Message.created_at, author.username, waiting_since.label("waiting_since"))
                                 .select_from(Conversation)
                                 .join(Message, Message.id == last_id).join(author, author.id == Message.sender_id)
                                 .where(service_scope(Conversation.id), author.role != UserRole.ADMIN)
                                 .order_by(waiting_since, Message.id).limit(limit))).all()
    now = datetime.now(UTC).replace(tzinfo=None)
    timeout = (await get_governance_settings(db)).reply_timeout_minutes
    items = []
    for row in messages:
        since = row.waiting_since or row.created_at
        items.append({"kind": "CHAT", "id": row.id, "message_id": row.message_id,
                      "title": row.username, "preview": row.content[:120],
                      "waiting_minutes": max(0, int((now - since).total_seconds() / 60)),
                      "overdue": now - since >= timedelta(minutes=timeout),
                      "created_at": since.replace(tzinfo=UTC).isoformat()})
    after_sales = (await db.scalars(select(OrderAfterSale).where(OrderAfterSale.status == AfterSaleStatus.PENDING)
                                    .order_by(OrderAfterSale.id).limit(limit))).all()
    for row in after_sales:
        items.append({"kind": "AFTER_SALE", "id": row.id, "title": f"订单 #{row.order_id} 售后",
                      "preview": (row.reason or "")[:120], "overdue": False,
                      "waiting_minutes": max(0, int((now - row.created_at).total_seconds() / 60)),
                      "created_at": row.created_at.replace(tzinfo=UTC).isoformat()})
    risks = (await db.scalars(select(ChatRiskEvent).where(ChatRiskEvent.status == "PENDING")
                              .order_by(ChatRiskEvent.created_at).limit(limit))).all()
    for row in risks:
        items.append({"kind": "CHAT_RISK", "id": row.id, "title": "聊天风险待处理",
                      "preview": row.content_snapshot[:120], "overdue": False,
                      "waiting_minutes": max(0, int((now - row.created_at).total_seconds() / 60)),
                      "created_at": row.created_at.replace(tzinfo=UTC).isoformat()})
    items.sort(key=lambda row: row["created_at"])
    return {"items": items[:limit], "reply_timeout_minutes": timeout}


async def claim_support_conversation(db, admin, conversation_id: int) -> None:
    conversation = await db.scalar(select(Conversation).where(Conversation.id == conversation_id,
                                                             service_scope(Conversation.id)).with_for_update())
    if conversation is None:
        raise HTTPException(404, "客服会话不存在")
    participant = await db.scalar(select(ConversationParticipant).where(
        ConversationParticipant.conversation_id == conversation_id, ConversationParticipant.user_id == admin.id,
    ))
    if participant is None:
        db.add(ConversationParticipant(conversation_id=conversation_id, user_id=admin.id, role_snapshot="ADMIN"))
        await db.flush()
