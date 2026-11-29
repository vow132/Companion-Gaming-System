"""Order attachment ownership for copy, edit and removal."""
import json

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.models.order import Order
from app.schemas.order import OrderAttachment
from app.services.media_access import is_private_key
from app.services import storage_service


async def owned_attachments(db, items, publisher_id: int):
    """Use canonical stored metadata and the earliest order as provenance for legacy files."""
    result = []
    for submitted in items or ():
        url = submitted.url
        key = url.removeprefix("/uploads/")
        if not key.startswith("orders/") or not is_private_key(key):
            raise HTTPException(422, "订单附件地址无效")
        source = await db.scalar(select(Order).where(
            func.json_contains(Order.attachments, json.dumps({"url": url}))
        ).order_by(Order.id).limit(1).with_for_update().execution_options(populate_existing=True))
        if source is None or source.user_id != publisher_id:
            raise HTTPException(403, "只能复用本人已上传的订单附件")
        item = next(i for i in source.attachments if isinstance(i, dict) and i.get("url") == url)
        result.append(OrderAttachment.model_validate(item).model_dump())
    return result


async def lock_order_for_attachment(db, order_id: int, user):
    from app.models.user import UserRole

    order = await db.scalar(select(Order).options(selectinload(Order.user), selectinload(Order.booster)).where(Order.id == order_id).with_for_update()
                            .execution_options(populate_existing=True))
    if order is None:
        raise HTTPException(404, "订单不存在")
    if user.role != UserRole.ADMIN and order.user_id != user.id:
        raise HTTPException(403, "无权修改此订单附件")
    return order


async def remove_unreferenced_attachment(url: str):
    """Copied orders may still refer to the same immutable object."""
    from app.db.session import async_session_factory

    key = url.removeprefix("/uploads/")
    if not key.startswith("orders/") or not is_private_key(key):
        return
    async with async_session_factory() as db:
        remaining = await db.scalar(select(Order.id).where(
            func.json_contains(Order.attachments, json.dumps({"url": url}))
        ).limit(1))
        if remaining is None:
            await storage_service.delete(key, db)
            await storage_service.delete_local(key)
