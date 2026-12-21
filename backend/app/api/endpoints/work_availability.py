"""Booster-owned availability settings; no scheduler rewrites manual status."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from app.api.deps import DatabaseSession, ReadDatabaseSession, get_current_booster
from app.models.user import User
from app.models.work_availability import WorkAvailabilityPreference
from app.schemas.booster_profile import ProfilePreferences, RegularHours
from app.services.work_availability_service import get_effective_state

router = APIRouter(prefix="/work-availability", tags=["work-availability"])


class AvailabilityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auto_enabled: bool | None = None
    auto_busy_at_quota: bool | None = None
    manual_status: Literal["AVAILABLE", "BUSY", "RESTING"] | None = None
    regular_hours: list[RegularHours] | None = Field(default=None, max_length=14)

    @field_validator("regular_hours", mode="before")
    @classmethod
    def hours_list(cls, value):
        return ProfilePreferences.empty_hours(value)

    @field_validator("regular_hours")
    @classmethod
    def disjoint_hours(cls, value):
        return ProfilePreferences.disjoint_hours(value)


@router.get("")
async def get_availability(db: DatabaseSession, user: Annotated[User, Depends(get_current_booster)]):
    return await get_effective_state(db, user)


@router.put("")
async def update_availability(payload: AvailabilityUpdate, db: DatabaseSession,
                              user: Annotated[User, Depends(get_current_booster)]):
    # Same lock order as acceptance: user before preference/order.
    user = await db.scalar(select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True))
    row = await db.get(WorkAvailabilityPreference, user.id)
    if row is None:
        row = WorkAvailabilityPreference(user_id=user.id, auto_enabled=False)
        db.add(row)
    if payload.auto_enabled is not None:
        row.auto_enabled = payload.auto_enabled
    if payload.auto_busy_at_quota is not None:
        row.auto_busy_at_quota = payload.auto_busy_at_quota
    if payload.manual_status is not None:
        user.work_status = payload.manual_status
    if "regular_hours" in payload.model_fields_set:
        user.regular_hours = [slot.model_dump() for slot in payload.regular_hours or []]
    await db.flush()
    return await get_effective_state(db, user)


@router.get("/analytics")
async def get_my_analytics(db: ReadDatabaseSession, user: Annotated[User, Depends(get_current_booster)],
                           period: Literal["7d", "30d", "month"] = "7d"):
    from app.services.booster_analytics_service import my_analytics

    return await my_analytics(db, user.id, period)
