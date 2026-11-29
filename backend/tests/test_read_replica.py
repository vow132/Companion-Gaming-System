"""只读副本路由：配置 DB_READ_URL 时重聚合接口走副本会话，否则复用主库会话。"""

from app.api.deps import get_read_session
from app.db import session as session_module


async def test_read_session_reuses_primary_without_replica(monkeypatch):
    monkeypatch.setattr(session_module, "read_session_factory", None)
    primary = object()
    gen = get_read_session(primary)
    assert await gen.__anext__() is primary


async def test_read_session_uses_replica_factory_when_configured(monkeypatch):
    opened = []

    class _FakeSession:
        async def __aenter__(self):
            opened.append(self)
            return self

        async def __aexit__(self, *exc):
            return False

        async def rollback(self):
            pass

    monkeypatch.setattr(session_module, "read_session_factory", lambda: _FakeSession())
    gen = get_read_session(object())
    session = await gen.__anext__()
    assert session is opened[0]


async def test_dashboard_still_works_through_read_dependency(client, admin_user):
    from tests.conftest import auth_header

    resp = await client.get("/admin/dashboard/overview", headers=auth_header(admin_user))
    assert resp.status_code == 200, resp.text
    resp = await client.get("/leaderboard", headers=auth_header(admin_user))
    assert resp.status_code == 200, resp.text
