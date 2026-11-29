import asyncio
import json
import logging

from requests import Session
from sqlalchemy import select

from app.core.config import settings
from app.models.push_subscription import PushSubscription
from app.schemas.push import browser_push_endpoint

logger = logging.getLogger(__name__)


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


async def send_web_push(db, subscription: PushSubscription, payload: dict) -> bool:
    if not settings.PUSH_ENABLED or not settings.PUSH_VAPID_PUBLIC_KEY or not settings.PUSH_VAPID_PRIVATE_KEY:
        return False
    try:
        keys = {"p256dh": subscription.p256dh, "auth": subscription.auth}
        await asyncio.to_thread(_send, subscription.endpoint, keys, payload)
        return True
    except Exception as exc:
        if getattr(getattr(exc, "response", None), "status_code", None) in (404, 410):
            await db.delete(subscription)
        else:
            logger.debug("Web Push failed", exc_info=True)
        return False


async def push_user_notification(db, user_id: int, payload: dict) -> None:
    result = await db.execute(
        select(PushSubscription).where(PushSubscription.user_id == user_id, PushSubscription.enabled.is_(True))
    )
    for subscription in result.scalars().all():
        await send_web_push(db, subscription, payload)
