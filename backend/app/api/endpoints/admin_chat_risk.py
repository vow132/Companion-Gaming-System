"""运营文本风险审核；权限与审计沿用后台统一依赖。"""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select

from app.api.deps import DatabaseSession, get_current_admin
from app.models.chat_risk import ChatRiskDecision, ChatRiskEvent, ChatRiskSettings
from app.models.user import User
from app.schemas.chat_risk import ChatRiskConfiguration, ChatRiskEventResponse, ChatRiskReview
from app.schemas.serializers import serialize_datetime_utc
from app.services.chat_risk_service import get_risk_configuration

router = APIRouter(prefix="/admin/moderation/chat-risk", tags=["聊天风控"])
Admin = Annotated[User, Depends(get_current_admin)]


@router.get("/settings", response_model=ChatRiskConfiguration)
async def get_settings(db: DatabaseSession, admin: Admin):
    row = await get_risk_configuration(db)
    return ChatRiskConfiguration.model_validate(row, from_attributes=True)


@router.put("/settings", response_model=ChatRiskConfiguration)
async def update_settings(payload: ChatRiskConfiguration, db: DatabaseSession, admin: Admin):
    await get_risk_configuration(db)
    row = await db.scalar(select(ChatRiskSettings).where(ChatRiskSettings.id == 1).with_for_update())
    for key, value in payload.model_dump().items():
        setattr(row, key, value)
    if audit := db.info.get("admin_audit"):
        audit.reason = "更新聊天文本风险规则"
    await db.flush()
    return payload


@router.get("/events")
async def list_events(db: DatabaseSession, admin: Admin,
                      status: str | None = Query(None, pattern=r"^(PENDING|ALLOWED|CONFIRMED)$"),
                      page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    filters = [ChatRiskEvent.status == status] if status else []
    total = int(await db.scalar(select(func.count(ChatRiskEvent.id)).where(*filters)) or 0)
    rows = (await db.scalars(select(ChatRiskEvent).where(*filters)
                            .order_by(ChatRiskEvent.created_at.desc(), ChatRiskEvent.id.desc())
                            .offset((page - 1) * page_size).limit(page_size))).all()
    return {"items": [ChatRiskEventResponse.model_validate(row) for row in rows], "total": total,
            "page": page, "page_size": page_size, "pages": (total + page_size - 1) // page_size}


@router.get("/events/{event_id}/decisions")
async def list_decisions(event_id: int, db: DatabaseSession, admin: Admin):
    if await db.get(ChatRiskEvent, event_id) is None:
        raise HTTPException(404, "风险记录不存在")
    rows = (await db.scalars(select(ChatRiskDecision).where(ChatRiskDecision.event_id == event_id)
                            .order_by(ChatRiskDecision.id))).all()
    return {"items": [{"id": row.id, "reviewer_id": row.reviewer_id, "status": row.status,
                       "reason": row.reason, "created_at": serialize_datetime_utc(row.created_at)} for row in rows]}


@router.patch("/events/{event_id}", response_model=ChatRiskEventResponse)
async def review_event(event_id: int, payload: ChatRiskReview, db: DatabaseSession, admin: Admin):
    row = await db.scalar(select(ChatRiskEvent).where(ChatRiskEvent.id == event_id).with_for_update())
    if row is None:
        raise HTTPException(404, "风险记录不存在")
    if row.revision != payload.expected_revision:
        raise HTTPException(409, "记录已被其他运营处理，请刷新后再操作")
    row.status = payload.status
    row.revision += 1
    db.add(ChatRiskDecision(event_id=row.id, reviewer_id=admin.id, status=payload.status, reason=payload.reason))
    if audit := db.info.get("admin_audit"):
        audit.reason = payload.reason
    await db.flush()
    return row
