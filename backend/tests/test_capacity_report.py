from types import SimpleNamespace
from unittest.mock import AsyncMock

from scripts.capacity_report import GIB, build_capacity_report


async def test_large_database_recommends_snapshots_without_scanning_ledgers():
    rows = [{"table_name": "wallet_transactions", "estimated_rows": 2_000_000, "bytes": 11 * GIB},
            {"table_name": "other_table", "estimated_rows": 0, "bytes": GIB}]
    result = SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: rows))
    db = SimpleNamespace(execute=AsyncMock(return_value=result))
    report = await build_capacity_report(db)
    assert report["database_bytes_estimate"] == 12 * GIB
    assert report["backup_recommendation"] == "managed_snapshot_and_pitr"
    assert report["estimates_are_exact"] is False
    assert [table["name"] for table in report["tables"]] == ["wallet_transactions"]
    assert not report["archive_policy"]["financial_ledger_purge_enabled"]
    statement = str(db.execute.call_args.args[0])
    assert "information_schema.TABLES" in statement and "DATABASE()" in statement
    assert "COUNT(" not in statement and "DELETE" not in statement


async def test_capacity_report_reads_current_schema_metadata(db_session):
    report = await build_capacity_report(db_session)
    assert report["database_bytes_estimate"] >= 0
    assert {table["name"] for table in report["tables"]} == {
        "orders", "order_claims", "wallet_transactions", "messages", "admin_audit_logs",
    }
