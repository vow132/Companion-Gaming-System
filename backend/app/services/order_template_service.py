from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order_template import OrderTemplate
from app.models.user import User
from app.schemas.order_template import OrderTemplateCreate, OrderTemplateUpdate

MAX_PAYLOAD_BYTES = 16 * 1024
MAX_TEMPLATES_PER_USER = 50


def _payload(data: dict) -> dict:
    import json
    if len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise ValueError("模板 JSON 大小不能超过 16KB")
    return data


async def list_templates(db: AsyncSession, user_id: int) -> list[OrderTemplate]:
    result = await db.execute(
        select(OrderTemplate)
        .where(OrderTemplate.user_id == user_id)
        .order_by(OrderTemplate.id)
        .limit(MAX_TEMPLATES_PER_USER)
    )
    return list(result.scalars().all())


async def create_template(db: AsyncSession, user_id: int, data: OrderTemplateCreate) -> OrderTemplate:
    await db.scalar(select(User.id).where(User.id == user_id).with_for_update())
    existing_count = int(
        (
            await db.execute(
                select(func.count(OrderTemplate.id)).where(OrderTemplate.user_id == user_id)
            )
        ).scalar()
        or 0
    )
    if existing_count >= MAX_TEMPLATES_PER_USER:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"最多保存 {MAX_TEMPLATES_PER_USER} 个订单模板",
        )
    template = OrderTemplate(user_id=user_id, name=data.name, payload=_payload(data.payload.model_dump(mode="json", exclude_none=True, exclude_unset=True)))
    db.add(template)
    await db.commit()
    await db.refresh(template)
    return template


async def get_template(db: AsyncSession, user_id: int, template_id: int) -> OrderTemplate | None:
    result = await db.execute(select(OrderTemplate).where(OrderTemplate.id == template_id, OrderTemplate.user_id == user_id))
    return result.scalar_one_or_none()


async def update_template(db: AsyncSession, template: OrderTemplate, data: OrderTemplateUpdate) -> OrderTemplate:
    values = data.model_dump(exclude_unset=True)
    if "name" in values:
        template.name = values["name"]
    if "payload" in values and values["payload"] is not None:
        template.payload = _payload(data.payload.model_dump(mode="json"))
    await db.commit()
    await db.refresh(template)
    return template


async def delete_template(db: AsyncSession, template: OrderTemplate) -> None:
    await db.delete(template)
    await db.commit()
