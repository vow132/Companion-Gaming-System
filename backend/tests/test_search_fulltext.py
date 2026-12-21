"""Real MySQL ngram recall for Chinese descriptions and JSON tags."""

from decimal import Decimal

from sqlalchemy import event
from sqlalchemy.dialects import mysql

from app.models.booster_service import BoosterService
from app.models.game import Game, GameCategory, GamePlatform
from app.services.search_query import fulltext_candidates
from tests.conftest import _engine


async def test_ngram_search_uses_fulltext_and_keeps_tag_recall(client, db_session, booster_user):
    game = Game(name="检索游戏", category=GameCategory.MOBA, platform=GamePlatform.PC, service_template={})
    db_session.add(game)
    await db_session.flush()
    db_session.add_all([
        BoosterService(booster_id=booster_user["user"]["id"], game_id=game.id, title="专业陪玩", service_type="陪玩",
                       price_per_hour=Decimal("50"), tags=["快速上分"]),
        BoosterService(booster_id=booster_user["user"]["id"], game_id=game.id, title="普通陪玩", service_type="陪玩",
                       price_per_hour=Decimal("30"), description="休闲聊天"),
    ])
    await db_session.commit()
    queries = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        if "MATCH" in statement:
            queries.append((statement, parameters))

    event.listen(_engine.sync_engine, "before_cursor_execute", capture)
    try:
        response = await client.get("/search/", params={"type": "services", "q": "快速"})
    finally:
        event.remove(_engine.sync_engine, "before_cursor_execute", capture)
    assert response.status_code == 200, response.text
    assert response.json()["services"]["total"] == 1
    assert response.json()["services"]["items"][0]["title"] == "专业陪玩"
    assert len(queries) == 2
    connection = await db_session.connection()
    for statement, parameters in queries:
        plan = (await connection.exec_driver_sql("EXPLAIN " + statement, parameters)).mappings().all()
        assert any(row["type"] == "fulltext" for row in plan), plan


def test_short_and_structured_keywords_retain_indexed_like_fallback():
    assert fulltext_candidates(BoosterService.search_text, "王", filtered=False) is None
    assert fulltext_candidates(BoosterService.search_text, "王者", filtered=True) is None
    for keyword in ("AI", "in", "AI 陪玩"):
        assert fulltext_candidates(BoosterService.search_text, keyword, filtered=False) is None
    expression = fulltext_candidates(BoosterService.search_text, "快速 +上分 -作弊", filtered=False)
    assert list(expression.compile(dialect=mysql.dialect()).params.values()) == ['"快速 上分 作弊"']
