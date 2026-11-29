"""支付商户密钥落库加密

payment_gateways.secret_key 与 payment_settings.epay_key 之前是明文：数据库
备份或只读账号泄露时，攻击者可直接伪造支付回调给钱包入账。列放宽到 512
（Fernet 密文比明文长）并把现有明文加密；模型层用 EncryptedString 透明加解密。

Revision ID: 083_encrypt_payment_secrets
Revises: 082_scale_indexes
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "083_encrypt_payment_secrets"
down_revision: str | None = "082_scale_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = (
    ("payment_gateways", "secret_key", False),
    ("payment_settings", "epay_key", True),
)


def _transform(encrypting: bool) -> None:
    from app.core.security import decrypt_text, encrypt_text

    bind = op.get_bind()
    for table, column, _nullable in _COLUMNS:
        rows = bind.execute(sa.text(f"SELECT id, {column} FROM {table}")).fetchall()
        for row_id, value in rows:
            if value is None or not str(value).strip():
                continue
            plain = decrypt_text(value)
            if encrypting:
                if plain is not None:
                    continue  # 已加密
                new_value = encrypt_text(value)
            else:
                if plain is None:
                    continue  # 本来就是明文
                new_value = plain
            bind.execute(
                sa.text(f"UPDATE {table} SET {column} = :v WHERE id = :id"),
                {"v": new_value, "id": row_id},
            )


def upgrade() -> None:
    for table, column, nullable in _COLUMNS:
        op.alter_column(
            table,
            column,
            existing_type=sa.String(255),
            type_=sa.String(512),
            existing_nullable=nullable,
        )
    _transform(encrypting=True)


def downgrade() -> None:
    _transform(encrypting=False)
    for table, column, nullable in _COLUMNS:
        op.alter_column(
            table,
            column,
            existing_type=sa.String(512),
            type_=sa.String(255),
            existing_nullable=nullable,
        )
