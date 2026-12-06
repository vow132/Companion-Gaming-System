"""Retain cancelled claims only while a concrete after-sale case is pending."""

from sqlalchemy import and_, or_, select

from app.models.order import ClaimLifecycleStatus, Order, OrderClaim
from app.models.order_after_sale import AfterSaleStatus, OrderAfterSale
from app.models.chat import Conversation, ConversationParticipant


def retained_claim_access():
    pending_case = select(OrderAfterSale.id).where(
        OrderAfterSale.order_id == OrderClaim.order_id,
        OrderAfterSale.booster_id == OrderClaim.booster_id,
        OrderAfterSale.status == AfterSaleStatus.PENDING,
    ).correlate(OrderClaim).exists()
    return or_(OrderClaim.status != ClaimLifecycleStatus.CANCELLED, pending_case)


def conversation_claim_access(user_id):
    revoked = select(OrderClaim.id).where(
        OrderClaim.order_id == Conversation.order_id, OrderClaim.booster_id == user_id,
        ~retained_claim_access(),
    ).correlate(Conversation, ConversationParticipant).exists()
    return ~revoked


def retained_order_condition(user_id: int):
    """SQL scope for a publisher, retained claimant, or legacy claimant."""
    claims = select(OrderClaim.id).where(OrderClaim.order_id == Order.id).correlate(Order).exists()
    retained = select(OrderClaim.id).where(
        OrderClaim.order_id == Order.id, OrderClaim.booster_id == user_id, retained_claim_access(),
    ).correlate(Order).exists()
    return or_(Order.user_id == user_id, retained, and_(Order.booster_id == user_id, ~claims))


async def has_retained_order_access(db, order_id: int, user_id: int) -> bool:
    return await db.scalar(select(Order.id).where(
        Order.id == order_id, retained_order_condition(user_id),
    )) is not None
