"""浏览器直传 COS：预签名 + 落地提交。

背景（2026-11-24）：对象存储上线后只有**下载**走了 COS 直连（7 天签名 URL），
**上传**仍是「浏览器 -> 后端 multipart -> Pillow 校验/压缩 -> COS」的双跳。
用户的初衷是让图片上传不经服务器，双跳意味着上传带宽仍压在服务器上。

直传流程（COS 模式）：
1. 前端 ``POST /uploads/presign``：声明 scope/文件名/类型/大小；
   后端校验权限与数量上限，生成随机 key，返回 PUT 预签名 URL（默认 10 分钟）；
2. 浏览器把（已本地压缩过的）图片直接 PUT 到 COS，服务器零带宽；
3. 前端 ``POST /uploads/commit``：后端 HEAD 对象确认「确实传到了」，
   复核大小/类型后写入业务字段（订单附件 / 交付凭证）。

LOCAL 模式或预签名失败时，前端继续走原有的 multipart 端点，行为完全不变。
预签名绑定 Content-Length；数据库预约限额并由后台持续清理过期暂存。
"""

import re
from pathlib import Path
from uuid import uuid4

import anyio
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import CurrentUser, DatabaseSession
from app.api.endpoints.orders import (
    _attachment_items,
    _delivery_attachment_items,
)
from app.models.direct_upload import DirectUpload, UploadTarget
from app.models.order import Order
from app.models.user import User, UserRole
from app.schemas.order import OrderAttachment, OrderDeliveryAttachment
from app.services import direct_upload_service, storage_service
from app.services.file_service import _validate_and_normalize_image
from app.services.order_attachments import lock_order_for_attachment
from app.services.order_service import get_order_service
from app.services.fund_lock_service import lock_claim_media_users
from app.services.url_signing import sign_urls_in_payload

router = APIRouter(prefix="/uploads", tags=["直传"])

_MAX_IMAGE_BYTES = 10 * 1024 * 1024
_MAX_ATTACHMENTS = 5
_SUFFIX_BY_TYPE = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}
_SCOPE_ORDER_ATTACHMENT = "order_attachment"
_SCOPE_DELIVERY_ATTACHMENT = "delivery_attachment"
_ALLOWED_SCOPES = {_SCOPE_ORDER_ATTACHMENT, _SCOPE_DELIVERY_ATTACHMENT}


class PresignRequest(BaseModel):
    scope: str = Field(description="直传用途：order_attachment / delivery_attachment")
    order_id: int = Field(ge=1, description="订单 ID（两个 scope 都需要）")
    filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=1, max_length=64)
    size: int = Field(ge=1, le=_MAX_IMAGE_BYTES)


class PresignResponse(BaseModel):
    key: str = Field(description="对象 key（相对 /uploads 的路径）")
    upload_url: str = Field(description="PUT 预签名 URL")
    method: str = Field(default="PUT")
    headers: dict[str, str] = Field(default_factory=dict)
    expires_in: int = Field(description="签名有效期（秒）")


class CommitRequest(BaseModel):
    scope: str
    order_id: int = Field(ge=1)
    key: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=1, max_length=64)


_PRESIGN_EXPIRES_SECONDS = 600

# 直传绕过了 PIL 解码，commit 时用魔数确认「确实是图片」。
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_WEBP_RIFF = b"RIFF"


def _looks_like_image(head: bytes, content_type: str) -> bool:
    if content_type == "image/png":
        return head.startswith(_PNG_MAGIC)
    if content_type == "image/jpeg":
        return head.startswith(_JPEG_MAGIC)
    if content_type == "image/webp":
        return head.startswith(_WEBP_RIFF) and head[8:12] == b"WEBP"
    return False


def _normalize_content_type(raw: str) -> str:
    value = (raw or "").split(";")[0].strip().lower()
    if value not in _SUFFIX_BY_TYPE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="仅支持 PNG、JPEG、WebP 图片",
        )
    return value


def _scope_prefix(scope: str) -> str:
    if scope == _SCOPE_ORDER_ATTACHMENT:
        return "orders/"
    if scope == _SCOPE_DELIVERY_ATTACHMENT:
        return "deliveries/"
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST, detail="不支持的直传用途"
    )


def _validate_name(name: str) -> str:
    cleaned = Path(name or "").name
    if not cleaned or len(cleaned) > 255:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="附件文件名无效"
        )
    return cleaned


async def _load_order_for_attachment(
    db, order_service, order_id: int, current_user: User
) -> Order:
    return await lock_order_for_attachment(db, order_id, current_user)


async def _load_claim_for_delivery(db, order_service, order_id: int, current_user: User):
    if current_user.role == UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="管理员不参与交付附件"
        )
    order, claim = await order_service.get_my_claim_for_delivery(order_id, current_user)
    return order, claim


@router.post(
    "/presign",
    response_model=PresignResponse,
    summary="申请图片直传预签名",
    description=(
        "COS 模式返回 PUT 预签名 URL，浏览器直接把图片传到对象存储；"
        "LOCAL 模式返回 409，前端回退到 multipart 上传端点。"
    ),
)
async def presign_upload(
    payload: PresignRequest,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> PresignResponse:
    if payload.scope not in _ALLOWED_SCOPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="不支持的直传用途"
        )
    content_type = _normalize_content_type(payload.content_type)
    _validate_name(payload.filename)
    # accept_order serializes by User -> Order. Acquire the issuer before
    # registering a target (whose upsert itself may lock), then lock Target
    # before any Order/Claim lock: User -> Target -> Order -> Claim.
    await lock_claim_media_users(db, payload.order_id, current_user.id)
    await direct_upload_service.lock_issuer(db, current_user.id)
    config = await storage_service.get_storage_config(db)
    target = None
    if config.mode == "COS":
        target = await direct_upload_service.register_target(db, config)
        await direct_upload_service.lock_target(db, target.id)
    order_service = get_order_service(db)

    if payload.scope == _SCOPE_ORDER_ATTACHMENT:
        order = await _load_order_for_attachment(
            db, order_service, payload.order_id, current_user
        )
        if len(_attachment_items(order)) >= _MAX_ATTACHMENTS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="订单最多上传5张图片"
            )
        attachment_count = len(_attachment_items(order))
    else:
        _order, claim = await _load_claim_for_delivery(
            db, order_service, payload.order_id, current_user
        )
        if len(_delivery_attachment_items(claim.delivery_attachments)) >= _MAX_ATTACHMENTS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="每单最多上传5张交付附件",
            )
        attachment_count = len(_delivery_attachment_items(claim.delivery_attachments))

    key = f"staging/{_scope_prefix(payload.scope)}{payload.order_id}/{current_user.id}/{uuid4().hex}{_SUFFIX_BY_TYPE[content_type]}"
    upload_url = await storage_service.presign_put(
        key, content_type, db, size=payload.size, expires=_PRESIGN_EXPIRES_SECONDS, config=config
    )
    if not upload_url:
        # 当前是本地存储（或 COS 凭据不完整）：直传不可用，前端回退旧路径。
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="当前未启用对象存储直传，请使用普通上传",
        )
    if target is None:
        raise HTTPException(409, "当前未启用对象存储直传，请使用普通上传")
    await direct_upload_service.reserve(
        db, key=key, user_id=current_user.id, order_id=payload.order_id,
        scope=payload.scope, size=payload.size, content_type=content_type,
        target=target, attachment_count=attachment_count,
    )
    return PresignResponse(
        key=key,
        upload_url=upload_url,
        headers={"Content-Type": content_type},
        expires_in=_PRESIGN_EXPIRES_SECONDS,
    )


@router.post(
    "/commit",
    response_model=OrderAttachment | OrderDeliveryAttachment,
    summary="确认直传完成并写入订单",
    description=(
        "浏览器直传成功后调用：后端 HEAD 对象核对真实大小与类型，"
        "再写入订单附件或交付凭证。对象不存在或超限一律 400。"
    ),
)
async def commit_upload(
    payload: CommitRequest,
    current_user: CurrentUser,
    db: DatabaseSession,
) -> OrderAttachment | OrderDeliveryAttachment:
    if payload.scope not in _ALLOWED_SCOPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="不支持的直传用途"
        )
    content_type = _normalize_content_type(payload.content_type)
    name = _validate_name(payload.name)
    prefix = _scope_prefix(payload.scope)
    staging_prefix = f"staging/{prefix}{payload.order_id}/{current_user.id}/"
    suffix = _SUFFIX_BY_TYPE[content_type]
    key = payload.key
    if not re.fullmatch(re.escape(staging_prefix) + r"[0-9a-f]{32}" + re.escape(suffix), key):
        raise HTTPException(400, "直传对象 key 与本次订单、用户或类型不匹配")

    order_service = get_order_service(db)
    # Match issuance's sorted users before Order -> Claim -> DirectUpload;
    # commits do not take Target locks or alter storage lifecycle.
    await lock_claim_media_users(db, payload.order_id, current_user.id)
    if payload.scope == _SCOPE_ORDER_ATTACHMENT:
        owner = await lock_order_for_attachment(db, payload.order_id, current_user)
        field = "attachments"
        model = OrderAttachment
    else:
        _, owner = await _load_claim_for_delivery(db, order_service, payload.order_id, current_user)
        field = "delivery_attachments"
        model = OrderDeliveryAttachment

    final_stem = f"/uploads/{prefix}{payload.order_id}/{Path(key).stem}"
    items = [model.model_validate(item) for item in getattr(owner, field) or []]
    for item in items:
        if item.url.rsplit(".", 1)[0] == final_stem:
            return await sign_urls_in_payload(db, item, current_user)
    if len(items) >= _MAX_ATTACHMENTS:
        raise HTTPException(400, "最多上传5张图片")

    reservation = await db.scalar(select(DirectUpload).where(
        DirectUpload.object_key == key, DirectUpload.user_id == current_user.id,
        DirectUpload.order_id == payload.order_id, DirectUpload.scope == payload.scope,
    ).with_for_update())
    if reservation is None:
        raise HTTPException(400, "直传申请未找到，请重新上传")
    if reservation.expires_at <= direct_upload_service.utcnow():
        raise HTTPException(400, "直传申请已过期，请重新上传")
    if reservation.content_type != content_type:
        raise HTTPException(400, "直传对象类型不匹配")
    target = await db.get(UploadTarget, reservation.target_id)
    config = direct_upload_service.target_config(target)
    # Fail closed after a bucket switch rather than attach a URL which resolves
    # against a different storage backend.
    active_config = await storage_service.get_storage_config(db)
    if (active_config.mode, active_config.bucket, active_config.region) != (config.mode, config.bucket, config.region):
        raise HTTPException(409, "存储配置已变更，请重新上传")
    info = await storage_service.object_info(key, db, config=config)
    if not info:
        raise HTTPException(400, "直传文件未找到")
    size, mime = info
    if not 0 < size <= _MAX_IMAGE_BYTES:
        await storage_service.delete_for_config(key, config)
        raise HTTPException(400, "图片大小不能超过10MB")
    if size != reservation.size:
        await storage_service.delete_for_config(key, config)
        raise HTTPException(400, "直传文件大小与申请不一致")
    if (mime or "").split(";")[0].lower().strip() not in ("", content_type, "application/octet-stream"):
        await storage_service.delete_for_config(key, config)
        raise HTTPException(400, "直传对象类型不匹配")

    # Read a bounded snapshot so reusing the browser's PUT URL can only change
    # the staging object. Only backend-validated bytes reach the immutable key.
    data = await storage_service.read_prefix(key, db, length=reservation.size + 1, config=config)
    if not data or len(data) != reservation.size or not _looks_like_image(data, content_type):
        await storage_service.delete_for_config(key, config)
        raise HTTPException(400, "图片内容无效或超过10MB")
    normalized, suffix, content_type = await anyio.to_thread.run_sync(
        _validate_and_normalize_image, data, content_type, suffix
    )
    url = final_stem + suffix
    await storage_service.save_bytes_for_config(normalized, url.removeprefix("/uploads/"), content_type, config)
    item = model(url=url, name=name, size=len(normalized), content_type=content_type)
    setattr(owner, field, [entry.model_dump() for entry in [*items, item]])
    reservation.committed = True
    await db.flush()
    await storage_service.delete_for_config(key, config)
    return await sign_urls_in_payload(db, item, current_user)
