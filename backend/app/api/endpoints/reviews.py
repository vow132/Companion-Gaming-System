"""Review API endpoints."""

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import CurrentUser, DatabaseSession, OptionalCurrentUser
from app.api.notification_utils import notify_user
from app.models.notification import NotificationType
from app.models.order import Order, OrderClaim
from app.models.user import User, UserRole
from app.schemas.review import (
    PublicReviewList,
    ReviewCreate,
    ReviewListResponse,
    ReviewResponse,
    ReviewUpdate,
)
from app.services.profile_visibility import profile_access_condition
from app.services.review_service import get_review_service

router = APIRouter(tags=["评价"])


@router.post(
    "/orders/{order_id}/reviews",
    response_model=ReviewResponse,
    status_code=201,
    summary="创建评价",
)
async def create_review(
    order_id: int,
    data: ReviewCreate,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> ReviewResponse:
    """Create a review for a completed order. Only order participants."""
    service = get_review_service(db)
    review = await service.create_review(order_id, current_user, data)
    # Notify the reviewed user
    if review.target_id and review.target_id != current_user.id:
        await notify_user(
            db,
            user_id=review.target_id,
            type=NotificationType.REVIEW_RECEIVED,
            title="收到新评价",
            content=f"{current_user.username} 给你的订单留下了 {review.rating} 星评价",
            link=f"/orders/{order_id}",
            ref_id=review.id,
        )
    return ReviewResponse.model_validate(review)


@router.put(
    "/orders/{order_id}/reviews",
    response_model=ReviewResponse,
    summary="修改评价",
)
async def update_review(
    order_id: int,
    data: ReviewUpdate,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> ReviewResponse:
    """Update own review on an order."""
    service = get_review_service(db)
    review = await service.update_review(order_id, current_user, data)
    return ReviewResponse.model_validate(review)


@router.get(
    "/orders/{order_id}/reviews",
    response_model=ReviewListResponse,
    summary="获取订单评价",
)
async def get_order_reviews(
    order_id: int,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> ReviewListResponse:
    """List reviews for an order."""
    service = get_review_service(db)
    order = await db.get(Order, order_id)
    if order is None:
        raise HTTPException(404, "订单不存在")
    if current_user.role != UserRole.ADMIN and current_user.id not in (order.user_id, order.booster_id):
        claim = await db.scalar(select(OrderClaim.id).where(
            OrderClaim.order_id == order_id, OrderClaim.booster_id == current_user.id).limit(1))
        if claim is None:
            raise HTTPException(403, "仅订单参与者可以查看评价")
    reviews = await service.get_order_reviews(order_id)
    if current_user.role != UserRole.ADMIN and current_user.id != order.user_id:
        reviews = [r for r in reviews if current_user.id in (r.reviewer_id, r.target_id)]
    return ReviewListResponse(items=reviews, total=len(reviews))


@router.get(
    "/users/{user_id}/reviews",
    response_model=PublicReviewList,
    summary="获取用户收到的评价",
)
async def get_user_reviews(
    user_id: int,
    db: DatabaseSession,
    viewer: OptionalCurrentUser,
) -> PublicReviewList:
    """List reviews received by a user. Public endpoint."""
    service = get_review_service(db)
    target = await db.scalar(select(User).where(
        User.id == user_id, User.role == UserRole.BOOSTER, profile_access_condition(viewer),
    ))
    if target is None:
        raise HTTPException(404, "达人不存在")
    reviews, avg = await service.get_user_reviews(user_id)
    from app.services.product_service import public_review
    return PublicReviewList(items=[public_review(r) for r in reviews], total=len(reviews), average_rating=avg)
