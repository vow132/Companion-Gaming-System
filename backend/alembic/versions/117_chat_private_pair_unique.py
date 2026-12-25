"""PRIVATE 会话双用户唯一索引兜底并发建联。

新增 conversations.private_user_low_id/high_id（排序后的双方，ORDER 行为
NULL），回填存量 PRIVATE 会话后建唯一约束 uq_conversations_private_pair。

存量处理：只回填「恰好 2 名非管理员参与者」的 PRIVATE 会话（管理员被
邀请加入的不影响原始双方判定）；若同一对用户历史上已有多个 PRIVATE
会话（用户行锁串行化下本不应发生），仅给 id 最大的一条回填——与
ChatService._find_existing_conversation 取最新一条的口径一致，其余保留
NULL 不删数据、不阻断建索引。
"""

from alembic import op
import sqlalchemy as sa

revision = "117_chat_private_pair_unique"
down_revision = "116_history_archives"
branch_labels = None
depends_on = None

_PAIR_SUBQUERY = """
    SELECT p.conversation_id AS conversation_id,
           MIN(p.user_id) AS lo, MAX(p.user_id) AS hi
    FROM conversation_participants p
    JOIN users u ON u.id = p.user_id AND u.role <> 'ADMIN'
    GROUP BY p.conversation_id
    HAVING COUNT(*) = 2
"""


_ALL_PAIR_SUBQUERY = """
    SELECT p.conversation_id AS conversation_id,
           MIN(p.user_id) AS lo, MAX(p.user_id) AS hi
    FROM conversation_participants p
    GROUP BY p.conversation_id
    HAVING COUNT(*) = 2
"""


def upgrade():
    op.add_column("conversations", sa.Column("private_user_low_id", sa.Integer(), nullable=True))
    op.add_column("conversations", sa.Column("private_user_high_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_conversations_private_user_low", "conversations", "users",
        ["private_user_low_id"], ["id"], ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_conversations_private_user_high", "conversations", "users",
        ["private_user_high_id"], ["id"], ondelete="SET NULL",
    )
    op.execute(f"""
        UPDATE conversations c
        JOIN ({_PAIR_SUBQUERY}) pair ON pair.conversation_id = c.id
        JOIN (
            SELECT MAX(c2.id) AS keep_id, pair2.lo AS lo, pair2.hi AS hi
            FROM conversations c2
            JOIN ({_PAIR_SUBQUERY}) pair2 ON pair2.conversation_id = c2.id
            WHERE c2.type = 'PRIVATE'
            GROUP BY pair2.lo, pair2.hi
        ) keep ON keep.keep_id = c.id
        SET c.private_user_low_id = pair.lo,
            c.private_user_high_id = pair.hi
        WHERE c.type = 'PRIVATE'
    """)
    # 第二遍回填历史「恰好 2 名参与者且含管理员」的 PRIVATE 会话，
    # 排除第一遍已占用 pair 键的组合，避免唯一约束冲突。
    op.execute(f"""
        UPDATE conversations c
        JOIN ({_ALL_PAIR_SUBQUERY}) pair ON pair.conversation_id = c.id
        JOIN (
            SELECT MAX(c2.id) AS keep_id, pair2.lo AS lo, pair2.hi AS hi
            FROM conversations c2
            JOIN ({_ALL_PAIR_SUBQUERY}) pair2 ON pair2.conversation_id = c2.id
            WHERE c2.type = 'PRIVATE' AND c2.private_user_low_id IS NULL
            GROUP BY pair2.lo, pair2.hi
        ) keep ON keep.keep_id = c.id
        LEFT JOIN (
            SELECT private_user_low_id AS lo, private_user_high_id AS hi
            FROM conversations
            WHERE private_user_low_id IS NOT NULL AND private_user_high_id IS NOT NULL
        ) used ON used.lo = pair.lo AND used.hi = pair.hi
        SET c.private_user_low_id = pair.lo,
            c.private_user_high_id = pair.hi
        WHERE c.type = 'PRIVATE'
          AND c.private_user_low_id IS NULL
          AND used.lo IS NULL
    """)
    op.create_unique_constraint(
        "uq_conversations_private_pair", "conversations",
        ["private_user_low_id", "private_user_high_id"],
    )


def downgrade():
    op.drop_constraint("uq_conversations_private_pair", "conversations", type_="unique")
    op.drop_constraint("fk_conversations_private_user_high", "conversations", type_="foreignkey")
    op.drop_constraint("fk_conversations_private_user_low", "conversations", type_="foreignkey")
    op.drop_column("conversations", "private_user_high_id")
    op.drop_column("conversations", "private_user_low_id")
