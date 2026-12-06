"""Review service module. Business logic for bidirectional reviews."""

from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import ClaimLifecycleStatus, Order, OrderClaim, OrderStatus
from app.models.review import Review
from app.models.user import User
from app.schemas.review import ReviewCreate, ReviewUpdate


class ReviewService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def create_review(
        self, order_id: int, user: User, data: ReviewCreate
    ) -> Review:
        """Create a review on a completed order."""
        order = await self._get_completed_order(order_id)
        target_id = await self._resolve_target(order, user, data.target_id)

        # Check duplicate
        existing = await self._db.execute(
            select(Review).where(
                Review.order_id == order_id,
                Review.reviewer_id == user.id, Review.target_id == target_id,
            )
        )
        if existing.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="你已经评价过这个订单了",
            )

        review = Review(
            order_id=order_id,
            reviewer_id=user.id,
            target_id=target_id,
            rating=data.rating,
            content=data.content,
        )
        self._db.add(review)
        await self._db.flush()
        await self._db.refresh(review)
        from app.services.credit_service import get_credit_service
        await get_credit_service(self._db).recalculate(review.target_id)
        return review

    async def update_review(
        self, order_id: int, user: User, data: ReviewUpdate
    ) -> Review:
        """Update own review."""
        order = await self._get_completed_order(order_id)
        target_id = await self._resolve_target(order, user, data.target_id)
        result = await self._db.execute(
            select(Review).where(
                Review.order_id == order_id,
                Review.reviewer_id == user.id, Review.target_id == target_id,
            )
        )
        review = result.scalar_one_or_none()
        if review is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="未找到你的评价",
            )

        if data.rating is not None:
            review.rating = data.rating
        if data.content is not None:
            review.content = data.content
        review.updated_at = datetime.now(timezone.utc)

        await self._db.flush()
        await self._db.refresh(review)
        from app.services.credit_service import get_credit_service
        await get_credit_service(self._db).recalculate(review.target_id)
        return review

    async def get_order_reviews(self, order_id: int) -> list[Review]:
        """Get all reviews for an order."""
        result = await self._db.execute(
            select(Review)
            .where(Review.order_id == order_id)
            .order_by(Review.created_at.asc())
        )
        return list(result.scalars().all())

    async def get_user_reviews(self, user_id: int) -> tuple[list[Review], float | None]:
        """Get reviews received by a user, with average rating."""
        result = await self._db.execute(
            select(Review)
            .where(Review.target_id == user_id, Review.is_hidden.is_(False))
            .order_by(Review.created_at.desc())
        )
        reviews = list(result.scalars().all())

        avg_result = await self._db.execute(
            select(func.avg(Review.rating)).where(Review.target_id == user_id, Review.is_hidden.is_(False))
        )
        avg = avg_result.scalar()
        average_rating = round(float(avg), 1) if avg is not None else None

        return reviews, average_rating

    async def _get_completed_order(self, order_id: int) -> Order:
        result = await self._db.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        order = result.scalar_one_or_none()
        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="订单不存在",
            )
        if order.status != OrderStatus.COMPLETED and not await self._db.scalar(select(OrderClaim.id).where(
            OrderClaim.order_id == order_id, OrderClaim.status == ClaimLifecycleStatus.SETTLED).limit(1)):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="只有已完成的订单或已结算的名额才能评价",
            )
        return order

    async def _resolve_target(self, order: Order, user: User, target_id: int | None) -> int:
        claims = (await self._db.execute(select(OrderClaim.booster_id, OrderClaim.status)
            .where(OrderClaim.order_id == order.id))).all()
        workers = {uid for uid, state in claims if state == ClaimLifecycleStatus.SETTLED}
        if not claims and order.status == OrderStatus.COMPLETED and order.booster_id is not None:
            workers = {order.booster_id}
        if user.id == order.user_id:
            if target_id is None and len(workers) == 1:
                return next(iter(workers))
            if target_id in workers:
                return target_id
            raise HTTPException(400, "请选择已结算名额的打手")
        if user.id in workers and target_id in (None, order.user_id):
            return order.user_id
        raise HTTPException(403, "只有该名额的履约双方可以互评")


def get_review_service(db: AsyncSession) -> ReviewService:
    return ReviewService(db)
