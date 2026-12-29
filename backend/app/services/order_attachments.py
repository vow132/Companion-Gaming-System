"""Order attachment ownership for copy, edit and removal."""
import json
import re

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import noload

from app.models.order import ClaimLifecycleStatus, Order, OrderClaim, OrderStatus
from app.schemas.order import OrderAttachment
from app.services.media_access import is_private_key
from app.services import storage_service
from app.services.fund_lock_service import lock_claim_media_order

_ORDER_ATTACHMENT_KEY_RE = re.compile(r"^orders/([0-9]+)/[^/]+$")


async def owned_attachments(db, items, publisher_id: int):
    """Reject ambiguous legacy ownership and reuse canonical metadata."""
    result = []
    for submitted in items or ():
        url = submitted.url
        key = url.removeprefix("/uploads/")
        if not key.startswith("orders/") or not is_private_key(key):
            raise HTTPException(422, "订单附件地址无效")
        attached = func.json_contains(Order.attachments, json.dumps({"url": url}))
        match = _ORDER_ATTACHMENT_KEY_RE.fullmatch(key)
        source_order = None
        if match is not None:
            source_order_id = int(match.group(1))
            origin = await db.scalar(
                select(Order).options(noload("*")).where(Order.id == source_order_id)
            )
            if origin is not None:
                if origin.user_id != publisher_id:
                    raise HTTPException(403, "只能复用本人已上传的订单附件")
                if any(
                    isinstance(i, dict) and i.get("url") == url
                    for i in (origin.attachments or ())
                ):
                    source_order = origin
        if source_order is None:
            source_order = await db.scalar(
                select(Order)
                .options(noload("*"))
                .where(Order.user_id == publisher_id, attached)
                .order_by(Order.id)
                .limit(1)
            )
            if source_order is None:
                raise HTTPException(403, "只能复用本人已上传的订单附件")
            if match is None:
                other_owner = await db.scalar(
                    select(Order.id)
                    .where(Order.user_id != publisher_id, attached)
                    .limit(1)
                )
                if other_owner is not None:
                    raise HTTPException(403, "只能复用本人已上传的订单附件")
        item = next(
            i for i in (source_order.attachments or ())
            if isinstance(i, dict) and i.get("url") == url
        )
        result.append(OrderAttachment.model_validate(item).model_dump())
    return result


async def lock_order_for_attachment(db, order_id: int, user):
    from app.models.user import UserRole
    from app.services.admin_security import admin_role

    order = await lock_claim_media_order(db, order_id, user.id)
    if order is None:
        raise HTTPException(404, "订单不存在")
    if user.role == UserRole.ADMIN and admin_role(user) not in ("SUPER_ADMIN", "OPERATOR"):
        raise HTTPException(403, "当前管理员岗位没有此操作权限")
    if user.role != UserRole.ADMIN and order.user_id != user.id:
        raise HTTPException(403, "无权修改此订单附件")
    if order.status != OrderStatus.PENDING or int(order.claimed_count or 0) > 0:
        raise HTTPException(409, "订单已进入处理阶段，不能修改订单需求附件")
    has_claim = await db.scalar(
        select(OrderClaim.id)
        .where(
            OrderClaim.order_id == order.id,
            OrderClaim.status != ClaimLifecycleStatus.CANCELLED,
        )
        .limit(1)
    )
    if has_claim is not None:
        raise HTTPException(409, "订单已有接单记录，不能修改订单需求附件")
    return order


async def remove_unreferenced_attachment(url: str):
    """Copied orders may still refer to the same immutable object."""
    from app.db.session import async_session_factory

    if not isinstance(url, str):
        return
    key = url.removeprefix("/uploads/")
    if not is_private_key(key) or not key.startswith(("orders/", "deliveries/")):
        return
    columns = [Order.attachments] if key.startswith("orders/") else [
        OrderClaim.delivery_attachments, Order.delivery_attachments
    ]
    async with async_session_factory() as db:
        for column in columns:
            if await db.scalar(select(1).where(func.json_contains(column, json.dumps({"url": url}))).limit(1)):
                return
        await storage_service.delete(key, db)
        await storage_service.delete_local(key)
