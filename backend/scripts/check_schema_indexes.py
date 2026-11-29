"""迁移出来的库是否覆盖了模型声明的全部表与索引（按列前缀判定，忽略名字）。

测试库由模型 create_all 建表，生产库按迁移建表；两者一旦漂移，测试永远发现
不了生产缺索引（曾经缺了 order_claims.status，调度器每 10 分钟全表扫描）。
CI 在 ``alembic upgrade head`` 之后运行本脚本，缺失即失败。
"""

import asyncio
import sys

from sqlalchemy import inspect

import app.models  # noqa: F401  注册全部模型
from app.db.session import engine
from app.models.base import Base


def _collect(sync_conn) -> list[str]:
    insp = inspect(sync_conn)
    problems: list[str] = []
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            problems.append(f"缺少表 {table.name}")
            continue
        covered = {tuple(i["column_names"]) for i in insp.get_indexes(table.name)}
        covered |= {tuple(c["column_names"]) for c in insp.get_unique_constraints(table.name)}
        covered.add(tuple(insp.get_pk_constraint(table.name)["constrained_columns"]))
        covered |= {tuple(fk["constrained_columns"]) for fk in insp.get_foreign_keys(table.name)}
        for index in table.indexes:
            columns = tuple(column.name for column in index.columns)
            if not any(existing[: len(columns)] == columns for existing in covered):
                problems.append(f"{table.name}{columns} 缺少索引（模型声明了 {index.name}）")
    return problems


async def main() -> int:
    async with engine.connect() as conn:
        problems = await conn.run_sync(_collect)
    await engine.dispose()
    for problem in problems:
        print(problem)
    print("schema index check:", "FAILED" if problems else "OK")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
