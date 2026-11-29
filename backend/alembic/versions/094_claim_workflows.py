"""Scope arbitration and reviews to a worker, and redact misdirected chat events."""
from alembic import op
import sqlalchemy as sa

revision = "094_claim_workflows"
down_revision = "093_admin_workflows"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("booster_application_version", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("order_claims", sa.Column("dispute_pending", sa.Boolean(), nullable=False, server_default="0"))
    op.add_column("order_claims", sa.Column("dispute_reason", sa.String(500)))
    op.add_column("order_claims", sa.Column("dispute_resolution", sa.String(500)))
    op.create_unique_constraint("uq_reviews_order_pair", "reviews", ["order_id", "reviewer_id", "target_id"])
    op.drop_constraint("uq_reviews_order_reviewer", "reviews", type_="unique")
    # Deliberately outside the ORM and HTTP APIs. Operators with database audit
    # privileges can recover the original evidence, including after a downgrade.
    op.execute("""
        CREATE TABLE IF NOT EXISTS restricted_order_message_audit (
            message_id INT PRIMARY KEY, conversation_id INT NOT NULL, order_id INT NOT NULL,
            original_content TEXT, original_meta_json JSON, original_created_at DATETIME,
            archived_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB
    """)
    op.execute("""
        INSERT INTO restricted_order_message_audit
            (message_id, conversation_id, order_id, original_content, original_meta_json, original_created_at)
        SELECT m.id, c.id, o.id, m.content, m.meta_json, m.created_at
        FROM messages m JOIN conversations c ON c.id=m.conversation_id
        JOIN orders o ON o.id=c.order_id
        LEFT JOIN restricted_order_message_audit saved ON saved.message_id=m.id
        LEFT JOIN order_claims cl ON cl.order_id=o.id
            AND cl.id=CAST(JSON_UNQUOTE(JSON_EXTRACT(m.meta_json, '$.claim_id')) AS UNSIGNED)
        WHERE saved.message_id IS NULL AND m.message_type='SYSTEM'
        AND JSON_UNQUOTE(JSON_EXTRACT(m.meta_json, '$.event')) IN
            ('order_cancel_requested','order_cancel_request_approved','order_cancel_request_rejected',
             'order_delivered','order_assigned','order_accepted','order_disputed','admin_intervened',
             'service_order_created','product_order_created')
        AND NOT COALESCE(c.counterpart_user_id = COALESCE(cl.booster_id,
            CAST(JSON_UNQUOTE(JSON_EXTRACT(m.meta_json,'$.booster_id')) AS UNSIGNED),
            IF(JSON_UNQUOTE(JSON_EXTRACT(m.meta_json,'$.event')) IN ('order_disputed','admin_intervened')
               AND o.max_claims=1 AND (SELECT COUNT(*) FROM order_claims allcl WHERE allcl.order_id=o.id)<=1,
               o.booster_id,NULL)), FALSE)
    """)
    op.execute("""
        UPDATE conversations c JOIN restricted_order_message_audit a ON a.conversation_id=c.id
        SET c.last_message_preview='订单状态已更新'
        WHERE NOT EXISTS (SELECT 1 FROM messages n WHERE n.conversation_id=c.id AND n.id>a.message_id)
    """)
    op.execute("""
        UPDATE messages m JOIN restricted_order_message_audit a ON a.message_id=m.id
        SET m.content='订单状态已更新', m.meta_json=JSON_OBJECT('event','order_status_updated')
    """)
    # Historical secondary workers often have a cached completion count of zero.
    # Restrict recalculation to workers with claim rows; preserve legacy-only users.
    op.execute("""
        CREATE TEMPORARY TABLE credit_094 AS
        SELECT w.uid, SUM(w.done) AS done, SUM(w.disputed) AS disputed,
            ROUND(100*SUM(w.done)/NULLIF(SUM(w.handled),0),2) AS completion,
            FLOOR(AVG(w.response_minutes)) AS response_minutes
        FROM (
            SELECT c.booster_id uid, c.status='SETTLED' done, o.status='DISPUTED' disputed,
                (c.status<>'CLAIMED' OR o.status='DISPUTED') handled,
                TIMESTAMPDIFF(MINUTE,o.created_at,c.created_at) response_minutes
            FROM order_claims c JOIN orders o ON o.id=c.order_id
            UNION ALL
            SELECT o.booster_id, o.status='COMPLETED', o.status='DISPUTED',
                o.status IN ('COMPLETED','DISPUTED','DELIVERED','CANCELLED'),
                TIMESTAMPDIFF(MINUTE,o.created_at,o.locked_at)
            FROM orders o WHERE o.booster_id IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM order_claims c WHERE c.order_id=o.id)
        ) w WHERE EXISTS (SELECT 1 FROM order_claims c WHERE c.booster_id=w.uid)
        GROUP BY w.uid
    """)
    op.execute("""
        UPDATE users u JOIN credit_094 s ON u.id=s.uid
        LEFT JOIN (SELECT target_id, ROUND(AVG(rating),2) AS rating, SUM(rating=5) AS stars
                   FROM reviews GROUP BY target_id) r ON r.target_id=u.id
        SET u.total_completed=s.done, u.total_disputed=s.disputed, u.avg_rating=COALESCE(r.rating,0),
            u.completion_rate=COALESCE(s.completion,0), u.avg_response_minutes=COALESCE(s.response_minutes,0),
            u.credit_score=GREATEST(0,LEAST(100,100+LEAST(s.done*2,40)+3*COALESCE(r.stars,0)
                -5*s.disputed+IF(s.completion>=98 AND s.done>=10,5,0)
                +IF(s.response_minutes BETWEEN 1 AND 5,5,0)+2*FLOOR(LOG2(s.done+1))))
        WHERE u.role IN ('BOOSTER','ADMIN')
    """)
    op.execute("""
        UPDATE users u JOIN credit_094 s ON u.id=s.uid
        SET u.credit_level=CASE WHEN u.credit_score>=90 THEN 'master' WHEN u.credit_score>=80 THEN 'diamond'
            WHEN u.credit_score>=60 THEN 'gold' WHEN u.credit_score>=40 THEN 'silver' ELSE 'bronze' END,
            u.badge_tags=JSON_MERGE_PRESERVE(
                IF(u.avg_response_minutes BETWEEN 1 AND 5,JSON_ARRAY('极速响应'),JSON_ARRAY()),
                IF(u.avg_rating>=4.8 AND s.done>=10,JSON_ARRAY('好评如潮'),JSON_ARRAY()),
                IF(s.completion>=98 AND s.done>=20,JSON_ARRAY('使命必达'),JSON_ARRAY()),
                IF(s.done>=100,JSON_ARRAY('百单老手'),IF(s.done>=50,JSON_ARRAY('经验丰富'),JSON_ARRAY())),
                IF(u.credit_score>=90,JSON_ARRAY('大师认证'),JSON_ARRAY()))
        WHERE u.role IN ('BOOSTER','ADMIN')
    """)
    op.execute("DROP TEMPORARY TABLE credit_094")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM reviews GROUP BY order_id, reviewer_id HAVING COUNT(*)>1 LIMIT 1")):
        raise RuntimeError("已有多人独立评价，降级前须先完成数据归档")
    if op.get_bind().scalar(sa.text("SELECT 1 FROM order_claims WHERE dispute_pending=1 LIMIT 1")):
        raise RuntimeError("还有名额争议待结案，不能降级")
    op.create_unique_constraint("uq_reviews_order_reviewer", "reviews", ["order_id", "reviewer_id"])
    op.drop_constraint("uq_reviews_order_pair", "reviews", type_="unique")
    op.drop_column("users", "booster_application_version")
    for column in ("dispute_resolution", "dispute_reason", "dispute_pending"):
        op.drop_column("order_claims", column)
