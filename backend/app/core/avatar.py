"""A public avatar must be a canonical image produced by the platform uploader."""
import re

_AVATAR = re.compile(r"/uploads/avatars/[0-9]+/[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|webp|gif)")


def public_avatar_url(value) -> str | None:
    return value if isinstance(value, str) and _AVATAR.fullmatch(value) else None


def validate_avatar_write(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    if public_avatar_url(value) is None:
        raise ValueError("请使用平台头像上传接口")
    return value
