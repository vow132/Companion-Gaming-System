"""Archive copies cannot delete live history or include unsettled orders."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select

from app.models.admin_audit import AdminAuditLog
from app.models.archive import ARCHIVES, ArchiveBatch
from app.models.order import Order, OrderStatus
from app.services.history_archive_service import copy_history_batch, months_ago


def test_month_cutoff_handles_leap_day():
    assert months_ago(datetime(2024, 8, 31), 6) == datetime(2024, 2, 29)


async def test_audit_copy_is_bounded_idempotent_verified_and_preserves_source(db_session):
    now = datetime(2026, 12, 21)
    db_session.add_all([AdminAuditLog(actor_id=1, method="POST", path="/admin/example", changes=[{"amount": "50"}],
                                    created_at=datetime(2024, 1, 1)) for _ in range(3)])
    db_session.add(AdminAuditLog(actor_id=1, method="POST", path="/admin/recent", created_at=now))
    await db_session.commit()
    assert await copy_history_batch(db_session, "admin_audit_logs", now=now, batch_size=2) == 2
    await db_session.commit()
    assert await copy_history_batch(db_session, "admin_audit_logs", now=now, batch_size=2) == 1
    await db_session.commit()
    assert await copy_history_batch(db_session, "admin_audit_logs", now=now) == 0
    batches = list((await db_session.scalars(select(ArchiveBatch))).all())
    assert [batch.row_count for batch in batches] == [2, 1]
    assert all(len(batch.sha256) == 64 and batch.verified_at == now for batch in batches)
    assert await db_session.scalar(select(func.count(AdminAuditLog.id))) == 4
    assert await db_session.scalar(select(func.count()).select_from(ARCHIVES["admin_audit_logs"])) == 3


async def test_archive_rollback_removes_copy_and_manifest(db_session):
    db_session.add(AdminAuditLog(actor_id=1, method="GET", path="/admin/example", created_at=datetime(2020, 1, 1)))
    await db_session.commit()
    assert await copy_history_batch(db_session, "admin_audit_logs") == 1
    await db_session.rollback()
    assert await db_session.scalar(select(func.count()).select_from(ARCHIVES["admin_audit_logs"])) == 0
    assert await db_session.scalar(select(func.count(ArchiveBatch.id))) == 0


async def test_only_old_completed_orders_are_copied(db_session, registered_user):
    for status in (OrderStatus.COMPLETED, OrderStatus.LOCKED):
        db_session.add(Order(user_id=registered_user["user"]["id"], game_name="游戏", current_rank="初级", target_rank="高级",
                             title="历史订单", price=Decimal("50"), status=status, completed_at=datetime(2020, 1, 1)))
    await db_session.commit()
    assert await copy_history_batch(db_session, "orders") == 1
    await db_session.commit()
    row = (await db_session.execute(select(ARCHIVES["orders"].c.payload))).scalar_one()
    assert row["status"] == "COMPLETED" and row["price"] == "50.00"
    assert await db_session.scalar(select(func.count(Order.id))) == 2
