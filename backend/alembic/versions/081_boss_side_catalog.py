"""老板端：平台商品目录、打手资料、订单来源

Revision ID: 081_boss_side_catalog
Revises: 080_database_backup
Create Date: 2026-11-29 00:00:00.000000

背景：平台加入老板点单端（见 docs/ROADMAP.md）。注册用户默认是老板（USER），
打手（BOOSTER）需管理员审核或手动升级。老板可以购买平台统一商品（按规格定价），
也可以从打手个人服务卡下单。

纯加法迁移，不改变现有行为：

- 新表 ``product_categories`` / ``products`` / ``product_skus`` / ``booster_products``
- ``users`` 加 ``gender`` / ``booster_level``（默认 NORMAL）/ ``work_status``（默认 AVAILABLE）
- ``orders`` 加 ``order_source``（存量默认 CUSTOM）/ ``product_id`` / ``sku_id`` / ``sku_snapshot``
- ``booster_services`` 加 ``price_unit``（存量默认 HOUR）/ ``cover_url``
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "081_boss_side_catalog"
down_revision: str | None = "080_database_backup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "product_categories",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("icon_url", sa.String(500), nullable=True),
        sa.Column("game_id", sa.Integer(), nullable=True),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="1", nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["game_id"], ["games.id"],
            name="fk_product_categories_game_id_games", ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_product_categories"),
    )
    op.create_index("ix_product_categories_game_id", "product_categories", ["game_id"])
    op.create_index("ix_product_categories_is_active", "product_categories", ["is_active"])

    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("game_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(150), nullable=False),
        sa.Column("subtitle", sa.String(255), nullable=True),
        sa.Column("cover_images", sa.JSON(), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("tags", sa.JSON(), nullable=True),
        sa.Column("sold_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("daily_limit", sa.Integer(), nullable=True),
        sa.Column("is_featured", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="1", nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["category_id"], ["product_categories.id"],
            name="fk_products_category_id_product_categories", ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["game_id"], ["games.id"], name="fk_products_game_id_games", ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_products"),
    )
    op.create_index("ix_products_category_id", "products", ["category_id"])
    op.create_index("ix_products_game_id", "products", ["game_id"])
    op.create_index("ix_products_title", "products", ["title"])
    op.create_index("ix_products_is_featured", "products", ["is_featured"])
    op.create_index("ix_products_is_active", "products", ["is_active"])

    op.create_table(
        "product_skus",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("price", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("required_level", sa.String(20), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="1", nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["product_id"], ["products.id"],
            name="fk_product_skus_product_id_products", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_product_skus"),
    )
    op.create_index("ix_product_skus_product_id", "product_skus", ["product_id"])

    op.create_table(
        "booster_products",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("booster_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["booster_id"], ["users.id"],
            name="fk_booster_products_booster_id_users", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"], ["products.id"],
            name="fk_booster_products_product_id_products", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_booster_products"),
        sa.UniqueConstraint(
            "booster_id", "product_id", name="uq_booster_products_booster_product"
        ),
    )
    op.create_index("ix_booster_products_booster_id", "booster_products", ["booster_id"])
    op.create_index("ix_booster_products_product_id", "booster_products", ["product_id"])

    op.add_column("users", sa.Column("gender", sa.String(10), nullable=True))
    op.add_column(
        "users",
        sa.Column("booster_level", sa.String(20), server_default="NORMAL", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("work_status", sa.String(20), server_default="AVAILABLE", nullable=False),
    )
    op.create_index("ix_users_work_status", "users", ["work_status"])

    op.add_column(
        "orders",
        sa.Column("order_source", sa.String(20), server_default="CUSTOM", nullable=False),
    )
    op.add_column("orders", sa.Column("product_id", sa.Integer(), nullable=True))
    op.add_column("orders", sa.Column("sku_id", sa.Integer(), nullable=True))
    op.add_column("orders", sa.Column("sku_snapshot", sa.JSON(), nullable=True))
    op.create_index("ix_orders_order_source", "orders", ["order_source"])
    op.create_index("ix_orders_product_id", "orders", ["product_id"])
    op.create_foreign_key(
        "fk_orders_product_id_products", "orders", "products",
        ["product_id"], ["id"], ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_orders_sku_id_product_skus", "orders", "product_skus",
        ["sku_id"], ["id"], ondelete="SET NULL",
    )

    op.add_column(
        "booster_services",
        sa.Column("price_unit", sa.String(10), server_default="HOUR", nullable=False),
    )
    op.add_column("booster_services", sa.Column("cover_url", sa.String(500), nullable=True))


def downgrade() -> None:
    op.drop_column("booster_services", "cover_url")
    op.drop_column("booster_services", "price_unit")

    op.drop_constraint("fk_orders_sku_id_product_skus", "orders", type_="foreignkey")
    op.drop_constraint("fk_orders_product_id_products", "orders", type_="foreignkey")
    op.drop_index("ix_orders_product_id", table_name="orders")
    op.drop_index("ix_orders_order_source", table_name="orders")
    op.drop_column("orders", "sku_snapshot")
    op.drop_column("orders", "sku_id")
    op.drop_column("orders", "product_id")
    op.drop_column("orders", "order_source")

    op.drop_index("ix_users_work_status", table_name="users")
    op.drop_column("users", "work_status")
    op.drop_column("users", "booster_level")
    op.drop_column("users", "gender")

    op.drop_table("booster_products")
    op.drop_table("product_skus")
    op.drop_table("products")
    op.drop_table("product_categories")
