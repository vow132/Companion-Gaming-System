from fastapi import APIRouter, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentSessionId, CurrentUser, DatabaseSession
from app.core.config import settings
from app.models.push_subscription import PushSubscription
from app.models.user import User
from app.models.user_session import UserSession
from app.api.rate_limit import enforce_user_limit
from app.schemas.push import PushSubscriptionCreate, PushSubscriptionDelete, PushSubscriptionResponse
from app.services.user_session_service import get_valid_session

router = APIRouter(prefix="/push", tags=["push"])


@router.get("/public-key")
async def public_key():
    return {"public_key": settings.PUSH_VAPID_PUBLIC_KEY}


@router.get("/subscribe", response_model=list[PushSubscriptionResponse])
async def list_subscriptions(current_user: CurrentUser, sid: CurrentSessionId, db: DatabaseSession):
    items = await db.scalars(select(PushSubscription).where(
        PushSubscription.user_id == current_user.id,
        PushSubscription.session_sid == sid,
        PushSubscription.enabled.is_(True),
    ))
    return list(items)


@router.post("/subscribe", response_model=PushSubscriptionResponse)
async def subscribe(data: PushSubscriptionCreate, current_user: CurrentUser, sid: CurrentSessionId, db: DatabaseSession):
    await enforce_user_limit(current_user.id, "push_subscribe", 10, 60, code="push_rate_limited")
    await db.execute(select(User.id).where(User.id == current_user.id).with_for_update())
    if not sid or not await get_valid_session(db, sid, current_user.id, lock=True):
        raise HTTPException(401, "登录状态已失效")
    from datetime import datetime, timezone
    active_session = select(UserSession.sid).where(
        UserSession.sid == PushSubscription.session_sid,
        UserSession.user_id == current_user.id,
        UserSession.revoked_at.is_(None),
        UserSession.expires_at > datetime.now(timezone.utc).replace(tzinfo=None),
    ).correlate(PushSubscription).exists()
    await db.execute(delete(PushSubscription).where(
        PushSubscription.user_id == current_user.id, ~active_session,
    ))
    item = await db.scalar(select(PushSubscription).where(
        PushSubscription.endpoint == data.endpoint
    ).with_for_update())
    if item is None:
        active_ids = list((await db.scalars(select(PushSubscription.id).where(
            PushSubscription.user_id == current_user.id,
        ).with_for_update())).all())
        if len(active_ids) >= 8:
            raise HTTPException(409, "通知订阅已达到8个设备上限，请先移除旧订阅")
        item = PushSubscription(user_id=current_user.id, endpoint=data.endpoint)
        db.add(item)
    elif item.user_id != current_user.id:
        raise HTTPException(409, detail={"code": "push_endpoint_conflict", "message": "请为当前用户重新订阅通知"})
    item.session_sid = sid
    item.p256dh = data.p256dh
    item.auth = data.auth
    item.expiration_time = data.expiration_time
    item.enabled = True
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "推送订阅已变更，请重试") from exc
    return item


@router.delete("/subscribe")
async def unsubscribe(data: PushSubscriptionDelete, current_user: CurrentUser, sid: CurrentSessionId, db: DatabaseSession):
    item = await db.scalar(select(PushSubscription).where(
        PushSubscription.endpoint == data.endpoint,
        PushSubscription.user_id == current_user.id,
        PushSubscription.session_sid == sid,
    ))
    if item:
        await db.delete(item)
    return {"ok": True}
