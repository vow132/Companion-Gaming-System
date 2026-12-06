"""用户关注达人：幂等增删及公开资料过滤。"""
from fastapi import APIRouter, HTTPException
from sqlalchemy import delete, func, select

from app.api.deps import CurrentUser, DatabaseSession
from app.api.rate_limit import enforce_user_limit
from app.models.favorite_booster import FavoriteBooster
from app.models.user import User, UserRole
from app.services.profile_visibility import public_profile_condition
from app.services.url_signing import sign_urls_in_payload

router = APIRouter(prefix="/users/me/favorite-boosters", tags=["关注达人"])


@router.get("")
async def list_favorites(current_user: CurrentUser, db: DatabaseSession):
    rows = (await db.scalars(select(User).join(FavoriteBooster, FavoriteBooster.booster_id == User.id)
                            .where(FavoriteBooster.user_id == current_user.id, User.role == UserRole.BOOSTER,
                                   public_profile_condition()).order_by(FavoriteBooster.created_at.desc()).limit(100))).all()
    return await sign_urls_in_payload(db, {"items": [{"id": row.id, "username": row.username,
                 "avatar_url": row.avatar_url, "bio": row.bio} for row in rows]}, current_user)


@router.put("/{booster_id}")
async def follow_booster(booster_id: int, current_user: CurrentUser, db: DatabaseSession):
    await enforce_user_limit(current_user.id, "favorites", 30, 60, code="favorites_rate_limited")
    await db.scalar(select(User.id).where(User.id == current_user.id).with_for_update())
    target = await db.scalar(select(User.id).where(User.id == booster_id, User.role == UserRole.BOOSTER,
                                                  public_profile_condition()))
    if target is None:
        raise HTTPException(404, "达人不存在")
    if current_user.id == booster_id:
        raise HTTPException(400, "不能关注自己")
    existing = await db.get(FavoriteBooster, (current_user.id, booster_id))
    if existing is None:
        count = int(await db.scalar(select(func.count()).select_from(FavoriteBooster).where(FavoriteBooster.user_id == current_user.id)) or 0)
        if count >= 100:
            raise HTTPException(400, "最多关注100位达人")
        db.add(FavoriteBooster(user_id=current_user.id, booster_id=booster_id))
        await db.flush()
    return {"favorited": True}


@router.delete("/{booster_id}")
async def unfollow_booster(booster_id: int, current_user: CurrentUser, db: DatabaseSession):
    await db.execute(delete(FavoriteBooster).where(FavoriteBooster.user_id == current_user.id,
                                                   FavoriteBooster.booster_id == booster_id))
    return {"favorited": False}
