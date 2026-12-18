"""Multi-claim responsibility and bounded scanner locking regressions."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import event

from app.models.order import ClaimLifecycleStatus, Order, OrderClaim, OrderStatus, PaymentStatus
from app.models.order_after_sale import OrderAfterSale
from app.models.order_cancel_request import OrderCancelRequest, OrderCancelRequestStatus
from app.models.risk_alert import RiskAlert
from app.models.user import User, UserRole
from app.models.wallet import Wallet, WalletTransaction, WalletTransactionType
from app.services import operational_alert_service as service
from app.services.operational_alert_service import collect_user_metrics, get_settings, scan_operational_alerts
from app.services.order_service import get_order_service
from tests.conftest import auth_header


async def test_multi_claim_metrics_do_not_blame_unaffected_booster(db_session, admin_user, booster_user):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    publisher = admin_user["user"]["id"]
    normal = booster_user["user"]["id"]
    responsible = User(email="responsible@test.local", username="Responsible", hashed_password="test", role=UserRole.BOOSTER)
    db_session.add(responsible)
    await db_session.flush()
    orders = []
    for status in (OrderStatus.CANCELLED, OrderStatus.DISPUTED):
        order = Order(user_id=publisher, game_name="test", current_rank="one", target_rank="two", price=10, max_claims=2,
                      status=status, payment_status=PaymentStatus.REFUNDED, booster_id=normal,
                      created_at=now - timedelta(days=1))
        db_session.add(order)
        await db_session.flush()
        orders.append(order)
        db_session.add(OrderClaim(order_id=order.id, booster_id=normal, status=ClaimLifecycleStatus.SETTLED))
        claim = OrderClaim(order_id=order.id, booster_id=responsible.id,
                           status=ClaimLifecycleStatus.CANCELLED, dispute_pending=True)
        db_session.add(claim)
        await db_session.flush()
        db_session.add(OrderCancelRequest(order_id=order.id, claim_id=claim.id, requester_id=responsible.id,
                                         recipient_id=publisher, requester_role="BOOSTER", reason="本人取消",
                                         status=OrderCancelRequestStatus.APPROVED))
    db_session.add(OrderAfterSale(order_id=orders[0].id, requester_id=publisher, booster_id=responsible.id,
                                 reason="specific booster", created_at=now - timedelta(hours=1)))
    wallet = Wallet(user_id=responsible.id)
    db_session.add(wallet)
    await db_session.flush()
    db_session.add(WalletTransaction(wallet_id=wallet.id, type=WalletTransactionType.AFTERSALE_REFUND,
                                    amount=Decimal("1"), balance_before=0, balance_after=1,
                                    order_id=orders[0].id, booster_id=responsible.id))
    await db_session.commit()
    rows = await collect_user_metrics(db_session, await get_settings(db_session), now=now)
    unaffected = next(row for row in rows if row["subject_role"] == "BOOSTER" and row["subject_id"] == normal)
    affected = next(row for row in rows if row["subject_role"] == "BOOSTER" and row["subject_id"] == responsible.id)
    assert unaffected["sample_count"] == 2
    assert [unaffected[key] for key in ("cancelled_count", "refunded_count", "dispute_count")] == [0, 0, 0]
    assert [affected[key] for key in ("cancelled_count", "refunded_count", "dispute_count")] == [2, 1, 2]


async def test_real_whole_order_cancel_does_not_blame_unfinished_boosters(db_session, admin_user, booster_user, registered_user):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    publisher = registered_user["user"]["id"]
    normal = booster_user["user"]["id"]
    another = User(email="global-cancel@test.local", username="GlobalCancel", hashed_password="test", role=UserRole.BOOSTER)
    db_session.add(another)
    await db_session.flush()
    order = Order(user_id=publisher, game_name="test", current_rank="one", target_rank="two", price=10,
                  max_claims=2, claimed_count=2, booster_id=normal, status=OrderStatus.LOCKED,
                  created_at=now - timedelta(days=1))
    db_session.add(order)
    await db_session.flush()
    claims = [OrderClaim(order_id=order.id, booster_id=normal),
              OrderClaim(order_id=order.id, booster_id=another.id, status=ClaimLifecycleStatus.DELIVERED,
                         approved_at=now - timedelta(hours=1), approved_payout_amount=10, approved_note="正常履约审核通过")]
    db_session.add_all(claims)
    await db_session.commit()
    await get_order_service(db_session).cancel_order_by_admin(order.id, "老板要求整单取消")
    await db_session.commit()
    assert all(claim.status == ClaimLifecycleStatus.CANCELLED for claim in claims)
    rows = await collect_user_metrics(db_session, await get_settings(db_session), now=now)
    assert next(row for row in rows if row["subject_role"] == "PUBLISHER" and row["subject_id"] == publisher)["cancelled_count"] == 1
    for uid in (normal, another.id):
        metric = next(row for row in rows if row["subject_role"] == "BOOSTER" and row["subject_id"] == uid)
        assert metric["sample_count"] == 1
        assert metric["cancelled_count"] == 0
        assert metric["cancelled_order_ids"] == []


async def test_approved_own_cancel_remains_attributed_after_whole_order_cancel(db_session, admin_user, booster_user, registered_user):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    publisher = await db_session.get(User, registered_user["user"]["id"])
    booster = await db_session.get(User, booster_user["user"]["id"])
    another = User(email="remaining-cancel@test.local", username="RemainingCancel", hashed_password="test", role=UserRole.BOOSTER)
    db_session.add(another)
    await db_session.flush()
    order = Order(user_id=publisher.id, game_name="test", current_rank="one", target_rank="two", price=10,
                  max_claims=2, claimed_count=2, booster_id=booster.id, status=OrderStatus.LOCKED,
                  created_at=now - timedelta(days=1))
    db_session.add(order)
    await db_session.flush()
    claim = OrderClaim(order_id=order.id, booster_id=booster.id)
    db_session.add_all([claim, OrderClaim(order_id=order.id, booster_id=another.id)])
    await db_session.commit()
    orders = get_order_service(db_session)
    proposal = await orders.create_cancel_request(order.id, booster, claim_id=claim.id, reason="本人无法继续履约", compensation_amount=Decimal("0"))
    await orders.decide_cancel_request(order.id, proposal.id, publisher, action="approve")
    await db_session.commit()
    assert proposal.status == OrderCancelRequestStatus.APPROVED and order.status != OrderStatus.CANCELLED
    before = await collect_user_metrics(db_session, await get_settings(db_session), now=now)
    assert next(row for row in before if row["subject_role"] == "BOOSTER" and row["subject_id"] == booster.id)["cancelled_count"] == 1
    await orders.cancel_order_by_admin(order.id, "剩余整单取消")
    await db_session.commit()
    after = await collect_user_metrics(db_session, await get_settings(db_session), now=now)
    assert next(row for row in after if row["subject_role"] == "BOOSTER" and row["subject_id"] == booster.id)["cancelled_count"] == 1
    assert next(row for row in after if row["subject_role"] == "BOOSTER" and row["subject_id"] == another.id)["cancelled_count"] == 0


async def test_real_single_claim_dispute_is_attributed_to_sole_booster(db_session, booster_user, registered_user):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    publisher = await db_session.get(User, registered_user["user"]["id"])
    booster = booster_user["user"]["id"]
    order = Order(user_id=publisher.id, game_name="test", current_rank="one", target_rank="two", price=10,
                  max_claims=1, claimed_count=1, booster_id=booster, status=OrderStatus.LOCKED,
                  created_at=now - timedelta(days=1))
    db_session.add(order)
    await db_session.flush()
    claim = OrderClaim(order_id=order.id, booster_id=booster)
    db_session.add(claim)
    await db_session.commit()
    await get_order_service(db_session).dispute_order(order.id, publisher, reason="单人单履约争议")
    await db_session.commit()
    assert not claim.dispute_pending and order.status == OrderStatus.DISPUTED
    rows = await collect_user_metrics(db_session, await get_settings(db_session), now=now)
    metric = next(row for row in rows if row["subject_role"] == "BOOSTER" and row["subject_id"] == booster)
    assert metric["dispute_count"] == 1 and metric["dispute_order_ids"] == [order.id]


async def test_shrunken_multi_order_does_not_use_single_claim_dispute_fallback(db_session, booster_user, registered_user):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    booster = booster_user["user"]["id"]
    another = User(email="shrunken-order@test.local", username="ShrunkenOrder", hashed_password="test", role=UserRole.BOOSTER)
    db_session.add(another)
    await db_session.flush()
    order = Order(user_id=registered_user["user"]["id"], game_name="test", current_rank="one", target_rank="two", price=10,
                  max_claims=1, claimed_count=1, booster_id=booster, status=OrderStatus.DISPUTED,
                  created_at=now - timedelta(days=1))
    db_session.add(order)
    await db_session.flush()
    db_session.add_all([OrderClaim(order_id=order.id, booster_id=booster),
                        OrderClaim(order_id=order.id, booster_id=another.id, status=ClaimLifecycleStatus.CANCELLED)])
    await db_session.commit()
    rows = await collect_user_metrics(db_session, await get_settings(db_session), now=now)
    for row in rows:
        if row["subject_role"] == "BOOSTER":
            assert row["dispute_count"] == 0


async def test_stale_parent_booster_is_not_a_legacy_subject_when_any_claim_exists(db_session, booster_user, registered_user):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    stale_booster = booster_user["user"]["id"]
    actual = User(email="actual-claim@test.local", username="ActualClaim", hashed_password="test", role=UserRole.BOOSTER)
    db_session.add(actual)
    await db_session.flush()
    order = Order(user_id=registered_user["user"]["id"], game_name="test", current_rank="one", target_rank="two", price=10,
                  max_claims=1, claimed_count=1, booster_id=stale_booster, status=OrderStatus.DISPUTED,
                  payment_status=PaymentStatus.REFUNDED, created_at=now - timedelta(days=1))
    db_session.add(order)
    await db_session.flush()
    db_session.add(OrderClaim(order_id=order.id, booster_id=actual.id))
    await db_session.commit()
    rows = await collect_user_metrics(db_session, await get_settings(db_session), now=now)
    assert not any(row["subject_role"] == "BOOSTER" and row["subject_id"] == stale_booster for row in rows)


async def test_real_single_claim_cancel_decision_retains_own_cancellation_without_proposal(db_session, admin_user, booster_user, registered_user):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    publisher = await db_session.get(User, registered_user["user"]["id"])
    admin = await db_session.get(User, admin_user["user"]["id"])
    booster = booster_user["user"]["id"]
    order = Order(user_id=publisher.id, game_name="test", current_rank="one", target_rank="two", price=10,
                  max_claims=1, claimed_count=1, booster_id=booster, status=OrderStatus.LOCKED,
                  created_at=now - timedelta(days=1))
    db_session.add(order)
    await db_session.flush()
    claim = OrderClaim(order_id=order.id, booster_id=booster)
    db_session.add(claim)
    await db_session.commit()
    orders = get_order_service(db_session)
    await orders.claim_dispute(order.id, claim.id, publisher, reason="申请单名额介入")
    await orders.claim_dispute(order.id, claim.id, admin, reason="该达人不能继续履约", resolution="cancel")
    await db_session.commit()
    assert order.status == OrderStatus.CANCELLED and claim.approved_note and claim.approved_at is None
    rows = await collect_user_metrics(db_session, await get_settings(db_session), now=now)
    metric = next(row for row in rows if row["subject_role"] == "BOOSTER" and row["subject_id"] == booster)
    assert metric["cancelled_count"] == 1 and metric["cancelled_order_ids"] == [order.id]


async def test_scan_only_locks_active_or_matched_alerts_and_aggregates_sql(db_session, admin_user):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    db_session.add(RiskAlert(dedup_key="USER_RISK:BOOSTER:999", kind="USER_RISK", subject_id=999,
                            subject_role="BOOSTER", title="historical", status="RECOVERED", is_active=False,
                            episode=1, snapshot={}, first_triggered_at=now, last_triggered_at=now))
    db_session.add(Order(user_id=admin_user["user"]["id"], game_name="test", current_rank="one", target_rank="two", price=10,
                         created_at=now - timedelta(minutes=11)))
    await db_session.commit()
    queries = []
    engine = db_session.bind.sync_engine
    def capture(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement.lower())
    event.listen(engine, "before_cursor_execute", capture)
    try:
        await scan_operational_alerts(db_session, now=now)
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    lock_queries = [sql for sql in queries if "from risk_alerts" in sql and "for update" in sql]
    assert lock_queries and all("where" in sql for sql in lock_queries)
    assert any("group by" in sql and "order_claims" in sql for sql in queries)
    metric_index = next(index for index, sql in enumerate(queries) if "group by" in sql and "order_claims" in sql)
    settings_lock_index = next(index for index, sql in enumerate(queries) if "operational_settings" in sql and "for update" in sql)
    assert metric_index < settings_lock_index


async def test_metrics_pagination_reuses_snapshot_and_threshold_edit_refreshes(client, db_session, admin_user, booster_user, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "AGGREGATE_CACHE_SECONDS", 30)
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    for user in (admin_user, booster_user):
        db_session.add(Order(user_id=user["user"]["id"], game_name="test", current_rank="one", target_rank="two", price=10,
                             created_at=now - timedelta(days=1)))
    await db_session.commit()
    original = service.collect_user_metrics
    calls = 0

    async def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return await original(*args, **kwargs)

    monkeypatch.setattr(service, "collect_user_metrics", counted)
    headers = auth_header(admin_user)
    first = await client.get("/admin/operational-alerts/metrics", params={"page": 1, "page_size": 1}, headers=headers)
    second = await client.get("/admin/operational-alerts/metrics", params={"page": 2, "page_size": 1}, headers=headers)
    assert first.status_code == second.status_code == 200
    assert first.json()["total"] == second.json()["total"] == 2
    assert first.json()["items"][0]["subject_id"] != second.json()["items"][0]["subject_id"]
    assert calls == 1
    row = await get_settings(db_session)
    row.minimum_sample = 1
    await db_session.commit()
    assert (await client.get("/admin/operational-alerts/metrics", headers=headers)).status_code == 200
    assert calls == 2


async def test_scan_skips_stale_thresholds_without_recovering_alerts(db_session, admin_user, monkeypatch):
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    await get_settings(db_session)
    db_session.add(RiskAlert(dedup_key="USER_RISK:BOOSTER:999", kind="USER_RISK", subject_id=999,
                            subject_role="BOOSTER", title="active", status="OPEN", is_active=True,
                            episode=1, snapshot={}, first_triggered_at=now, last_triggered_at=now))
    await db_session.commit()
    original = service.collect_user_metrics

    async def threshold_changed(*args, **kwargs):
        result = await original(*args, **kwargs)
        row = await get_settings(db_session)
        row.minimum_sample += 1
        await db_session.flush()
        return result

    monkeypatch.setattr(service, "collect_user_metrics", threshold_changed)
    result = await scan_operational_alerts(db_session, now=now)
    assert result["skipped"] == "SETTINGS_CHANGED"
    assert result["recovered"] == 0
