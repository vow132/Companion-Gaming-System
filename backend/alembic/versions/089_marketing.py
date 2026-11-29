"""营销：优惠券 / 新人首单券 / 邀请返利

Revision ID: 089_marketing
Revises: 088_commission_tiers

- coupon_templates / user_coupons / invite_rewards 三张表；
- orders 加 coupon_id、coupon_discount；users 加 invite_code、invited_by_id；
- wallet_transaction_type_enum 末尾追加 COUPON_SUBSIDY、COUPON_SUBSIDY_REVERSAL
  （平台补贴进托管 / 按比例收回；追加在末尾不重写表数据）。
"""

import sqlalchemy as sa
from alembic import op

revision = "089_marketing"
down_revision = "088_commission_tiers"
branch_labels = None
depends_on = None

_OLD_ENUM_VALUES = (
    "'ORDER_INCOME','ADMIN_ADJUST','WITHDRAWAL_FREEZE',"
    "'WITHDRAWAL_REFUND','WITHDRAWAL_PAID',"
    "'ESCROW_HOLD','ESCROW_RELEASE','ORDER_PAYMENT',"
    "'DEPOSIT_HOLD','DEPOSIT_RELEASE','COMPENSATION_DEDUCT','RECHARGE',"
    "'DEPOSIT_TRANSFER_IN','DEPOSIT_TRANSFER_OUT',"
    "'CANCEL_COMPENSATION_IN','CANCEL_COMPENSATION_DEDUCT',"
    "'AFTERSALE_DEDUCTION','AFTERSALE_REFUND','AFTERSALE_DEPOSIT_DEDUCTION',"
    "'RECHARGE_REVERSAL','SERVICE_FEE_SETTLE'"
)
_NEW_ENUM_VALUES = _OLD_ENUM_VALUES + ",'COUPON_SUBSIDY','COUPON_SUBSIDY_REVERSAL'"


def upgrade() -> None:
    op.create_table(
        "coupon_templates",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("discount_amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("min_order_amount", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("valid_days", sa.Integer(), nullable=False, server_default="7"),
        sa.Column("scope", sa.String(10), nullable=False, server_default="ALL"),
        sa.Column("total_quantity", sa.Integer(), nullable=True),
        sa.Column("issued_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("per_user_limit", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("claimable", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("auto_issue", sa.String(20), nullable=False, server_default="NONE"),
        sa.Column("first_order_only", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "user_coupons",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("template_id", sa.Integer(), sa.ForeignKey("coupon_templates.id", ondelete="SET NULL"), nullable=True),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("discount_amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("min_order_amount", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("scope", sa.String(10), nullable=False, server_default="ALL"),
        sa.Column("first_order_only", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(10), nullable=False, server_default="UNUSED"),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="SET NULL"), nullable=True),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_user_coupons_user_status_expires", "user_coupons", ["user_id", "status", "expires_at"])
    op.create_index("ix_user_coupons_template_id", "user_coupons", ["template_id"])
    op.create_index("ix_user_coupons_order_id", "user_coupons", ["order_id"])
    op.create_table(
        "invite_rewards",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("inviter_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("invitee_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="SET NULL"), nullable=True),
        sa.Column("coupons_issued", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("invitee_id", name="uq_invite_rewards_invitee"),
    )
    op.create_index("ix_invite_rewards_inviter_id", "invite_rewards", ["inviter_id"])

    op.add_column("orders", sa.Column("coupon_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_orders_coupon_id", "orders", "user_coupons", ["coupon_id"], ["id"], ondelete="SET NULL"
    )
    op.add_column(
        "orders", sa.Column("coupon_discount", sa.Numeric(10, 2), nullable=False, server_default="0.00")
    )
    op.add_column("users", sa.Column("invite_code", sa.String(16), nullable=True))
    op.create_unique_constraint("uq_users_invite_code", "users", ["invite_code"])
    op.add_column("users", sa.Column("invited_by_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_users_invited_by_id", "users", "users", ["invited_by_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_users_invited_by_id", "users", ["invited_by_id"])

    op.execute(
        f"ALTER TABLE wallet_transactions MODIFY COLUMN `type` ENUM({_NEW_ENUM_VALUES}) NOT NULL"
    )


def downgrade() -> None:
    # 缩短枚举前把补贴流水改写为语义最接近的既有类型（同样只动冻结余额）
    op.execute(
        "UPDATE wallet_transactions SET type = 'ESCROW_HOLD' WHERE type = 'COUPON_SUBSIDY'"
    )
    op.execute(
        "UPDATE wallet_transactions SET type = 'ESCROW_RELEASE' WHERE type = 'COUPON_SUBSIDY_REVERSAL'"
    )
    op.execute(
        f"ALTER TABLE wallet_transactions MODIFY COLUMN `type` ENUM({_OLD_ENUM_VALUES}) NOT NULL"
    )
    # MySQL：外键依赖的索引不能先删，先删外键
    op.drop_constraint("fk_users_invited_by_id", "users", type_="foreignkey")
    op.drop_index("ix_users_invited_by_id", table_name="users")
    op.drop_column("users", "invited_by_id")
    op.drop_constraint("uq_users_invite_code", "users", type_="unique")
    op.drop_column("users", "invite_code")
    op.drop_column("orders", "coupon_discount")
    op.drop_constraint("fk_orders_coupon_id", "orders", type_="foreignkey")
    op.drop_column("orders", "coupon_id")
    # 这些索引同时支撑外键，单独删会被 MySQL 拒绝；删表会一并删掉
    op.drop_table("invite_rewards")
    op.drop_table("user_coupons")
    op.drop_table("coupon_templates")
