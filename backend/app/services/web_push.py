import asyncio
import json
import logging

from requests import Session
from datetime import datetime, timezone

from sqlalchemy import delete, select, update

from app.core.config import settings
from app.models.notification import Notification
from app.models.push_subscription import PushSubscription
from app.models.user import User
from app.models.user_session import UserSession
from app.schemas.push import browser_push_endpoint

logger = logging.getLogger(__name__)
_PUSH_CONCURRENCY = asyncio.Semaphore(16)


class _PushSession(Session):
    def post(self, url, **kwargs):
        return super().post(url, **kwargs, allow_redirects=False)


def _send(endpoint: str, keys: dict, payload: dict) -> None:
    from pywebpush import webpush

    with _PushSession() as session:
        session.trust_env = False
        response = webpush(
            subscription_info={"endpoint": browser_push_endpoint(endpoint), "keys": keys},
            data=json.dumps(payload),
            vapid_private_key=settings.PUSH_VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.PUSH_VAPID_SUBJECT},
            timeout=10,
            requests_session=session,
        )
        if not 200 <= response.status_code < 300:
            raise ValueError("推送服务未接受通知")


async def push_user_notification(user_id: int, payload: dict) -> None:
    if not settings.PUSH_ENABLED or not settings.PUSH_VAPID_PUBLIC_KEY or not settings.PUSH_VAPID_PRIVATE_KEY:
        return
    from app.db.session import async_session_factory

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with async_session_factory() as db:
        claimed = await db.execute(update(Notification).where(
            Notification.id == payload["id"],
            Notification.user_id == user_id,
            Notification.push_claimed_at.is_(None),
        ).values(push_claimed_at=now))
        if not claimed.rowcount:
            return
        await db.commit()
        devices = list((await db.scalars(select(PushSubscription.id).where(
            PushSubscription.user_id == user_id, PushSubscription.enabled.is_(True),
            PushSubscription.session_sid.in_(select(UserSession.sid).where(
                UserSession.user_id == user_id, UserSession.revoked_at.is_(None), UserSession.expires_at > now,
            )),
        ).limit(8))).all())

    async def send_device(device_id):
        async with async_session_factory() as db:
            row = (await db.execute(
                select(PushSubscription.endpoint, PushSubscription.p256dh, PushSubscription.auth, PushSubscription.session_sid)
                .join(UserSession, UserSession.sid == PushSubscription.session_sid)
                .join(User, User.id == UserSession.user_id)
                .where(PushSubscription.id == device_id, PushSubscription.user_id == user_id,
                       PushSubscription.enabled.is_(True), User.id == user_id, User.is_active.is_(True),
                       UserSession.revoked_at.is_(None), UserSession.expires_at > datetime.now(timezone.utc).replace(tzinfo=None))
            )).first()
        if row is None:
            return
        try:
            # 已排队的锁屏通知可能在退出后才到达；详情只在登录后的消息中心展示。
            async with _PUSH_CONCURRENCY:
                await asyncio.to_thread(
                    _send, row.endpoint, {"p256dh": row.p256dh, "auth": row.auth},
                    {"title": "游戏服务平台", "body": "你有一条新通知，打开消息中心查看。", "link": "/notifications"},
                )
        except Exception as exc:
            if getattr(getattr(exc, "response", None), "status_code", None) in (404, 410):
                async with async_session_factory() as db:
                    await db.execute(delete(PushSubscription).where(
                        PushSubscription.id == device_id, PushSubscription.session_sid == row.session_sid,
                    ))
                    await db.commit()
            else:
                logger.debug("Web Push failed", exc_info=True)

    await asyncio.gather(*(send_device(device_id) for device_id in devices))
