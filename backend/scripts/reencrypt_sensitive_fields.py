"""用当前主密钥重新加密全部敏感字段（轮换 DATA_ENCRYPTION_KEYS 后执行）。

步骤：
1. 生成新 Fernet 密钥，放到 DATA_ENCRYPTION_KEYS 最前面，旧密钥保留在后面；
2. 重启后端（此时新数据用新密钥加密，旧数据仍可用旧密钥解密）；
3. 执行 ``python -m scripts.reencrypt_sensitive_fields``；
4. 确认完成后，可从 DATA_ENCRYPTION_KEYS 中删除旧密钥。

注意：由 SECRET_KEY 派生的历史密钥始终保留在解密链末尾，所以首次配置
DATA_ENCRYPTION_KEYS 后执行本脚本，也会把老数据迁移到新密钥上。
"""

import asyncio

from sqlalchemy import text

from app.core.security import rotate_ciphertext
from app.db.session import async_session_factory

# (表, 主键, 列)
_TARGETS = (
    ("orders", "id", "game_password"),
    ("site_settings", "id", "cos_secret_id"),
    ("site_settings", "id", "cos_secret_key"),
    ("site_settings", "id", "smtp_password"),
    ("payment_gateways", "id", "secret_key"),
    ("payment_settings", "id", "epay_key"),
)
_BATCH = 1000


async def main() -> None:
    for table, pk, column in _TARGETS:
        changed = 0
        last_id = 0
        while True:
            async with async_session_factory() as session:
                rows = (
                    await session.execute(
                        text(
                            f"SELECT {pk}, {column} FROM {table} "
                            f"WHERE {pk} > :last AND {column} IS NOT NULL "
                            f"ORDER BY {pk} LIMIT {_BATCH}"
                        ),
                        {"last": last_id},
                    )
                ).fetchall()
                if not rows:
                    break
                for row_id, value in rows:
                    rotated = rotate_ciphertext(value)
                    if rotated != value:
                        await session.execute(
                            text(f"UPDATE {table} SET {column} = :v WHERE {pk} = :id"),
                            {"v": rotated, "id": row_id},
                        )
                        changed += 1
                    last_id = row_id
                await session.commit()
        print(f"{table}.{column}: re-encrypted {changed} rows")


async def _run() -> None:
    from app.db.session import engine

    try:
        await main()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_run())
