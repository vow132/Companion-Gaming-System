"""Historical findings are uncertain, bounded, CSV-safe, and database read-only."""

import csv
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from app.models.marketing import InviteReward
from app.models.order import Order, OrderStatus
from app.models.wallet import Wallet, WalletTransaction, WalletTransactionType as T
from scripts.audit_historical_finance import FIELDS, csv_cell, csv_destination, export, fee_finding, finance_findings, parser, start_read_only_snapshot


def _fee_row(rate="10", signed="-60"):
    return {"price": Decimal("100"), "snapshot_fee_rate": Decimal(rate) if rate is not None else None,
            "fee_signed": Decimal(signed), "booster_id": 2, "fee_transaction_id": 12, "order_id": 1,
            "publisher_id": 3, "order_status": "COMPLETED", "observed_at_utc": datetime(2026, 12, 1)}


def test_fee_difference_is_evidence_not_a_guessed_adjustment():
    finding = fee_finding(_fee_row(), {T.ORDER_INCOME: Decimal("40"), T.ORDER_PAYMENT: Decimal("-40")})
    assert finding["issue"] == "POSSIBLE_PARTIAL_AWARD_FEE" and finding["certainty"] == "UNDETERMINED"
    assert finding["observed_fee"] == 60 and finding["snapshot_fee"] == 10
    assert "无法确定" in finding["review_note"] and "禁止" in finding["review_note"]
    assert "refund_amount" not in finding and "adjustment_amount" not in finding
    # An actual historical tier may differ from the order snapshot too.
    tier = fee_finding(_fee_row(signed="-2"), {T.ORDER_INCOME: Decimal("98"), T.ORDER_PAYMENT: Decimal("-98")})
    assert tier["certainty"] == "UNDETERMINED"
    consistent = _fee_row(signed="-10")
    ledger = {T.ORDER_INCOME: Decimal("90"), T.ORDER_PAYMENT: Decimal("-90")}
    assert fee_finding(consistent, ledger) is None
    assert fee_finding(consistent, ledger, include_consistent=True)["issue"] == "AWARD_TYPE_UNDETERMINED"
    assert fee_finding(_fee_row(rate=None, signed="-10"), ledger)["issue"] == "MISSING_OR_INVALID_FEE_SNAPSHOT"


@pytest.mark.parametrize("value", ["=HYPERLINK(\"x\")", "+SUM(A1)", "-2+3", "@SUM(A1)", " \t=cmd()", "\ufeff=cmd()"])
def test_csv_formula_cells_are_escaped(value):
    assert csv_cell(value) == "'" + value


def test_output_is_exclusive_and_cli_has_no_apply_mode(tmp_path):
    output = tmp_path / "report.csv"
    with csv_destination(str(output)) as stream:
        csv.writer(stream).writerow([csv_cell("=formula"), "safe"])
    assert output.read_text(encoding="utf-8-sig").startswith("'=formula,safe")
    with pytest.raises(FileExistsError):
        with csv_destination(str(output)):
            pass
    with pytest.raises(SystemExit):
        parser().parse_args(["--output", "-", "--apply"])


async def _history(db, publisher, booster):
    owner = Wallet(user_id=publisher["user"]["id"], available_balance=Decimal("900"))
    worker = Wallet(user_id=booster["user"]["id"], available_balance=Decimal("40"))
    db.add_all([owner, worker])
    await db.flush()
    order = Order(user_id=publisher["user"]["id"], booster_id=booster["user"]["id"],
                  title="private-password-do-not-export", boss_contact="private-contact-do-not-export",
                  game_password="private-secret-do-not-export", game_name="fixture", price=Decimal("100"),
                  current_rank="A", target_rank="B", status=OrderStatus.COMPLETED, service_fee_rate=Decimal("10"))
    db.add(order)
    await db.flush()
    for kind, amount, wallet, before, after in (
        (T.ORDER_INCOME, Decimal("40"), worker, 0, 40),
        (T.ORDER_PAYMENT, Decimal("-40"), owner, 900, 900),
        (T.SERVICE_FEE_SETTLE, Decimal("-60"), owner, 900, 900),
    ):
        db.add(WalletTransaction(wallet_id=wallet.id, type=kind, amount=amount, order_id=order.id,
                                 booster_id=booster["user"]["id"], balance_before=before, balance_after=after,
                                 remark="private-key-do-not-export", created_at=datetime(2026, 12, 1)))
    db.add(InviteReward(inviter_id=booster["user"]["id"], invitee_id=publisher["user"]["id"], order_id=order.id,
                        coupons_issued=2, coupon_ids=None, created_at=datetime(2026, 12, 1)))
    await db.commit()
    return order.id


async def test_keyset_findings_and_export_do_not_leak_private_fields_or_modify_funds(
    client, registered_user, booster_user, db_session, tmp_path, monkeypatch
):
    oid = await _history(db_session, registered_user, booster_user)
    findings = [row async for row in finance_findings(db_session, page_size=1)]
    assert {row["issue"] for row in findings} == {"POSSIBLE_PARTIAL_AWARD_FEE", "MISSING_INVITE_COUPON_LINK"}
    assert all(row["order_id"] == oid and row["certainty"] == "UNDETERMINED" for row in findings)
    assert [row async for row in finance_findings(db_session, before=datetime(2026, 1, 1))] == []
    from tests.conftest import _test_url
    monkeypatch.setenv("AUDIT_DATABASE_URL", _test_url)
    target = tmp_path / "history.csv"
    args = SimpleNamespace(output=str(target), page_size=1, before=None, order_id=None, include_consistent=False)
    assert await export(args) == 2
    content = target.read_text(encoding="utf-8-sig")
    assert "private-" not in content and "无法确定" in content
    with target.open(encoding="utf-8-sig", newline="") as stream:
        assert list(csv.DictReader(stream).fieldnames) == list(FIELDS)
    await db_session.rollback()
    assert await db_session.scalar(select(func.count(WalletTransaction.id))) == 3
    balances = dict((await db_session.execute(select(Wallet.user_id, Wallet.available_balance))).all())
    assert balances[registered_user["user"]["id"]] == Decimal("900")
    assert balances[booster_user["user"]["id"]] == Decimal("40")


async def test_snapshot_rejects_accidental_database_writes(client):
    from tests.conftest import _engine
    async with _engine.connect() as connection:
        await start_read_only_snapshot(connection)
        with pytest.raises(OperationalError):
            await connection.execute(text("UPDATE wallets SET available_balance=available_balance"))
        await connection.rollback()


async def test_old_unallocated_partial_escrow_is_not_guessed_as_a_fee(
    client, registered_user, booster_user, db_session
):
    oid = await _history(db_session, registered_user, booster_user)
    owner = await db_session.scalar(select(Wallet).where(Wallet.user_id == registered_user["user"]["id"]))
    # A completed old order has paid 40, with 60 still held. Its original
    # award is unknown, so neither a 60 fee nor a 60 refund may be assumed.
    await db_session.execute(text("DELETE FROM wallet_transactions WHERE order_id=:id AND type='SERVICE_FEE_SETTLE'"), {"id": oid})
    db_session.add(WalletTransaction(wallet_id=owner.id, order_id=oid, type=T.ESCROW_HOLD, amount=Decimal("-100"),
                                     balance_before=1000, balance_after=900, created_at=datetime(2026, 12, 1)))
    await db_session.commit()
    findings = [row async for row in finance_findings(db_session, order_id=oid, page_size=1)]
    held = next(row for row in findings if row["issue"] == "UNALLOCATED_ESCROW_UNDETERMINED")
    assert held["observed_escrow"] == Decimal("60") and held["certainty"] == "UNDETERMINED"
    assert held["observed_fee"] == "" and "禁止" in held["review_note"]


async def test_deprecated_repair_apply_stops_before_database_access(monkeypatch, capsys):
    from scripts import repair_service_fee_residue
    async def forbidden_export(_args):
        raise AssertionError("disabled repair must not access the database")
    monkeypatch.setattr(repair_service_fee_residue, "export", forbidden_export)
    assert await repair_service_fee_residue.main(["--apply", "--order-id", "123"]) == 2
    error = capsys.readouterr().err
    assert "已停用" in error and "未连接数据库" in error and "audit_historical_finance" in error


async def test_deprecated_repair_default_delegates_to_read_only_export(monkeypatch):
    from scripts import repair_service_fee_residue
    received = []
    async def record_export(args):
        received.append(args)
        return 0
    monkeypatch.setattr(repair_service_fee_residue, "export", record_export)
    assert await repair_service_fee_residue.main(["--order-id", "123"]) == 0
    assert received[0].order_id == 123 and received[0].output == "-"
