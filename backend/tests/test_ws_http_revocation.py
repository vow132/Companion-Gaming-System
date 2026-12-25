"""Real HTTP mutations revoke validated sockets on separate Redis workers."""

import asyncio
import json
import os
import uuid
from importlib import import_module

import pytest
from redis.asyncio import Redis
from sqlalchemy import select

from app.api.endpoints import chat
from app.core import redis_client
from app.core.config import settings
from app.core.security import verify_token
from app.models.site_setting import SiteSetting
from app.models.user import BoosterApplicationStatus, User, UserRole
from app.models.user_session import UserSession
from app.services.connection_manager import ConnectionManager
from tests.conftest import auth_header

manager_module = import_module("app.services.connection_manager")


@pytest.fixture
def short_batch_validation(monkeypatch):
    monkeypatch.setattr(manager_module, "_AUTH_VALIDATION_INTERVAL_SECONDS", 0.05)


class Socket:
    def __init__(self):
        self.closed = asyncio.Event()
        self.code = None
        self.reason = None
        self.messages = []

    async def close(self, code=1000, reason=""):
        self.code, self.reason = code, reason
        self.closed.set()

    async def send_json(self, data):
        self.messages.append(data)


@pytest.fixture
async def revocation_workers(monkeypatch, registered_user, admin_user, client):
    url = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6379/15")
    probe = Redis.from_url(url, socket_connect_timeout=1)
    try:
        await probe.ping()
    except Exception:
        pytest.skip("Real Redis is required for cross-worker HTTP revocation")
    finally:
        await probe.aclose()
    monkeypatch.setattr(settings, "REDIS_URL", url)
    monkeypatch.setattr(settings, "REDIS_KEY_PREFIX", f"http-ws-{uuid.uuid4().hex}:")
    redis_client.set_redis_for_tests(None)
    publisher, subscriber = ConnectionManager(), ConnectionManager()
    monkeypatch.setattr(manager_module, "connection_manager", publisher)
    try:
        await publisher.start()
        await subscriber.start()
        await asyncio.wait_for(publisher._subscription_ready.wait(), 5)
        await asyncio.wait_for(subscriber._subscription_ready.wait(), 5)
        # The fixture's initial reauth ran before Redis was configured. Establish
        # the administrator's fresh proof in the same backing store as this test.
        reauth = await client.post(
            "/admin/security/reauth", headers=auth_header(admin_user), json={"password": "AdminPass123"}
        )
        assert reauth.status_code == 200, reauth.text
        yield publisher, subscriber
    finally:
        await publisher.stop()
        await subscriber.stop()
        await redis_client.close_redis()


async def connect_validated(workers, token):
    identity = await chat._get_websocket_user(token)
    assert identity is not None
    sockets = []
    for manager in workers:
        socket = Socket()
        assert await manager.connect(
            identity.user.id,
            socket,
            identity.sid,
            auth_epoch=manager.auth_epoch(identity.user.id),
            token_version=identity.user.token_version,
            role=identity.user.role,
        )
        sockets.append(socket)
    return identity, sockets


async def assert_closed(workers, identity, sockets, code):
    await asyncio.wait_for(asyncio.gather(*(socket.closed.wait() for socket in sockets)), 2)
    assert all(socket.code == code for socket in sockets)
    assert all(identity.user.id not in manager.connections for manager in workers)
    await workers[0].send_to_user(identity.user.id, {"event": "must-not-arrive"})
    await asyncio.sleep(0.02)
    assert all(not socket.messages for socket in sockets)


async def test_password_change_closes_current_sid_old_jwt_on_both_workers_and_accepts_new_jwt(
    client, registered_user, revocation_workers, db_session
):
    identity, sockets = await connect_validated(revocation_workers, registered_user["access_token"])
    previous_expiry = identity.session_expires_at
    response = await client.post(
        "/auth/change-password",
        headers=auth_header(registered_user),
        json={"current_password": "TestPass123", "new_password": "NewSafePassword123"},
    )
    assert response.status_code == 200, response.text
    await assert_closed(revocation_workers, identity, sockets, 4001)
    assert all(socket.reason == "password changed" for socket in sockets)
    assert await chat._get_websocket_user(registered_user["access_token"]) is None
    replacement = await chat._get_websocket_user(response.json()["access_token"])
    assert replacement is not None and replacement.sid == identity.sid
    assert replacement.session_expires_at == previous_expiry
    session = await db_session.scalar(select(UserSession).where(UserSession.sid == identity.sid))
    assert session.revoked_at is None
    assert (
        await client.post("/auth/refresh", json={"refresh_token": registered_user["refresh_token"]})
    ).status_code == 401


@pytest.mark.parametrize("mutation", ["password-change", "logout", "admin-reset-password", "approval-role-change"])
async def test_delayed_http_invalidation_preserves_newly_validated_identity(
    client, registered_user, admin_user, revocation_workers, db_session, monkeypatch, mutation
):
    _, peer = revocation_workers
    original_token = registered_user["access_token"]
    identity, old_sockets = await connect_validated(revocation_workers, original_token)
    if mutation == "approval-role-change":
        user = await db_session.get(User, identity.user.id)
        user.booster_application_status = BoosterApplicationStatus.PENDING
        user.booster_application_version = 1
        await db_session.commit()

    received, release, applied = asyncio.Event(), asyncio.Event(), asyncio.Event()
    apply_remote = peer._apply_remote

    async def delay_invalidation(payload):
        if payload.get("op") in {"invalidate_user", "invalidate_session"} and payload.get("user_id") == identity.user.id:
            received.set()
            # Keep the pause below the subscriber heartbeat's five-second bound.
            await asyncio.wait_for(release.wait(), 3)
            try:
                await apply_remote(payload)
            finally:
                applied.set()
        else:
            await apply_remote(payload)

    monkeypatch.setattr(peer, "_apply_remote", delay_invalidation)
    try:
        if mutation == "password-change":
            response = await client.post(
                "/auth/change-password", headers=auth_header(registered_user),
                json={"current_password": "TestPass123", "new_password": "DelayedSafePassword123"},
            )
        elif mutation == "logout":
            response = await client.post("/auth/logout", headers=auth_header(registered_user))
        elif mutation == "admin-reset-password":
            response = await client.post(
                f"/admin/users/{identity.user.id}/reset-password", headers=auth_header(admin_user),
                json={"password": "DelayedAdminReset123"},
            )
        else:
            response = await client.put(
                f"/admin/users/{identity.user.id}/review", headers=auth_header(admin_user),
                json={"approve": True, "version": 1},
            )
        assert response.status_code == 200, response.text
        await asyncio.wait_for(received.wait(), 2)
        await asyncio.wait_for(old_sockets[0].closed.wait(), 2)
        assert not old_sockets[1].closed.is_set()

        if mutation == "password-change":
            replacement_token = response.json()["access_token"]
        elif mutation in {"logout", "admin-reset-password"}:
            login = await client.post(
                "/auth/login", json={
                    "email": registered_user["user"]["email"],
                    "password": "DelayedAdminReset123" if mutation == "admin-reset-password" else "TestPass123",
                },
            )
            assert login.status_code == 200, login.text
            replacement_token = login.json()["access_token"]
        else:
            replacement_token = original_token

        replacement, fresh_sockets = await connect_validated((peer,), replacement_token)
        fresh = fresh_sockets[0]
        if mutation == "password-change":
            assert replacement.sid == identity.sid
            assert replacement.user.token_version == identity.user.token_version + 1
        elif mutation in {"logout", "admin-reset-password"}:
            assert replacement.sid != identity.sid
        else:
            assert replacement.sid == identity.sid
            assert replacement.user.token_version == identity.user.token_version
            assert replacement.user.role == UserRole.BOOSTER and identity.user.role == UserRole.USER

        # The new identity is already connected when the old Redis event resumes.
        release.set()
        await asyncio.wait_for(applied.wait(), 2)
        await asyncio.wait_for(old_sockets[1].closed.wait(), 2)
        assert old_sockets[1].code == 4001
        assert not fresh.closed.is_set()
        assert peer.connections[identity.user.id] == [(replacement.sid, fresh)]
        await peer.send_to_user(identity.user.id, {"event": "after-delayed-invalidation"})
        await peer.flush_deliveries()
        assert any(frame.get("event") == "after-delayed-invalidation" for frame in fresh.messages)
        assert all(not any(frame.get("event") == "after-delayed-invalidation" for frame in ws.messages)
                   for ws in old_sockets)
        assert peer._subscription_ready.is_set()
    finally:
        release.set()


@pytest.mark.parametrize("mutation", ["sid-revoked", "version-changed"])
async def test_producer_only_publish_failure_is_recovered_on_healthy_peer_without_closing_new_jwt(
    client, registered_user, short_batch_validation, revocation_workers, db_session, monkeypatch, mutation
):
    producer, peer = revocation_workers
    identity, sockets = await connect_validated(revocation_workers, registered_user["access_token"])
    shared = redis_client.get_redis()
    original_publish = shared.publish

    async def producer_failure(channel, message):
        if json.loads(message).get("origin") == producer._worker_id:
            raise ConnectionError("isolated producer-only publish failure")
        return await original_publish(channel, message)

    monkeypatch.setattr(shared, "publish", producer_failure)
    if mutation == "sid-revoked":
        response = await client.post("/auth/logout", headers=auth_header(registered_user))
        assert response.status_code == 200, response.text
        login = await client.post(
            "/auth/login", json={"email": registered_user["user"]["email"], "password": "TestPass123"}
        )
        assert login.status_code == 200, login.text
        new_token = login.json()["access_token"]
    else:
        response = await client.post(
            "/auth/change-password",
            headers=auth_header(registered_user),
            json={"current_password": "TestPass123", "new_password": "UpdatedSafePassword123"},
        )
        assert response.status_code == 200, response.text
        new_token = response.json()["access_token"]
        assert verify_token(new_token)["sid"] == identity.sid
    await asyncio.wait_for(sockets[1].closed.wait(), 1)
    assert sockets[1].code == 4001 and sockets[1].reason == "session invalidated"
    assert peer._subscription_ready.is_set()
    await peer._refresh_presence()
    assert await chat._get_websocket_user(registered_user["access_token"]) is None
    _, fresh_sockets = await connect_validated((peer,), new_token)
    await asyncio.sleep(0.15)
    await peer.send_to_user(identity.user.id, {"event": "healthy-new-jwt"})
    await peer.flush_deliveries()
    assert not fresh_sockets[0].closed.is_set()
    assert any(frame.get("event") == "healthy-new-jwt" for frame in fresh_sockets[0].messages)


async def test_approval_role_change_closes_old_socket_snapshot_before_reconnecting_with_current_role(
    client, registered_user, admin_user, revocation_workers, db_session
):
    identity, sockets = await connect_validated(revocation_workers, registered_user["access_token"])
    user = await db_session.get(User, identity.user.id)
    user.booster_application_status = BoosterApplicationStatus.PENDING
    user.booster_application_version = 1
    await db_session.commit()
    response = await client.put(
        f"/admin/users/{user.id}/review", headers=auth_header(admin_user), json={"approve": True, "version": 1}
    )
    assert response.status_code == 200, response.text
    await asyncio.wait_for(asyncio.gather(*(socket.closed.wait() for socket in sockets)), 2)
    assert all(socket.code == 4001 and socket.reason == "role changed" for socket in sockets)
    assert all(identity.user.id not in manager.connections for manager in revocation_workers)
    refreshed = await chat._get_websocket_user(registered_user["access_token"])
    assert refreshed is not None and refreshed.sid == identity.sid and refreshed.user.role == UserRole.BOOSTER


@pytest.mark.parametrize(
    "mutation,close_code",
    [
        ("logout", 4001),
        ("same-device-login", 4001),
        ("device-limit", 4002),
        ("admin-disable", 4001),
        ("admin-reset-password", 4001),
        ("admin-role-change", 4001),
    ],
)
async def test_http_session_mutations_revoke_existing_sockets_on_both_workers(
    client, registered_user, admin_user, revocation_workers, db_session, mutation, close_code
):
    identity, sockets = await connect_validated(revocation_workers, registered_user["access_token"])
    user_id = identity.user.id
    if mutation == "logout":
        response = await client.post("/auth/logout", headers=auth_header(registered_user))
    elif mutation in ("same-device-login", "device-limit"):
        if mutation == "same-device-login":
            session = await db_session.scalar(select(UserSession).where(UserSession.sid == identity.sid))
            session.device_id = "same-test-device"
            await db_session.commit()
            device = "same-test-device"
        else:
            setting = await db_session.get(SiteSetting, 1)
            setting.max_online_devices = 1
            await db_session.commit()
            device = "different-test-device"
        response = await client.post(
            "/auth/login",
            json={"email": registered_user["user"]["email"], "password": "TestPass123", "device_id": device},
        )
        assert response.status_code == 200, response.text
        assert verify_token(response.json()["access_token"])["sid"] != identity.sid
    elif mutation == "admin-disable":
        response = await client.post(
            f"/admin/users/{user_id}/status", headers=auth_header(admin_user), json={"is_active": False}
        )
    elif mutation == "admin-reset-password":
        response = await client.post(
            f"/admin/users/{user_id}/reset-password",
            headers=auth_header(admin_user),
            json={"password": "AdminResetPass123"},
        )
    else:
        response = await client.patch(
            f"/admin/users/{user_id}", headers=auth_header(admin_user), json={"role": "BOOSTER"}
        )
    assert response.status_code == 200, response.text
    await assert_closed(revocation_workers, identity, sockets, close_code)
    assert await chat._get_websocket_user(registered_user["access_token"]) is None
