"""Shared visibility rules for public profiles and discovery surfaces.

No preference row means public, preserving accounts created before preferences.
Order participants and private management use their existing authorization.
"""

from sqlalchemy import and_, or_, select

from app.models.notification import UserPreference
from app.models.user import User, UserRole


def public_profile_condition():
    hidden = (
        select(UserPreference.id)
        .where(
            UserPreference.user_id == User.id,
            UserPreference.profile_visible.is_(False),
        )
        .exists()
    )
    return and_(User.is_active.is_(True), User.profile_hidden.is_(False), ~hidden)


def profile_access_condition(viewer: User | None = None):
    if viewer is not None and viewer.role == UserRole.ADMIN:
        return True
    public = and_(User.role == UserRole.BOOSTER, public_profile_condition())
    return or_(public, User.id == viewer.id) if viewer is not None else public


async def public_profile_ids(db, candidates: list[int]) -> set[int]:
    if not candidates:
        return set()
    return set(
        (
            await db.scalars(
                select(User.id).where(
                    User.id.in_(candidates),
                    public_profile_condition(),
                )
            )
        ).all()
    )
