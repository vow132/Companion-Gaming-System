from datetime import datetime
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator


def browser_push_endpoint(endpoint: str) -> str:
    ref = urlsplit(endpoint)
    host = ref.hostname or ""
    trusted = host in {
        "fcm.googleapis.com",
        "updates.push.services.mozilla.com",
        "web.push.apple.com",
    } or host.endswith((".notify.windows.com", ".push.apple.com"))
    if (
        not trusted
        or ref.scheme != "https"
        or ref.port not in (None, 443)
        or ref.username is not None
        or ref.password is not None
        or ref.fragment
        or not ref.path.strip("/")
        or any(ord(c) <= 32 or c == chr(92) for c in endpoint)
    ):
        raise ValueError("请选择浏览器提供的 HTTPS 推送地址")
    return endpoint


class PushSubscriptionCreate(BaseModel):
    endpoint: str = Field(min_length=1, max_length=512)
    p256dh: str = Field(min_length=1, max_length=500)
    auth: str = Field(min_length=1, max_length=500)
    expiration_time: datetime | None = None

    _check_endpoint = field_validator("endpoint")(browser_push_endpoint)


class PushSubscriptionResponse(BaseModel):
    endpoint: str
    enabled: bool


class PushSubscriptionDelete(BaseModel):
    endpoint: str = Field(min_length=1, max_length=512)
