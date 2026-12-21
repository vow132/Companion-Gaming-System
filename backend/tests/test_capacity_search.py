"""Replica discovery keeps authentication/signing on primary; filters use indexes."""

from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import event, insert, text
from sqlalchemy.dialects import mysql

from app.api.endpoints import search as search_endpoint
from app.db import session as session_module
from app.models.booster_service import BoosterService
from app.models.game import Game, GameCategory, GamePlatform
from app.models.order import Order, OrderStatus
from tests.conftest import _engine, auth_header


async def test_search_uses_replica_but_signs_on_primary(client, db_session, monkeypatch):
    class Replica:
        def __init__(self):
            self.queries = []
            self.rolled_back = False

        async def execute(self, statement):
            self.queries.append(str(statement.compile(dialect=mysql.dialect())))
            return await db_session.execute(statement)

        async def rollback(self):
            self.rolled_back = True

    replica = Replica()

    @asynccontextmanager
    async def replica_factory():
        yield replica

    signed_with = []

    async def sign(primary, response, viewer):
        signed_with.append(primary)
        return response

    monkeypatch.setattr(session_module, "read_session_factory", replica_factory)
    monkeypatch.setattr(search_endpoint, "sign_urls_in_payload", sign)
    response = await client.get("/search/", params={"q": "中文", "type": "services"})
    assert response.status_code == 200, response.text
    assert len(replica.queries) == 2
    assert all("booster_services" in query for query in replica.queries)
    assert replica.rolled_back
    assert len(signed_with) == 1 and signed_with[0] is not replica


async def test_filtered_order_search_uses_index(client, db_session, registered_user, booster_user):
    game = Game(name="索引验证", category=GameCategory.MOBA, platform=GamePlatform.PC, service_template={})
    db_session.add(game)
    await db_session.flush()
    rows = [
        {"user_id": registered_user["user"]["id"], "game_id": game.id,
         "game_name": game.name, "description_raw": "中文关键词", "price": Decimal("100"),
         "current_rank": "钻石", "target_rank": "王者", "service_type": "陪玩",
         "status": OrderStatus.COMPLETED if index < 1500 else OrderStatus.PENDING}
        for index in range(1520)
    ]
    await db_session.execute(insert(Order.__table__), rows)
    await db_session.commit()
    await db_session.execute(text("ANALYZE TABLE orders"))
    queries = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT") and "orders" in statement and "LIKE" in statement:
            queries.append((statement, parameters))

    event.listen(_engine.sync_engine, "before_cursor_execute", capture)
    try:
        response = await client.get("/search/", headers=auth_header(booster_user), params={
            "q": "中文关键词", "type": "orders", "game_id": game.id,
        })
    finally:
        event.remove(_engine.sync_engine, "before_cursor_execute", capture)
    assert response.status_code == 200, response.text
    assert response.json()["orders"]["total"] == 20
    assert len(queries) == 2
    connection = await db_session.connection()
    for statement, parameters in queries:
        plans = (await connection.exec_driver_sql("EXPLAIN " + statement, parameters)).mappings().all()
        order_plans = [plan for plan in plans if plan["table"] == "orders"]
        assert order_plans and all(plan["type"] != "ALL" for plan in order_plans), plans


async def test_filtered_service_search_uses_index(client, db_session, booster_user):
    game = Game(name="服务索引", category=GameCategory.MOBA, platform=GamePlatform.PC, service_template={})
    db_session.add(game)
    await db_session.flush()
    await db_session.execute(insert(BoosterService.__table__), [
        {"booster_id": booster_user["user"]["id"], "game_id": game.id,
         "title": "中文陪玩", "description": "搜索关键词", "service_type": "陪玩",
         "price_per_hour": Decimal("100"), "is_available": index >= 1500}
        for index in range(1520)
    ])
    await db_session.commit()
    await db_session.execute(text("ANALYZE TABLE booster_services"))
    queries = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT") and "booster_services" in statement and "LIKE" in statement:
            queries.append((statement, parameters))

    event.listen(_engine.sync_engine, "before_cursor_execute", capture)
    try:
        response = await client.get("/search/", params={
            "q": "搜索关键词", "type": "services", "game_id": game.id,
        })
    finally:
        event.remove(_engine.sync_engine, "before_cursor_execute", capture)
    assert response.status_code == 200, response.text
    assert response.json()["services"]["total"] == 20
    assert len(queries) == 2
    connection = await db_session.connection()
    for statement, parameters in queries:
        plans = (await connection.exec_driver_sql("EXPLAIN " + statement, parameters)).mappings().all()
        service_plans = [plan for plan in plans if plan["table"] == "booster_services"]
        assert service_plans and all(plan["type"] != "ALL" for plan in service_plans), plans


async def test_replica_lag_cannot_restore_hidden_service(client, db_session, booster_user, monkeypatch):
    game = Game(name="复制延迟", category=GameCategory.MOBA, platform=GamePlatform.PC, service_template={})
    db_session.add(game)
    await db_session.flush()
    service = BoosterService(booster_id=booster_user["user"]["id"], game_id=game.id,
                             title="刚被隐藏的服务", service_type="陪玩", price_per_hour=Decimal("100"),
                             is_available=True, moderation_hidden=True)
    db_session.add(service)
    await db_session.commit()

    class LaggingReplica:
        async def execute(self, statement):
            return SimpleNamespace(scalar=lambda: 1, scalars=lambda: SimpleNamespace(all=lambda: [service]))

        async def rollback(self):
            pass

    @asynccontextmanager
    async def replica_factory():
        yield LaggingReplica()

    monkeypatch.setattr(session_module, "read_session_factory", replica_factory)
    response = await client.get("/search/", params={"type": "services"})
    assert response.status_code == 200, response.text
    assert response.json()["services"]["items"] == []
    assert response.json()["services"]["total"] == 0
