"""打手分成档位 / 收入月报（打手自己看）与后台财务报表（2026-11-29）。"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from app.models.admin_audit import AdminAuditLog
from app.api.deps import CurrentUser, DatabaseSession, get_current_admin
from app.core.product_time import product_local_date
from app.models.user import User, UserRole
from app.services import commission_service, finance_report_service

router = APIRouter(tags=["财务"])


class TierBrief(BaseModel):
    name: str
    min_settled_orders: int
    require_ace: bool
    fee_rate: Decimal


class CommissionStatusResponse(BaseModel):
    enabled: bool
    window_days: int
    settled_count: int
    global_rate: Decimal
    current_name: str | None
    current_rate: Decimal
    next_name: str | None
    next_rate: Decimal | None
    next_min_settled: int | None
    tiers: list[TierBrief]


class IncomeMonth(BaseModel):
    month: str
    settled_orders: int
    income: Decimal
    service_fee: Decimal
    deductions: Decimal
    net: Decimal
    withdrawn: Decimal


class IncomeReportResponse(BaseModel):
    items: list[IncomeMonth]


@router.get("/me/commission", response_model=CommissionStatusResponse, summary="我的分成档位")
async def my_commission(current_user: CurrentUser, db: DatabaseSession) -> CommissionStatusResponse:
    info = await commission_service.booster_status(db, current_user)
    return CommissionStatusResponse(
        enabled=info.enabled,
        window_days=info.window_days,
        settled_count=info.settled_count,
        global_rate=info.global_rate,
        current_name=info.current_name,
        current_rate=info.current_rate,
        next_name=info.next_name,
        next_rate=info.next_rate,
        next_min_settled=info.next_min_settled,
        tiers=[
            TierBrief(
                name=tier.name,
                min_settled_orders=tier.min_settled_orders,
                require_ace=tier.require_ace,
                fee_rate=tier.fee_rate,
            )
            for tier in info.tiers
        ],
    )


@router.get("/me/income-report", response_model=IncomeReportResponse, summary="我的收入月报")
async def my_income_report(
    current_user: CurrentUser,
    db: DatabaseSession,
    months: int = Query(default=6, ge=1, le=24),
) -> IncomeReportResponse:
    items = await finance_report_service.booster_monthly(db, current_user.id, months)
    return IncomeReportResponse(items=[IncomeMonth(**item) for item in items])


# ── 后台 ──────────────────────────────────────────────────────────────────

admin_router = APIRouter(prefix="/admin/finance", tags=["admin-finance"])
AdminUser = Annotated[User, Depends(get_current_admin)]


def _csv_response(content: str, filename: str) -> Response:
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _parse_day(value: str | None, fallback: date) -> date:
    if not value:
        return fallback
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="日期格式应为 YYYY-MM-DD") from exc


@admin_router.get("/summary", summary="对账汇总（按日 / 按月）")
async def finance_summary(
    db: DatabaseSession,
    _admin: AdminUser,
    start: str | None = Query(default=None, description="开始日期（北京时间）YYYY-MM-DD"),
    end: str | None = Query(default=None, description="结束日期（含）YYYY-MM-DD"),
    granularity: Literal["day", "month"] = "day",
    format: Literal["json", "csv"] = "json",
):
    today = product_local_date(datetime.now(timezone.utc))
    end_day = _parse_day(end, today)
    default_start = end_day - timedelta(days=29) if granularity == "day" else date(end_day.year, 1, 1)
    start_day = _parse_day(start, default_start)
    if start_day > end_day:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="开始日期不能晚于结束日期")
    limit_days = 366 if granularity == "day" else 366 * 3
    if (end_day - start_day).days > limit_days:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="时间范围过大，请缩小后再查")
    report = await finance_report_service.platform_summary(
        db, start=start_day, end=end_day, granularity=granularity
    )
    if format == "csv":
        content = finance_report_service.to_csv(
            report["rows"], finance_report_service.SUMMARY_CSV_HEADERS, report["totals"]
        )
        db.add(AdminAuditLog(actor_id=_admin.id, method="GET", path="/admin/finance/summary",
                             reason=f"导出对账报表 {start_day} 至 {end_day}，共 {len(report['rows'])} 行"))
        return _csv_response(content, f"finance-{granularity}-{start_day}-{end_day}.csv")
    return {
        **report,
        "start": start_day.isoformat(),
        "end": end_day.isoformat(),
        "columns": [{"key": key, "label": label} for key, label in finance_report_service.SUMMARY_CSV_HEADERS],
    }


@admin_router.get("/booster-income", summary="打手收入月报（全部打手）")
async def booster_income(
    db: DatabaseSession,
    _admin: AdminUser,
    month: str | None = Query(default=None, description="北京自然月 YYYY-MM，缺省本月"),
    format: Literal["json", "csv"] = "json",
):
    today = product_local_date(datetime.now(timezone.utc))
    month = month or today.strftime("%Y-%m")
    if format == "csv":
        from app.services import admin_export_service

        result = await admin_export_service.request_export(db, _admin, "BOOSTER_INCOME", {"month": month})
        if isinstance(result, str):
            return _csv_response(result, f"booster-income-{month}.csv")
        return JSONResponse(admin_export_service.job_response(result), status_code=202)
    try:
        rows = await finance_report_service.boosters_for_month(db, month)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "month": month,
        "items": rows,
        "columns": [{"key": key, "label": label} for key, label in finance_report_service.BOOSTER_CSV_HEADERS],
    }


__all__ = ["router", "admin_router", "UserRole"]
