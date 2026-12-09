"""Serve public upload keys and verify capabilities for private local images."""

from __future__ import annotations

import logging

from starlette.responses import RedirectResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from app.services import storage_service
from app.services.media_access import is_public_key, is_voice_key, valid_local_signature, valid_voice_review_signature

logger = logging.getLogger(__name__)

_UPLOADS_PREFIX = "/uploads/"
_IMMUTABLE_CACHE_HEADERS = {"Cache-Control": "public, max-age=31536000, immutable"}


class UploadsStorageMiddleware:
    """在 StaticFiles 之前接管 /uploads/*，按存储模式回源。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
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
        if is_voice_key(key) and not await self._voice_is_visible(key, scope.get("query_string", b"")):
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
            except Exception:  # noqa: BLE001 - 兜底失败按不存在处理
                payload = None
        except Exception:  # noqa: BLE001 - key 已校验，其余都是存储侧异常
            logger.exception("Unexpected uploads fetch failure: %s", key)
            payload = None

        if payload is None:
            await self.app(scope, receive, send)
            return

        data, content_type = payload
        headers = dict(_IMMUTABLE_CACHE_HEADERS)
        if scope.get("method") == "HEAD":
            # HEAD 只需头部：给出正确长度但不回传正文，避免多传一遍字节。
            headers["Content-Type"] = content_type or "application/octet-stream"
            headers["Content-Length"] = str(len(data))
            response = Response(content=b"", status_code=200, headers=headers)
        else:
            response = Response(
                content=data,
                media_type=content_type or "application/octet-stream",
                headers=headers,
            )
        logger.debug("Served upload from %s: %s (%d bytes)", config.mode, key, len(data))
        await response(scope, receive, send)

    async def _voice_is_visible(self, key: str, query: bytes) -> bool:
        from sqlalchemy import select
        from app.db.session import async_session_factory
        from app.models.user import User, UserRole
        from app.services.profile_visibility import public_profile_condition

        statement = select(User.id).where(User.id == int(key.split("/")[1]), User.voice_url == f"/uploads/{key}")
        if not valid_voice_review_signature(key, query):
            statement = statement.where(User.role == UserRole.BOOSTER, public_profile_condition())
        try:
            async with async_session_factory() as session:
                return await session.scalar(statement) is not None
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
        except Exception:  # noqa: BLE001 - DB 故障时退回 StaticFiles
            logger.warning("Storage config lookup failed for /uploads", exc_info=True)
            return None

    async def _send_simple(
        self, scope: Scope, receive: Receive, send: Send, status_code: int, body: bytes
    ) -> None:
        response = Response(content=body, status_code=status_code, media_type="text/plain")
        await response(scope, receive, send)
