"""Independent financial reviews, customer service templates and private exports."""
from alembic import op
import sqlalchemy as sa

revision = "115_admin_governance"
down_revision = "114_search_fulltext"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("admin_governance_settings",
                    sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
                    sa.Column("review_threshold", sa.Numeric(12, 2), nullable=False),
                    sa.Column("export_threshold", sa.Integer(), nullable=False),
                    sa.Column("reply_timeout_minutes", sa.Integer(), nullable=False),
                    sa.CheckConstraint("id = 1", name="ck_admin_governance_settings_singleton"))
    op.create_table("fund_approvals",
                    sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
                    sa.Column("request_key", sa.String(64), nullable=False),
                    sa.Column("active_key", sa.String(64)),
                    sa.Column("action", sa.String(24), nullable=False),
                    sa.Column("target_id", sa.Integer(), nullable=False),
                    sa.Column("amount", sa.Numeric(12, 2), nullable=False),
                    sa.Column("payload", sa.JSON(), nullable=False),
                    sa.Column("submitted_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
                    sa.Column("status", sa.String(16), nullable=False),
                    sa.Column("review_reason", sa.String(500)),
                    sa.Column("transaction_id", sa.Integer()),
                    sa.Column("created_at", sa.DateTime(), nullable=False),
                    sa.Column("reviewed_at", sa.DateTime()),
                    sa.UniqueConstraint("request_key", name="uq_fund_approvals_request_key"),
                    sa.UniqueConstraint("active_key", name="uq_fund_approvals_active_key"),
                    sa.CheckConstraint("status IN ('PENDING','APPROVED','REJECTED')", name="ck_fund_approvals_valid_status"),
                    sa.CheckConstraint("reviewed_by IS NULL OR reviewed_by <> submitted_by", name="ck_fund_approvals_independent_reviewer"))
    op.create_index("ix_fund_approvals_status_id", "fund_approvals", ["status", "id"])
    op.create_table("admin_export_jobs",
                    sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
                    sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("kind", sa.String(24), nullable=False),
                    sa.Column("filters", sa.JSON(), nullable=False),
                    sa.Column("max_id", sa.Integer(), nullable=False),
                    sa.Column("status", sa.String(16), nullable=False),
                    sa.Column("object_key", sa.String(255)),
                    sa.Column("filename", sa.String(100)),
                    sa.Column("row_count", sa.Integer(), nullable=False),
                    sa.Column("error", sa.String(255)),
                    sa.Column("created_at", sa.DateTime(), nullable=False),
                    sa.Column("started_at", sa.DateTime()),
                    sa.Column("completed_at", sa.DateTime()),
                    sa.Column("expires_at", sa.DateTime()))
    op.create_index("ix_admin_export_jobs_status_id", "admin_export_jobs", ["status", "id"])
    op.create_index("ix_admin_export_jobs_requested_by", "admin_export_jobs", ["requested_by"])
    op.create_table("support_reply_templates",
                    sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
                    sa.Column("title", sa.String(100), nullable=False),
                    sa.Column("content", sa.Text(), nullable=False),
                    sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False))


def downgrade():
    op.drop_table("support_reply_templates")
    op.drop_table("admin_export_jobs")
    op.drop_table("fund_approvals")
    op.drop_table("admin_governance_settings")
