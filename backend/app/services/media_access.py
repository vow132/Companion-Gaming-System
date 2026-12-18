"""Classify browser-readable objects and authenticate local private media URLs."""
import hashlib
import hmac
import re
import time
from urllib.parse import parse_qs, urlsplit

from app.core.config import settings


_IMAGE_NAME = r"[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|gif|webp)"
_VOICE_PATH = r"voices/([0-9]{1,19})/[A-Za-z0-9_-]{1,128}\.(?:mp3|wav)"
_PUBLIC = re.compile(rf"(?:(?:products|site|games)/{_IMAGE_NAME}|avatars/[0-9]+/{_IMAGE_NAME}|sounds/[A-Za-z0-9_-]+\.(?:mp3|wav)|{_VOICE_PATH})")
_VOICE = re.compile(_VOICE_PATH)
_PRIVATE = re.compile(
    rf"(?:(?:orders|deliveries)/(?:[0-9]+/)?{_IMAGE_NAME}|chat/{_IMAGE_NAME}|"
    rf"(?:withdrawals|aftersales)/[0-9]+/{_IMAGE_NAME}|booster-proof-[0-9]+-{_IMAGE_NAME})"
)


def is_public_key(key: str) -> bool:
    return _PUBLIC.fullmatch(key) is not None


def is_voice_key(key: str) -> bool:
    return _VOICE.fullmatch(key) is not None


def voice_key_from_review_url(value: str) -> str | None:
    """Extract an owned voice identity without broadening generic media parsing."""
    if not isinstance(value, str) or len(value) > 2048 or any(char in value for char in ("%", "\\", "#")):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc or not parsed.path.startswith("/uploads/"):
            return None
        key = parsed.path.removeprefix("/uploads/")
        if not is_voice_key(key):
            return None
        if parsed.query:
            fields = parse_qs(parsed.query, strict_parsing=True, max_num_fields=2)
            if set(fields) != {"review_expires", "review_signature"} or any(len(values) != 1 for values in fields.values()):
                return None
            if not re.fullmatch(r"[0-9]{1,12}", fields["review_expires"][0]) or not re.fullmatch(r"[a-f0-9]{64}", fields["review_signature"][0]):
                return None
        return key
    except (ValueError, TypeError):
        return None


def voice_review_url(key: str, *, history: bool = False) -> str:
    """Short-lived, separate profile/history capabilities for authorized viewers."""
    if not is_voice_key(key):
        raise ValueError("无效的语音路径")
    expiry = (int(time.time()) // 150 + 2) * 150
    purpose = "voice-history-v1" if history else "voice-review-v1"
    message = f"{purpose}\n{key}\n{expiry}".encode()
    signature = hmac.new(settings.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()
    return f"/uploads/{key}?review_expires={expiry}&review_signature={signature}"


def valid_voice_review_signature(key: str, query: bytes, *, history: bool = False) -> bool:
    if not is_voice_key(key) or len(query) > 180:
        return False
    try:
        fields = parse_qs(query.decode("ascii"), max_num_fields=2, strict_parsing=True)
        if set(fields) != {"review_expires", "review_signature"} or any(len(values) != 1 for values in fields.values()):
            return False
        signature = fields["review_signature"][0]
        if not re.fullmatch(r"[a-f0-9]{64}", signature):
            return False
        expiry = int(fields["review_expires"][0])
        purpose = "voice-history-v1" if history else "voice-review-v1"
        message = f"{purpose}\n{key}\n{expiry}".encode()
        expected = hmac.new(settings.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()
        return time.time() < expiry <= time.time() + 300 and hmac.compare_digest(signature, expected)
    except (KeyError, TypeError, UnicodeError, ValueError, OverflowError):
        return False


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
