"""单行配置表（id=1）的并发安全「读取或创建」。

原先每个 get_or_create_* 都是「SELECT 不到就 INSERT」：新库首次访问时两个
请求并发，后到的那个撞主键直接失败（现在表现为 409，之前是 503）。这里在
SAVEPOINT 里插入，撞键后用**锁定读**重新取行——REPEATABLE READ 下普通读
仍是事务开始时的快照，看不到对方刚提交的行。
"""

from __future__ import annotations

from typing import Any, TypeVar

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T")


async def get_or_create_singleton(
    db: AsyncSession, model: type[T], defaults: dict[str, Any], pk: int = 1
) -> T:
    row = (await db.execute(select(model).where(model.id == pk))).scalar_one_or_none()
    if row is not None:
        return row
    try:
        async with db.begin_nested():
            row = model(id=pk, **defaults)
            db.add(row)
            await db.flush()
    except IntegrityError:
        return (
            await db.execute(
                select(model)
                .where(model.id == pk)
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
    await db.refresh(row)
    return row
