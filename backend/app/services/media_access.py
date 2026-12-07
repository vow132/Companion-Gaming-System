"""Classify browser-readable objects and authenticate local private media URLs."""
import hashlib
import hmac
import re
import time
from urllib.parse import parse_qs

from app.core.config import settings


_IMAGE_NAME = r"[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|gif|webp)"
_PUBLIC = re.compile(rf"(?:(?:products|site|games)/{_IMAGE_NAME}|avatars/[0-9]+/{_IMAGE_NAME}|sounds/[A-Za-z0-9_-]+\.(?:mp3|wav)|voices/[0-9]+/[A-Za-z0-9_-]+\.(?:mp3|wav))")
_PRIVATE = re.compile(
    rf"(?:(?:orders|deliveries)/(?:[0-9]+/)?{_IMAGE_NAME}|chat/{_IMAGE_NAME}|"
    rf"(?:withdrawals|aftersales)/[0-9]+/{_IMAGE_NAME}|booster-proof-[0-9]+-{_IMAGE_NAME})"
)


def is_public_key(key: str) -> bool:
    return _PUBLIC.fullmatch(key) is not None


def is_private_key(key: str) -> bool:
    return _PRIVATE.fullmatch(key) is not None


def _signature(key: str, expiry: int) -> str:
    message = f"local-media-v2\n{key}\n{expiry}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()


def local_media_url(key: str) -> str:
    if not is_private_key(key):
        raise ValueError("无效的私有媒体路径")
    expiry = (int(time.time()) // 150 + 2) * 150
    return f"/uploads/{key}?expires={expiry}&signature={_signature(key, expiry)}"


def valid_local_signature(key: str, query: bytes) -> bool:
    if not is_private_key(key) or len(query) > 160:
        return False
    try:
        fields = parse_qs(query.decode("ascii"), max_num_fields=2, strict_parsing=True)
        expiry = int(fields["expires"][0])
        signature = fields["signature"][0]
        return expiry > time.time() and hmac.compare_digest(signature, _signature(key, expiry))
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
