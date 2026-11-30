from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentSessionId, CurrentUser, DatabaseSession
from app.core.config import settings
from app.models.push_subscription import PushSubscription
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
    if not sid or not await get_valid_session(db, sid, current_user.id, lock=True):
        raise HTTPException(401, "登录状态已失效")
    item = await db.scalar(select(PushSubscription).where(
        PushSubscription.endpoint == data.endpoint
    ).with_for_update())
    if item is None:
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
