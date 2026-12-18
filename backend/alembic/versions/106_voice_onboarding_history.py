"""Versioned voice moderation and onboarding snapshots; preserve published legacy audio."""
from alembic import op
import sqlalchemy as sa

revision = "106_voice_onboarding_history"
down_revision = "105_booster_profile_audio"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("voice_submissions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.String(20), nullable=False, server_default="PROFILE"),
        sa.Column("application_version", sa.Integer()),
        sa.Column("url", sa.String(500), nullable=False, unique=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("review_note", sa.Text()),
        sa.Column("reviewed_by_admin_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "version"))
    op.create_index("ix_voice_submissions_user_id", "voice_submissions", ["user_id"])
    op.create_index("ix_voice_review_queue", "voice_submissions", ["purpose", "status", "created_at"])
    op.create_table("booster_application_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("proof_url", sa.String(500)),
        sa.Column("voice_submission_id", sa.Integer(), sa.ForeignKey("voice_submissions.id", ondelete="SET NULL")),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("review_note", sa.Text()),
        sa.Column("reviewed_by_admin_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "version"))
    op.create_index("ix_booster_application_history_user_id", "booster_application_history", ["user_id"])
    op.create_index("ix_booster_application_history_queue", "booster_application_history", ["status", "created_at"])
    op.execute("""INSERT INTO voice_submissions (user_id, version, purpose, url, duration_ms, status, created_at)
        SELECT id, 1, 'PROFILE', voice_url, COALESCE(voice_duration_ms, 0), 'APPROVED', created_at
        FROM users WHERE voice_url IS NOT NULL AND voice_url <> ''""")
    op.execute("""INSERT INTO booster_application_history
        (user_id, version, snapshot, proof_url, status, review_note, reviewed_by_admin_id, reviewed_at, created_at)
        SELECT id, booster_application_version,
        JSON_OBJECT('username', username, 'email', email, 'game_name', booster_application_game,
            'current_rank', booster_application_current_rank, 'target_rank', booster_application_target_rank,
            'note', booster_application_note, 'heroes', JSON_ARRAY(), 'rank_tags', JSON_ARRAY()),
        booster_application_proof_url, booster_application_status, review_note, reviewed_by_admin_id, reviewed_at, created_at
        FROM users WHERE booster_application_status <> 'NONE' AND role <> 'ADMIN'""")


def downgrade():
    op.drop_table("booster_application_history")
    op.drop_table("voice_submissions")
