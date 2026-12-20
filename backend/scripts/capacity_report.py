"""Read-only database size estimates for the managed backup/archival rollout.

Run ``python -m scripts.capacity_report``. This uses metadata rather than
COUNT(*) on large ledgers. It never creates archive tables or deletes rows.
"""

import asyncio
import json

from sqlalchemy import text

TABLES = ("orders", "order_claims", "wallet_transactions", "messages", "admin_audit_logs")
GIB = 1024**3


async def build_capacity_report(db):
    result = await db.execute(text(
        "SELECT TABLE_NAME AS table_name, TABLE_ROWS AS estimated_rows, "
        "COALESCE(DATA_LENGTH, 0) + COALESCE(INDEX_LENGTH, 0) AS bytes "
        "FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()"
    ))
    rows = result.mappings().all()
    database_bytes = sum(int(row["bytes"] or 0) for row in rows)
    return {
        "database_bytes_estimate": database_bytes,
        "estimates_are_exact": False,
        "backup_recommendation": "managed_snapshot_and_pitr" if database_bytes >= 10 * GIB else "logical_backup_with_restore_drill",
        "tables": [{"name": row["table_name"], "estimated_rows": int(row["estimated_rows"] or 0),
                    "bytes_estimate": int(row["bytes"] or 0)} for row in rows if row["table_name"] in TABLES],
        "archive_policy": {
            "messages_retention_months": 6,
            "admin_audit_retention_months": 12,
            "completed_orders_retention_months": 12,
            "financial_ledger_purge_enabled": False,
            "requires_manifest_and_restore_verification": True,
        },
    }


async def main():
    from app.db.session import async_session_factory, close_db, read_session_factory

    try:
        async with (read_session_factory or async_session_factory)() as db:
            report = await build_capacity_report(db)
            await db.rollback()
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
