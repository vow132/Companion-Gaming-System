"""Chinese ngram discovery documents; JSON tags remain searchable."""

from alembic import op
import sqlalchemy as sa

revision = "114_search_fulltext"
down_revision = "113_availability_quota"
branch_labels = None
depends_on = None

DOCUMENTS = (
    ("orders", "ft_orders_search", "concat_ws(' ', coalesce(game_name, ''), coalesce(description_raw, ''), coalesce(cast(ai_tags as char), ''))"),
    ("booster_services", "ft_services_search", "concat_ws(' ', coalesce(title, ''), coalesce(description, ''), coalesce(cast(tags as char), ''))"),
)


def upgrade():
    for table, index, expression in DOCUMENTS:
        op.add_column(table, sa.Column("search_text", sa.Text(), sa.Computed(expression, persisted=True)))
        op.create_index(index, table, ["search_text"], mysql_prefix="FULLTEXT", mysql_with_parser="ngram")


def downgrade():
    for table, index, _ in reversed(DOCUMENTS):
        op.drop_index(index, table_name=table)
        op.drop_column(table, "search_text")
