"""The same half-open UTC+8 recurring schedule drives SQL and acceptance."""
import re
from datetime import UTC, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import and_, case, exists, func, select, text

from app.models.user import User, UserRole
from app.models.deposit import DepositSetting
from app.models.order import ClaimLifecycleStatus, OrderClaim
from app.models.work_availability import WorkAvailabilityPreference

PROFILE_TIMEZONE = timezone(timedelta(hours=8))
_CLOCK = re.compile(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")


def local_now(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    return now.astimezone(PROFILE_TIMEZONE)


def in_regular_hours(hours, now: datetime | None = None) -> bool:
    current = local_now(now)
    weekday, clock = current.weekday(), current.strftime("%H:%M")
    for row in hours if isinstance(hours, list) else []:
        if not isinstance(row, dict):
            continue
        day, start, end = row.get("weekday"), row.get("start"), row.get("end")
        if type(day) is not int or not 0 <= day <= 6 or not isinstance(start, str) or not isinstance(end, str):
            continue
        if not _CLOCK.fullmatch(start) or not _CLOCK.fullmatch(end) or start == end:
            continue
        if start < end and day == weekday and start <= clock < end:
            return True
        if start > end and ((day == weekday and clock >= start) or (day == (weekday - 1) % 7 and clock < end)):
            return True
    return False


def regular_hours_condition(available: bool = True, now: datetime | None = None):
    current = local_now(now)
    sql = """users.id IN (
        SELECT profile_owner.id FROM users AS profile_owner
        JOIN JSON_TABLE(profile_owner.regular_hours, '$[*]' COLUMNS (
            row_json JSON PATH '$' NULL ON EMPTY NULL ON ERROR,
            weekday INTEGER PATH '$.weekday' NULL ON EMPTY NULL ON ERROR,
            start_time VARCHAR(100) PATH '$.start' NULL ON EMPTY NULL ON ERROR,
            end_time VARCHAR(100) PATH '$.end' NULL ON EMPTY NULL ON ERROR
        )) AS profile_hours
        WHERE JSON_TYPE(profile_owner.regular_hours) = 'ARRAY'
          AND JSON_TYPE(JSON_EXTRACT(profile_hours.row_json, '$.weekday')) = 'INTEGER'
          AND profile_hours.weekday BETWEEN 0 AND 6
          AND profile_hours.start_time REGEXP '^(0[0-9]|1[0-9]|2[0-3]):[0-5][0-9]$'
          AND profile_hours.end_time REGEXP '^(0[0-9]|1[0-9]|2[0-3]):[0-5][0-9]$'
          AND ((profile_hours.start_time < profile_hours.end_time
                AND profile_hours.weekday = :availability_weekday
                AND profile_hours.start_time <= :availability_clock AND :availability_clock < profile_hours.end_time)
            OR (profile_hours.start_time > profile_hours.end_time
                AND ((profile_hours.weekday = :availability_weekday AND profile_hours.start_time <= :availability_clock)
                  OR (profile_hours.weekday = :availability_previous_weekday AND :availability_clock < profile_hours.end_time))))
    )"""
    return text(sql if available else "NOT " + sql).bindparams(
        availability_weekday=current.weekday(), availability_previous_weekday=(current.weekday() - 1) % 7,
        availability_clock=current.strftime("%H:%M"))


def effective_status_expression(now: datetime | None = None):
    automatic = exists(select(WorkAvailabilityPreference.user_id).where(
        WorkAvailabilityPreference.user_id == User.id, WorkAvailabilityPreference.auto_enabled.is_(True)))
    quota_auto = exists(select(WorkAvailabilityPreference.user_id).where(
        WorkAvailabilityPreference.user_id == User.id, WorkAvailabilityPreference.auto_busy_at_quota.is_(True)))
    active = select(func.count(OrderClaim.id)).where(
        OrderClaim.booster_id == User.id, OrderClaim.status.in_((ClaimLifecycleStatus.CLAIMED, ClaimLifecycleStatus.DELIVERED)),
        OrderClaim.settled_at.is_(None)).correlate(User).scalar_subquery()
    quota = func.coalesce(select(DepositSetting.global_booster_quota).where(DepositSetting.id == 1).scalar_subquery(), 5)
    base = case(
        (and_(User.is_active.is_(True), User.can_accept.is_(True), User.work_status != "RESTING"),
         case((automatic, case((regular_hours_condition(now=now), "AVAILABLE"), else_="RESTING")),
              else_=User.work_status)), else_="RESTING")
    return case((and_(base != "RESTING", quota_auto, active >= quota), "BUSY"), else_=base)


def effective_state(user: User, auto_enabled: bool, now: datetime | None = None) -> dict:
    current = local_now(now)
    in_hours = in_regular_hours(user.regular_hours, current)
    manual = user.work_status or "AVAILABLE"
    if not user.is_active or not user.can_accept:
        effective, reason = "RESTING", "OPERATOR_RESTRICTED"
    elif manual == "RESTING":
        effective, reason = "RESTING", "MANUAL_RESTING"
    elif auto_enabled:
        effective = "AVAILABLE" if in_hours else "RESTING"
        reason = "IN_SCHEDULE" if in_hours else ("OUTSIDE_SCHEDULE" if user.regular_hours else "NO_SCHEDULE")
    else:
        effective, reason = manual, "MANUAL"
    return {"auto_enabled": auto_enabled, "manual_status": manual, "effective_status": effective,
            "can_accept_now": user.role == UserRole.BOOSTER and effective != "RESTING",
            "reason": reason, "in_regular_hours": in_hours, "regular_hours": user.regular_hours or [],
            "evaluated_at": current.isoformat(), "timezone": "UTC+8"}


async def get_effective_state(db, user: User, *, now: datetime | None = None) -> dict:
    preference = await db.get(WorkAvailabilityPreference, user.id)
    state = effective_state(user, bool(preference and preference.auto_enabled), now)
    auto_busy = bool(preference and preference.auto_busy_at_quota)
    state["auto_busy_at_quota"] = auto_busy
    if auto_busy:
        active = int(await db.scalar(select(func.count(OrderClaim.id)).where(
            OrderClaim.booster_id == user.id, OrderClaim.status.in_((ClaimLifecycleStatus.CLAIMED, ClaimLifecycleStatus.DELIVERED)),
            OrderClaim.settled_at.is_(None))) or 0)
        limit = await db.scalar(select(DepositSetting.global_booster_quota).where(DepositSetting.id == 1))
        limit = int(limit if limit is not None else 5)
        state.update(active_claims=active, quota_limit=limit, remaining_slots=max(0, limit - active))
        if state["effective_status"] != "RESTING" and active >= limit:
            state.update(effective_status="BUSY", can_accept_now=False, reason="QUOTA_FULL")
    return state


async def ensure_accepting_now(db, user: User, *, status_code: int = 403, now: datetime | None = None,
                               restricted_detail: str | None = None) -> None:
    state = await get_effective_state(db, user, now=now)
    if state["can_accept_now"]:
        return
    messages = {"OPERATOR_RESTRICTED": "当前账号已被禁止接单", "MANUAL_RESTING": "当前为手动休息状态，暂不可接单",
                "QUOTA_FULL": "当前进行中订单已达配额上限，请先完成现有订单",
                "NO_SCHEDULE": "自动接单未配置常驻时段，暂不可接单", "OUTSIDE_SCHEDULE": "当前不在常驻时段（UTC+8），暂不可接单"}
    if restricted_detail:
        messages["OPERATOR_RESTRICTED"] = restricted_detail
    raise HTTPException(status_code, messages.get(state["reason"], "当前账号不可接单"))
