"""Capacity estimates include scheduler pools and separate replica servers."""

from app.core.config import settings
from app.db.session import connection_budgets, warn_connection_budget


def configure(monkeypatch, **overrides):
    config = {
        "WEB_CONCURRENCY": 2,
        "DB_POOL_SIZE": 25,
        "DB_MAX_OVERFLOW": 15,
        "SCHEDULER_CONCURRENCY": 1,
        "SCHEDULER_DB_POOL_SIZE": 5,
        "SCHEDULER_DB_MAX_OVERFLOW": 5,
        "MYSQL_MAX_CONNECTIONS": 500,
        "DB_READ_MAX_CONNECTIONS": 300,
        "DB_URL": "mysql+aiomysql://u:p@primary:3306/app",
        "DB_READ_URL": "",
    }
    for key, value in {**config, **overrides}.items():
        monkeypatch.setattr(settings, key, value)


def test_primary_budget_includes_scheduler(monkeypatch):
    configure(monkeypatch)
    assert connection_budgets() == {"primary": (90, 500)}


def test_independent_read_replica_budget_is_separate(monkeypatch):
    configure(monkeypatch, DB_READ_URL="mysql+aiomysql://ro:p@replica:3306/app")
    assert connection_budgets() == {"primary": (90, 500), "read replica": (61, 300)}


def test_read_pool_on_same_server_combines_with_primary(monkeypatch):
    configure(monkeypatch, DB_READ_URL="mysql+aiomysql://ro:p@primary/app")
    assert connection_budgets() == {"primary": (151, 500)}


def test_warning_at_eighty_percent_budget_and_safe_default(monkeypatch, caplog):
    configure(monkeypatch)
    warn_connection_budget()
    assert not caplog.records
    configure(monkeypatch, WEB_CONCURRENCY=12)
    warn_connection_budget()
    assert "490" in caplog.text and "max_connections=500" in caplog.text and "scheduler" in caplog.text


def test_unlimited_pool_warns(monkeypatch, caplog):
    configure(monkeypatch, DB_MAX_OVERFLOW=-1)
    warn_connection_budget()
    assert "unlimited capacity" in caplog.text
