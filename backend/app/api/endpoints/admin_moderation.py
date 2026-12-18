"""公开内容巡检；管理员隐藏不会被用户自行上下架覆盖。"""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, or_, select

from app.api.deps import DatabaseSession, get_current_admin
from app.models.booster_service import BoosterService
from app.models.review import Review
from app.models.user import User, UserRole
from app.models.voice_submission import BoosterApplicationHistory, VoiceSubmission
from app.schemas.booster_profile import ProfilePreferences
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


class VoiceRemoval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)
    expected_voice_url: str = Field(min_length=1, max_length=2048)

    @field_validator("reason")
    @classmethod
    def reason_required(cls, value):
        if not value.strip():
            raise ValueError("请填写处理原因")
        return value.strip()


class VoiceReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    approve: bool
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def reason_required(cls, value):
        return VoiceRemoval.reason_required(value)


class ApplicationReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Applications predating migration 094 have version zero; their immutable
    # migrated snapshot must remain reviewable through the enhanced endpoint.
    version: int = Field(ge=0)
    approve: bool
    review_note: str | None = Field(default=None, max_length=500)


class ProfileDetailsModeration(ProfilePreferences):
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def reason_required(cls, value):
        return VoiceRemoval.reason_required(value)

    @model_validator(mode="after")
    def details_required(self):
        if not self.model_fields_set.intersection({"heroes", "rank_tags", "regular_hours"}):
            raise ValueError("请选择需要处理的资料字段")
        return self


async def _list(db, model, filters, page, page_size):
    total = int(await db.scalar(select(func.count(model.id)).where(*filters)) or 0)
    rows = (await db.scalars(select(model).where(*filters).order_by(model.id.desc())
                           .offset((page - 1) * page_size).limit(page_size))).unique().all()
    return rows, total


@router.get("/voices")
async def list_voice_reviews(db: DatabaseSession, current_admin: Annotated[User, Depends(get_current_admin)],
    q: str = Query("", max_length=100), status: str = Query("PENDING", pattern="^(PENDING|APPROVED|REJECTED|SUPERSEDED|DELETED|)$"),
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    from app.services.voice_service import voice_submission_payload
    filters = [VoiceSubmission.purpose == "PROFILE"]
    if status:
        filters.append(VoiceSubmission.status == status)
    if q.strip():
        filters.append(VoiceSubmission.user_id.in_(select(User.id).where(User.username.contains(q.strip(), autoescape=True))))
    rows, total = await _list(db, VoiceSubmission, filters, page, page_size)
    users = {row.id: row for row in (await db.scalars(select(User).where(User.id.in_({row.user_id for row in rows})))).all()}
    items = [{**voice_submission_payload(row), "user_id": row.user_id, "username": users[row.user_id].username} for row in rows]
    return await sign_urls_in_payload(db, {"items": items, "total": total}, current_admin)


@router.post("/voices/{submission_id}/review")
async def moderate_voice(submission_id: int, payload: VoiceReview, db: DatabaseSession,
    current_admin: Annotated[User, Depends(get_current_admin)]):
    from app.services.voice_moderation_service import review_voice
    result = await review_voice(db, current_admin, submission_id, payload.version, payload.approve, payload.reason)
    return await sign_urls_in_payload(db, result, current_admin)


@router.get("/applications")
async def application_history(db: DatabaseSession, current_admin: Annotated[User, Depends(get_current_admin)],
    q: str = Query("", max_length=100), status: str = Query("PENDING", pattern="^(PENDING|APPROVED|REJECTED|SUPERSEDED|)$"),
    user_id: int | None = Query(None, ge=1), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    from app.services.onboarding_service import application_payload
    filters = []
    if status:
        filters.append(BoosterApplicationHistory.status == status)
    if user_id:
        filters.append(BoosterApplicationHistory.user_id == user_id)
    if q.strip():
        filters.append(BoosterApplicationHistory.user_id.in_(select(User.id).where(User.username.contains(q.strip(), autoescape=True))))
    rows, total = await _list(db, BoosterApplicationHistory, filters, page, page_size)
    users = {row.id: row for row in (await db.scalars(select(User).where(User.id.in_({row.user_id for row in rows})))).all()}
    return await sign_urls_in_payload(db, {"items": [await application_payload(db, row, users[row.user_id]) for row in rows], "total": total}, current_admin)


@router.post("/applications/{application_id}/review")
async def review_application_history(application_id: int, payload: ApplicationReview, db: DatabaseSession,
    current_admin: Annotated[User, Depends(get_current_admin)]):
    from app.services.user_service import get_user_service
    from app.services.onboarding_service import application_payload
    row = await db.get(BoosterApplicationHistory, application_id)
    if row is None:
        raise HTTPException(404, "申请不存在")
    if row.version != payload.version:
        raise HTTPException(409, "申请版本已变更，请刷新列表")
    user = await get_user_service(db).review_booster_application(current_admin, row.user_id, payload.approve,
        payload.version, payload.review_note)
    from app.models.notification import NotificationType
    from app.api.notification_utils import notify_user
    await notify_user(db, user_id=row.user_id,
        type=NotificationType.APPLICATION_APPROVED if payload.approve else NotificationType.APPLICATION_REJECTED,
        title="达人入驻审核结果",
        content="您的达人入驻申请已通过" if payload.approve else f"您的达人入驻申请未通过：{payload.review_note or '请查看申请记录'}",
        link="/apply", ref_id=row.user_id)
    await db.refresh(row)
    return await sign_urls_in_payload(db, await application_payload(db, row, user), current_admin)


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
                "avatar_url": row.avatar_url, "bio": row.bio, "profile_hidden": row.profile_hidden,
                "voice_url": row.voice_url, "voice_duration_seconds": row.voice_duration_seconds,
                "heroes": row.heroes or [], "rank_tags": row.rank_tags or [],
                "regular_hours": row.regular_hours or []} for row in rows], "total": total}, current_admin)


@router.delete("/boosters/{booster_id}/voice")
async def remove_voice(booster_id: int, payload: VoiceRemoval, db: DatabaseSession,
                       current_admin: Annotated[User, Depends(get_current_admin)]):
    from app.services.voice_moderation_service import remove_booster_voice
    if audit := db.info.get("admin_audit"):
        audit.reason = payload.reason
    return await remove_booster_voice(db, booster_id, payload.expected_voice_url)


@router.patch("/boosters/{booster_id}/details")
async def moderate_details(booster_id: int, payload: ProfileDetailsModeration, db: DatabaseSession,
                           current_admin: Annotated[User, Depends(get_current_admin)]):
    row = await db.scalar(select(User).where(User.id == booster_id, User.role == UserRole.BOOSTER)
                          .with_for_update().execution_options(populate_existing=True))
    if row is None:
        raise HTTPException(404, "达人不存在")
    for key, value in payload.model_dump(exclude_unset=True, exclude={"reason"}).items():
        setattr(row, key, value)
    if audit := db.info.get("admin_audit"):
        audit.reason = payload.reason
    await db.flush()
    return {"id": row.id, "heroes": row.heroes or [], "rank_tags": row.rank_tags or [],
            "regular_hours": row.regular_hours or []}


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
