"""Customer-service work queue, independent fund reviews and private exports."""
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.deps import DatabaseSession, get_current_admin
from app.models.admin_governance import AdminExportJob, FundApproval, SupportReplyTemplate
from app.models.user import User
from app.services import admin_export_service, fund_approval_service, storage_service, support_queue_service
from app.services.admin_security import ensure_super_admin

router = APIRouter(prefix="/admin", tags=["后台治理"])
Admin = Annotated[User, Depends(get_current_admin)]


class GovernanceSettings(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")
    review_threshold: Decimal = Field(default=Decimal("5000"), ge=0, le=9999999999, max_digits=12, decimal_places=2)
    export_threshold: int = Field(default=5000, ge=100, le=10000)
    reply_timeout_minutes: int = Field(default=15, ge=1, le=1440)


class FundRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["BALANCE", "DEPOSIT", "WITHDRAWAL", "PAYOUT_BATCH", "RECHARGE"]
    target_id: int = Field(ge=1)
    amount: Decimal = Field(max_digits=12, decimal_places=2)
    reason: str = Field(min_length=3, max_length=255)
    payment_reference: str | None = Field(default=None, min_length=1, max_length=128)
    status: Literal["SUCCESS", "FAILED"] | None = None


class ReviewRequest(BaseModel):
    approve: bool
    reason: str = Field(min_length=3, max_length=500)


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["USERS", "ORDERS", "TRANSACTIONS", "BOOSTER_INCOME"]
    filters: dict[str, str] = Field(default_factory=dict, max_length=5)
    always_async: bool = False


class ReplyTemplateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=2000)


@router.get("/governance/settings", response_model=GovernanceSettings)
async def governance_settings(db: DatabaseSession, admin: Admin):
    ensure_super_admin(admin)
    return await fund_approval_service.get_governance_settings(db)


@router.put("/governance/settings", response_model=GovernanceSettings)
async def update_governance_settings(payload: GovernanceSettings, db: DatabaseSession, admin: Admin):
    ensure_super_admin(admin)
    row = await fund_approval_service.get_governance_settings(db)
    for key, value in payload.model_dump().items():
        setattr(row, key, value)
    await db.flush()
    return row


@router.get("/governance/approvals")
async def approvals(db: DatabaseSession, admin: Admin,
                    status: Literal["PENDING", "APPROVED", "REJECTED"] = "PENDING",
                    before_id: int | None = Query(None, ge=1), limit: int = Query(30, ge=1, le=100)):
    fund_approval_service.ensure_finance(admin)
    filters = [FundApproval.status == status]
    if before_id is not None:
        filters.append(FundApproval.id < before_id)
    rows = (await db.scalars(select(FundApproval).where(*filters).order_by(FundApproval.id.desc()).limit(limit))).all()
    return {"items": [fund_approval_service.approval_response(row) for row in rows],
            "next_before_id": rows[-1].id if len(rows) == limit else None}


@router.post("/governance/approvals", status_code=202)
async def submit_approval(payload: FundRequest, db: DatabaseSession, admin: Admin,
                           request_key: str | None = Header(None, alias="Idempotency-Key", max_length=64)):
    if payload.action == "WITHDRAWAL" and not payload.payment_reference:
        raise HTTPException(400, "请填写打款凭证号")
    if payload.action == "RECHARGE" and not payload.status:
        raise HTTPException(400, "请选择目标支付状态")
    details = {"reason": payload.reason}
    if payload.action == "WITHDRAWAL":
        details = {"payment_reference": payload.payment_reference}
    elif payload.action == "RECHARGE":
        details = {"status": payload.status, "reason": payload.reason}
    row = await fund_approval_service.submit_fund_approval(db, admin, payload.action, payload.target_id,
                                                          payload.amount, details, request_key)
    return fund_approval_service.approval_response(row)


@router.post("/governance/approvals/{approval_id}/review")
async def review_approval(approval_id: int, payload: ReviewRequest, db: DatabaseSession, admin: Admin):
    row = await fund_approval_service.review_fund_approval(db, admin, approval_id, payload.approve, payload.reason)
    return fund_approval_service.approval_response(row)


@router.post("/governance/exports")
async def create_export(payload: ExportRequest, db: DatabaseSession, admin: Admin):
    result = await admin_export_service.request_export(db, admin, payload.kind, payload.filters,
                                                       always_async=payload.always_async)
    if isinstance(result, str):
        return Response(result.encode("utf-8"), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{payload.kind.lower()}.csv"',
                                 "Cache-Control": "no-store"})
    return JSONResponse(admin_export_service.job_response(result), status_code=202)


@router.get("/governance/exports")
async def list_exports(db: DatabaseSession, admin: Admin, before_id: int | None = Query(None, ge=1)):
    filters = [AdminExportJob.requested_by == admin.id]
    if before_id:
        filters.append(AdminExportJob.id < before_id)
    rows = (await db.scalars(select(AdminExportJob).where(*filters).order_by(AdminExportJob.id.desc()).limit(30))).all()
    return {"items": [admin_export_service.job_response(row) for row in rows],
            "next_before_id": rows[-1].id if len(rows) == 30 else None}


@router.get("/governance/exports/{job_id}/download")
async def download_export(job_id: int, db: DatabaseSession, admin: Admin):
    row = await db.scalar(select(AdminExportJob).where(AdminExportJob.id == job_id,
                                                     AdminExportJob.requested_by == admin.id))
    if row is None:
        raise HTTPException(404, "导出任务不存在")
    admin_export_service.ensure_export_permission(admin, row.kind)
    if row.status != "SUCCESS" or not row.object_key or not row.expires_at:
        raise HTTPException(409, "导出尚未完成")
    if row.expires_at <= datetime.now(UTC).replace(tzinfo=None):
        raise HTTPException(410, "下载已过期，请重新导出")
    config = await storage_service.get_cos_config(db)
    if config is None:
        raise HTTPException(503, "COS 当前不可用")
    stream = await storage_service.open_stream_for_config(row.object_key, config, timeout_seconds=30)
    if stream is None:
        raise HTTPException(404, "导出文件不存在")
    iterator, size = stream
    headers = {"Content-Disposition": f'attachment; filename="{row.filename}"', "Cache-Control": "no-store"}
    if size is not None:
        headers["Content-Length"] = str(size)
    return StreamingResponse(iterator, media_type="text/csv; charset=utf-8", headers=headers)


@router.get("/support/queue")
async def support_queue(db: DatabaseSession, admin: Admin, limit: int = Query(50, ge=1, le=100)):
    return await support_queue_service.support_queue(db, limit)


@router.post("/support/conversations/{conversation_id}/claim")
async def claim_conversation(conversation_id: int, db: DatabaseSession, admin: Admin):
    await support_queue_service.claim_support_conversation(db, admin, conversation_id)
    return {"conversation_id": conversation_id}


@router.get("/support/templates")
async def reply_templates(db: DatabaseSession, admin: Admin):
    rows = (await db.scalars(select(SupportReplyTemplate).order_by(SupportReplyTemplate.id).limit(100))).all()
    return {"items": [{"id": row.id, "title": row.title, "content": row.content} for row in rows]}


@router.post("/support/templates", status_code=201)
async def create_reply_template(payload: ReplyTemplateRequest, db: DatabaseSession, admin: Admin):
    row = SupportReplyTemplate(**payload.model_dump(), created_by=admin.id)
    db.add(row)
    await db.flush()
    return {"id": row.id, "title": row.title, "content": row.content}


@router.delete("/support/templates/{template_id}")
async def delete_reply_template(template_id: int, db: DatabaseSession, admin: Admin):
    row = await db.get(SupportReplyTemplate, template_id)
    if row is None:
        raise HTTPException(404, "回复模板不存在")
    if row.created_by != admin.id:
        ensure_super_admin(admin)
    await db.delete(row)
    return {"success": True}
