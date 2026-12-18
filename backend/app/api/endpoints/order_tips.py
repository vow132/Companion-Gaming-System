from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUser, DatabaseSession, get_current_admin
from app.api.rate_limit import enforce_user_limit
from app.models.user import User
from app.schemas.order_tip import CreateOrderTip, OrderTipEligibility, OrderTipItem, OrderTipList
from app.services import order_tip_service

router = APIRouter(tags=["订单打赏"])
# Existing admin /orders permission gives OPERATOR and FINANCE read-only tracing.
admin_router = APIRouter(prefix="/admin/orders/tips", tags=["打赏追溯"])


@router.get("/orders/{order_id}/tip-eligibility", response_model=OrderTipEligibility)
async def get_tip_eligibility(order_id: int, current_user: CurrentUser, db: DatabaseSession):
    return await order_tip_service.eligibility(db, order_id, current_user)


@router.post("/orders/{order_id}/tips", response_model=OrderTipItem, status_code=201)
async def create_order_tip(order_id: int, payload: CreateOrderTip, current_user: CurrentUser, db: DatabaseSession):
    await enforce_user_limit(current_user.id, "order_tip", 10, 60, code="tip_rate_limited")
    return await order_tip_service.create_tip(db, order_id, current_user, payload)


@router.get("/orders/{order_id}/tips", response_model=OrderTipList)
async def list_order_tips(
    order_id: int,
    current_user: CurrentUser,
    db: DatabaseSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return await order_tip_service.order_history(db, order_id, current_user, page=page, page_size=page_size)


@admin_router.get("", response_model=OrderTipList)
async def admin_list_tips(
    db: DatabaseSession,
    admin: Annotated[User, Depends(get_current_admin)],
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    order_id: int | None = Query(None, ge=1),
    sender_id: int | None = Query(None, ge=1),
    recipient_id: int | None = Query(None, ge=1),
):
    return await order_tip_service.list_tips(
        db, page=page, page_size=page_size, order_id=order_id, sender_id=sender_id, recipient_id=recipient_id
    )
