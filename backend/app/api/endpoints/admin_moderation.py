"""公开内容巡检；管理员隐藏不会被用户自行上下架覆盖。"""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.api.deps import DatabaseSession, get_current_admin
from app.models.booster_service import BoosterService
from app.models.review import Review
from app.models.user import User, UserRole
from app.services.url_signing import sign_urls_in_payload

router = APIRouter(prefix="/admin/moderation", tags=["admin-moderation"])


class ServiceModeration(BaseModel):
    is_available: bool
    reason: str = Field(default="后台服务卡巡检", max_length=500)


class ReviewModeration(BaseModel):
    is_hidden: bool
    reason: str = Field(default="后台评价巡检", max_length=500)


class ProfileModeration(BaseModel):
    profile_hidden: bool
    reason: str = Field(default="后台达人资料巡检", max_length=500)


async def _list(db, model, filters, page, page_size):
    total = int(await db.scalar(select(func.count(model.id)).where(*filters)) or 0)
    rows = (await db.scalars(select(model).where(*filters).order_by(model.id.desc())
                           .offset((page - 1) * page_size).limit(page_size))).unique().all()
    return rows, total


@router.get("/services")
async def list_services(db: DatabaseSession, current_admin: Annotated[User, Depends(get_current_admin)],
                        q: str = Query("", max_length=100), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    filters = [BoosterService.title.contains(q.strip(), autoescape=True)] if q.strip() else []
    rows, total = await _list(db, BoosterService, filters, page, page_size)
    items = [{"id": row.id, "booster_id": row.booster_id, "title": row.title,
              "description": row.description, "cover_url": row.cover_url,
              "is_available": row.is_available and not row.moderation_hidden,
              "moderation_hidden": row.moderation_hidden} for row in rows]
    return await sign_urls_in_payload(db, {"items": items, "total": total}, current_admin)


@router.patch("/services/{service_id}")
async def moderate_service(service_id: int, payload: ServiceModeration, db: DatabaseSession,
                           current_admin: Annotated[User, Depends(get_current_admin)]):
    row = await db.scalar(select(BoosterService).where(BoosterService.id == service_id).with_for_update())
    if row is None:
        raise HTTPException(404, "服务不存在")
    row.moderation_hidden = not payload.is_available
    if audit := db.info.get("admin_audit"):
        audit.reason = payload.reason
    await db.flush()
    return {"id": row.id, "is_available": row.is_available and not row.moderation_hidden}


@router.get("/reviews")
async def list_reviews(db: DatabaseSession, current_admin: Annotated[User, Depends(get_current_admin)],
                       q: str = Query("", max_length=100), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    filters = [Review.content.contains(q.strip(), autoescape=True)] if q.strip() else []
    rows, total = await _list(db, Review, filters, page, page_size)
    return {"items": [{"id": row.id, "order_id": row.order_id, "reviewer_id": row.reviewer_id,
                       "target_id": row.target_id, "rating": row.rating, "content": row.content,
                       "is_hidden": row.is_hidden} for row in rows], "total": total}


@router.patch("/reviews/{review_id}")
async def moderate_review(review_id: int, payload: ReviewModeration, db: DatabaseSession,
                          current_admin: Annotated[User, Depends(get_current_admin)]):
    from app.services.credit_service import get_credit_service
    row = await db.scalar(select(Review).where(Review.id == review_id).with_for_update())
    if row is None:
        raise HTTPException(404, "评价不存在")
    row.is_hidden = payload.is_hidden
    if audit := db.info.get("admin_audit"):
        audit.reason = payload.reason
    await db.flush()
    await get_credit_service(db).recalculate(row.target_id)
    return {"id": row.id, "is_hidden": row.is_hidden}


@router.get("/boosters")
async def list_boosters(db: DatabaseSession, current_admin: Annotated[User, Depends(get_current_admin)],
                        q: str = Query("", max_length=100), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    filters = [User.role == UserRole.BOOSTER]
    if q.strip():
        filters.append(or_(User.username.contains(q.strip(), autoescape=True), User.bio.contains(q.strip(), autoescape=True)))
    rows, total = await _list(db, User, filters, page, page_size)
    return await sign_urls_in_payload(db, {"items": [{"id": row.id, "username": row.username,
                "avatar_url": row.avatar_url, "bio": row.bio, "profile_hidden": row.profile_hidden} for row in rows], "total": total}, current_admin)


@router.patch("/boosters/{booster_id}")
async def moderate_profile(booster_id: int, payload: ProfileModeration, db: DatabaseSession,
                           current_admin: Annotated[User, Depends(get_current_admin)]):
    row = await db.scalar(select(User).where(User.id == booster_id, User.role == UserRole.BOOSTER).with_for_update())
    if row is None:
        raise HTTPException(404, "达人不存在")
    row.profile_hidden = payload.profile_hidden
    if audit := db.info.get("admin_audit"):
        audit.reason = payload.reason
    await db.flush()
    return {"id": row.id, "profile_hidden": row.profile_hidden}
