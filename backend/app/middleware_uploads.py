"""Serve public upload keys and verify capabilities for private local images."""

from __future__ import annotations

import logging
import re

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from starlette.requests import HTTPConnection
from starlette.responses import RedirectResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from app.services import storage_service
from app.services.media_access import is_public_key, is_voice_key, valid_local_signature, valid_voice_review_signature

logger = logging.getLogger(__name__)

_UPLOADS_PREFIX = "/uploads/"
_IMMUTABLE_CACHE_HEADERS = {"Cache-Control": "public, max-age=31536000, immutable"}
_VOICE_SESSION_COOKIE = "voice_session"
_VOICE_COOKIE_PATH = "/uploads/voices/"
_VOICE_SESSION_API_PATHS = (
    "/auth/me", "/users/me/voice-review", "/users/me/booster-application",
    "/users/booster-application", "/boosters/", "/admin/moderation/voices",
    "/admin/moderation/applications", "/admin/moderation/boosters", "/storage/resign",
)


def _single_byte_range(value: str, size: int) -> tuple[int, int]:
    """Parse a bounded single byte range, including open ends and suffixes."""
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", value.strip())
    if match is None or size == 0:
        raise ValueError("Invalid or unsatisfiable byte range")
    first, last = match.groups()
    if not first:
        suffix = int(last) if last else 0
        if suffix == 0:
            raise ValueError("Empty suffix range")
        return max(0, size - suffix), size - 1
    start = int(first)
    end = int(last) if last else size - 1
    if start >= size or end < start:
        raise ValueError("Unsatisfiable byte range")
    return start, min(end, size - 1)


class UploadsStorageMiddleware:
    """在 StaticFiles 之前接管 /uploads/*，按存储模式回源。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        # Native audio requests cannot add an Authorization header. An API
        # response establishes only a voice-path cookie; every private audio
        # read still validates the current device session and account in SQL.
        from app.core.config import settings
        if path.startswith(settings.API_V1_PREFIX + "/"):
            connection = HTTPConnection(scope)
            authorization = connection.headers.get("authorization", "")
            scheme, _, token = authorization.partition(" ")
            voice_api = path.removeprefix(settings.API_V1_PREFIX).startswith(_VOICE_SESSION_API_PATHS)
            api_token = token if voice_api and scheme.lower() == "bearer" else None
            original_send = send

            async def send_with_voice_session(message):
                if message.get("type") == "http.response.start" and 200 <= message["status"] < 300:
                    from app.core.security import verify_token
                    response_token = getattr(connection.state, "voice_session_token", None) or api_token
                    payload = verify_token(response_token, token_type="access") if response_token else None
                    if payload and payload.get("sid"):
                        secure = connection.url.scheme == "https" or connection.headers.get("x-forwarded-proto", "").lower() == "https"
                        secure = secure or (not settings.DEBUG and connection.url.hostname not in ("localhost", "127.0.0.1", "::1", "test"))
                        cookie = Response()
                        cookie.set_cookie(_VOICE_SESSION_COOKIE, response_token, max_age=300, httponly=True,
                                          secure=secure, samesite="lax", path=_VOICE_COOKIE_PATH)
                        message = {**message, "headers": [*message.get("headers", []),
                                                          *[(key, value) for key, value in cookie.raw_headers if key == b"set-cookie"]]}
                await original_send(message)

            send = send_with_voice_session
        if not path.startswith(_UPLOADS_PREFIX) or scope.get("method") not in ("GET", "HEAD"):
            await self.app(scope, receive, send)
            return

        original_send = send
        async def safe_send(message):
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers", []))
                headers = [(k, v) for k, v in headers if k.lower() != b"x-content-type-options"]
                headers.append((b"x-content-type-options", b"nosniff"))
                if is_voice_key(path[len(_UPLOADS_PREFIX):]):
                    headers = [(k, v) for k, v in headers if k.lower() != b"cache-control"]
                    headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await original_send(message)
        send = safe_send

        key = path[len(_UPLOADS_PREFIX):]
        if is_voice_key(key) and not await self._voice_is_visible(key, scope):
            await self._send_simple(scope, receive, send, 404, b"Not Found")
            return
        if not is_public_key(key):
            if valid_local_signature(key, scope.get("query_string", b"")):
                await self.app(scope, receive, send)
            else:
                await self._send_simple(scope, receive, send, 404, b"Not Found")
            return

        config = await self._resolve_config()
        if config is None or config.mode != "COS":
            # LOCAL 模式（或配置读取彻底失败）：交给原来的 StaticFiles。
            await self.app(scope, receive, send)
            return

        # 配置了 CDN 域名：直接重定向，服务器不代理字节流。
        if config.cdn_domain and not is_voice_key(key):
            location = f"https://{config.cdn_domain}/{key}"
            response = RedirectResponse(location, status_code=302)
            await response(scope, receive, send)
            return

        try:
            payload = await storage_service.read_bytes_for_config(key, config)
            if payload is None:
                payload = await storage_service.read_local_bytes(key)
        except storage_service.StorageError:
            # COS 侧报错（网络/鉴权）：仍尝试本地兜底，避免老图全部挂掉。
            logger.warning("COS uploads fetch failed, falling back to local: %s", key)
            try:
                payload = await storage_service.read_local_bytes(key)
            except Exception:  # 兜底失败按不存在处理
                payload = None
        except Exception:  # key 已校验，其余都是存储侧异常
            logger.exception("Unexpected uploads fetch failure: %s", key)
            payload = None

        if payload is None:
            await self.app(scope, receive, send)
            return

        data, content_type = payload
        headers = dict(_IMMUTABLE_CACHE_HEADERS)
        headers["Accept-Ranges"] = "bytes"
        headers["Content-Type"] = content_type or "application/octet-stream"
        size = len(data)
        status_code = 200
        request_headers = HTTPConnection(scope).headers
        range_header = request_headers.get("range", "")
        # Range applies to GET. Without a representation validator, If-Range
        # cannot be verified, so return the complete current representation.
        if scope.get("method") == "GET" and range_header.startswith("bytes=") and "if-range" not in request_headers:
            try:
                start, end = _single_byte_range(range_header, size)
            except ValueError:
                status_code = 416
                headers["Content-Range"] = f"bytes */{size}"
                data = b""
            else:
                status_code = 206
                headers["Content-Range"] = f"bytes {start}-{end}/{size}"
                data = data[start:end + 1]
        headers["Content-Length"] = str(size if scope.get("method") == "HEAD" else len(data))
        response = Response(content=b"" if scope.get("method") == "HEAD" else data,
                            status_code=status_code, headers=headers)
        logger.debug("Served upload from %s: %s (%d bytes)", config.mode, key, len(data))
        await response(scope, receive, send)

    async def _voice_is_visible(self, key: str, scope: Scope) -> bool:
        from sqlalchemy import select

        from app.db.session import async_session_factory
        from app.models.user import User, UserRole
        from app.services.profile_visibility import public_profile_condition

        owner_id = int(key.split("/")[1])
        current_voice = select(User.id).where(User.id == owner_id, User.voice_url == f"/uploads/{key}")
        statement = current_voice.where(User.role == UserRole.BOOSTER, public_profile_condition())
        query = scope.get("query_string", b"")
        preview = valid_voice_review_signature(key, query)
        history_preview = valid_voice_review_signature(key, query, history=True)
        try:
            async with async_session_factory() as session:
                if await session.scalar(statement) is not None:
                    return True
                if preview or history_preview:
                    from app.api.deps import get_current_user
                    from app.services.voice_moderation_service import is_voice_moderator
                    connection = HTTPConnection(scope)
                    authorization = connection.headers.get("authorization")
                    if authorization is not None:
                        scheme, _, token = authorization.partition(" ")
                        if scheme.lower() != "bearer" or not token:
                            return False
                    else:
                        token = connection.cookies.get(_VOICE_SESSION_COOKIE)
                    if not token:
                        return False
                    try:
                        viewer = await get_current_user(connection, HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), session)
                    except HTTPException:
                        return False
                    if viewer.id != owner_id and not is_voice_moderator(viewer):
                        return False
                    if preview and await session.scalar(current_voice) is not None:
                        return True
                    from app.models.voice_submission import BoosterApplicationHistory, VoiceSubmission
                    reference = (VoiceSubmission.purpose == "APPLICATION") & VoiceSubmission.id.in_(select(BoosterApplicationHistory.voice_submission_id)) if history_preview else (VoiceSubmission.purpose == "PROFILE") & (VoiceSubmission.status == "PENDING")
                    return await session.scalar(select(VoiceSubmission.id).where(
                        VoiceSubmission.user_id == owner_id, VoiceSubmission.url == f"/uploads/{key}",
                        VoiceSubmission.status != "DELETED",
                        reference,
                    ).limit(1)) is not None
                return False
        except Exception:
            logger.warning("Voice visibility lookup failed", exc_info=True)
            return False

    async def _resolve_config(self) -> storage_service.StorageConfig | None:
        """取当前存储配置：先读进程内短缓存，未命中再开短会话查一次。"""
        cached = storage_service.peek_storage_config()
        if cached is not None:
            return cached

        from app.db.session import async_session_factory

        try:
            async with async_session_factory() as session:
                return await storage_service.get_storage_config(session)
        except Exception:  # DB 故障时退回 StaticFiles
            logger.warning("Storage config lookup failed for /uploads", exc_info=True)
            return None

    async def _send_simple(
        self, scope: Scope, receive: Receive, send: Send, status_code: int, body: bytes
    ) -> None:
        response = Response(content=body, status_code=status_code, media_type="text/plain")
        await response(scope, receive, send)
