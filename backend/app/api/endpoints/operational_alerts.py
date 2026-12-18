"""Operational thresholds, risk metrics and persistent handling history."""
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select

from app.api.deps import DatabaseSession, get_current_admin
from app.models.risk_alert import RiskAlert, RiskAlertAction
from app.models.user import User
from app.services.operational_alert_service import (
    METRIC_SCOPE,
    alert_payload,
    collect_user_metrics,
    date_text,
    get_settings,
    handle_alert,
    scan_operational_alerts,
    settings_payload,
)

router = APIRouter(prefix="/admin/operational-alerts", tags=["admin-operational-alerts"])
Admin = Annotated[User, Depends(get_current_admin)]


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unclaimed_enabled: bool
    unclaimed_minutes: int = Field(ge=1, le=1440)
    risk_enabled: bool
    minimum_sample: int = Field(ge=1, le=10000)
    cancellation_rate: Decimal = Field(gt=0, le=100, decimal_places=2)
    refund_rate: Decimal = Field(gt=0, le=100, decimal_places=2)
    dispute_count: int = Field(ge=1, le=10000)


class HandleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["PROCESS", "CLOSE"]
    note: str = Field(min_length=1, max_length=500)

    @field_validator("note")
    @classmethod
    def note_required(cls, value):
        if not value.strip():
            raise ValueError("请填写处理记录")
        return value.strip()


@router.get("/settings")
async def read_settings(db: DatabaseSession, admin: Admin):
    return {**settings_payload(await get_settings(db)), "metric_scope": METRIC_SCOPE}


@router.put("/settings")
async def update_settings(payload: SettingsUpdate, db: DatabaseSession, admin: Admin):
    row = await get_settings(db, lock=True)
    for key, value in payload.model_dump().items():
        setattr(row, key, value)
    row.updated_by = admin.id
    await db.flush()
    return {**settings_payload(row), "metric_scope": METRIC_SCOPE}


@router.post("/scan")
async def scan_alerts(db: DatabaseSession, admin: Admin):
    return await scan_operational_alerts(db)


@router.get("/metrics")
async def user_metrics(db: DatabaseSession, admin: Admin, page: int = Query(1, ge=1),
                       page_size: int = Query(20, ge=1, le=100)):
    items = await collect_user_metrics(db, await get_settings(db))
    return {"items": items[(page - 1) * page_size:page * page_size], "total": len(items), "metric_scope": METRIC_SCOPE}


@router.get("")
async def list_alerts(db: DatabaseSession, admin: Admin, status: Literal["OPEN", "PROCESSING", "CLOSED", "RECOVERED"] | None = None,
                      kind: Literal["UNCLAIMED", "USER_RISK"] | None = None, page: int = Query(1, ge=1),
                      page_size: int = Query(20, ge=1, le=100)):
    filters = []
    if status:
        filters.append(RiskAlert.status == status)
    if kind:
        filters.append(RiskAlert.kind == kind)
    total = await db.scalar(select(func.count(RiskAlert.id)).where(*filters))
    items = (await db.scalars(select(RiskAlert).where(*filters).order_by(RiskAlert.last_triggered_at.desc(), RiskAlert.id.desc())
                              .offset((page - 1) * page_size).limit(page_size))).all()
    return {"items": [alert_payload(row) for row in items], "total": total, "page": page, "page_size": page_size}


@router.get("/{alert_id}/actions")
async def history(alert_id: int, db: DatabaseSession, admin: Admin, page: int = Query(1, ge=1),
                  page_size: int = Query(20, ge=1, le=100)):
    if await db.get(RiskAlert, alert_id) is None:
        raise HTTPException(404, "预警不存在")
    total = await db.scalar(select(func.count(RiskAlertAction.id)).where(RiskAlertAction.alert_id == alert_id))
    rows = (await db.execute(select(RiskAlertAction, User.username).outerjoin(User, User.id == RiskAlertAction.actor_id)
                            .where(RiskAlertAction.alert_id == alert_id).order_by(RiskAlertAction.id.desc())
                            .offset((page - 1) * page_size).limit(page_size))).all()
    return {"items": [{"id": row.id, "episode": row.episode, "action": row.action, "actor_id": row.actor_id,
                       "actor_name": name, "note": row.note, "snapshot": row.snapshot, "created_at": date_text(row.created_at)}
                      for row, name in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/{alert_id}/orders")
async def related_orders(alert_id: int, db: DatabaseSession, admin: Admin, page: int = Query(1, ge=1),
                         page_size: int = Query(20, ge=1, le=100)):
    row = await db.get(RiskAlert, alert_id)
    if row is None:
        raise HTTPException(404, "预警不存在")
    data = row.snapshot
    ids = [row.order_id] if row.order_id else sorted(set(
        data.get("cancelled_order_ids", []) + data.get("refunded_order_ids", []) + data.get("dispute_order_ids", [])))
    return {"items": [{"id": oid, "cancelled": oid in data.get("cancelled_order_ids", []),
                       "refunded": oid in data.get("refunded_order_ids", []), "disputed": oid in data.get("dispute_order_ids", [])}
                      for oid in ids[(page - 1) * page_size:page * page_size]],
            "total": len(ids), "page": page, "page_size": page_size}


@router.post("/{alert_id}/handle")
async def handle(alert_id: int, payload: HandleUpdate, db: DatabaseSession, admin: Admin):
    if audit := db.info.get("admin_audit"):
        audit.reason = payload.note
    return await handle_alert(db, alert_id, payload.action, payload.note, admin.id)
