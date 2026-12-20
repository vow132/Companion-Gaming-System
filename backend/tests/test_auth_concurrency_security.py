"""Password recovery serialization and account-wide login challenges."""

import asyncio

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.endpoints import auth
from app.core.security import ahash_password, verify_password, verify_token
from app.db import session as session_module
from app.models.user import User
from app.services import captcha_service, email_code_service, rate_limit_service, user_service, user_session_service
from tests.conftest import auth_header


async def test_stale_password_change_cannot_overwrite_committed_change(db_session, registered_user):
    uid = registered_user["user"]["id"]
    async with session_module.async_session_factory() as stale_db:
        stale = await stale_db.get(User, uid)
        current = await db_session.get(User, uid)
        await user_service.UserService(db_session).change_password(current, "TestPass123", "SecondRequestPass2")
        await db_session.commit()
        with pytest.raises(HTTPException) as error:
            await user_service.UserService(stale_db).change_password(stale, "TestPass123", "FirstRequestPass3")
        assert error.value.status_code == 401
        await stale_db.rollback()
    await db_session.refresh(current)
    assert current.token_version == 1
    assert verify_password("SecondRequestPass2", current.hashed_password)


async def test_password_change_rechecks_revoked_device_session(db_session, registered_user):
    user = await db_session.get(User, registered_user["user"]["id"])
    sid = verify_token(registered_user["access_token"], token_type="access")["sid"]
    await user_session_service.revoke_session(db_session, sid)
    await db_session.commit()
    with pytest.raises(HTTPException) as error:
        await user_service.UserService(db_session).change_password(user, "TestPass123", "NewRequestPass2", current_sid=sid)
    assert error.value.status_code == 401
    await db_session.rollback()
    await db_session.refresh(user)
    assert user.token_version == 0
    assert verify_password("TestPass123", user.hashed_password)


async def test_password_change_and_reset_commit_in_lock_order(client, db_session, registered_user, monkeypatch):
    email = registered_user["user"]["email"]
    uid = registered_user["user"]["id"]
    issued = await email_code_service.issue(db_session, email=email, purpose="password_reset")
    await db_session.commit()
    first_hash = await ahash_password("FirstRequestPass2")
    reset_hash = await ahash_password("ResetRequestPass3")
    hash_started, release_hash, reset_lock_started = asyncio.Event(), asyncio.Event(), asyncio.Event()
    original_execute = session_module.AsyncSession.execute

    async def observe_execute(db, statement, *args, **kwargs):
        if (asyncio.current_task().get_name() == "password-reset-regression"
                and statement.is_select and getattr(statement, "_for_update_arg", None) is not None):
            reset_lock_started.set()
        return await original_execute(db, statement, *args, **kwargs)

    async def first_password_hash(value):
        hash_started.set()
        await release_hash.wait()
        return first_hash

    async def reset_password_hash(value):
        return reset_hash

    monkeypatch.setattr(session_module.AsyncSession, "execute", observe_execute)
    monkeypatch.setattr(user_service, "ahash_password", first_password_hash)
    monkeypatch.setattr(auth, "ahash_password", reset_password_hash)
    changing = asyncio.create_task(client.post("/auth/change-password", headers=auth_header(registered_user),
        json={"current_password": "TestPass123", "new_password": "FirstRequestPass2"}))
    await asyncio.wait_for(hash_started.wait(), 5)
    resetting = asyncio.create_task(client.post("/auth/password-reset", json={
        "email": email, "code": issued.code, "new_password": "ResetRequestPass3"}),
        name="password-reset-regression")
    try:
        await asyncio.wait_for(reset_lock_started.wait(), 5)
        # A correct implementation holds the user lock until the first change
        # commits; the old implementation lets the reset finish during hashing.
        await asyncio.wait({resetting}, timeout=0.3)
    finally:
        release_hash.set()
    changed, reset = await asyncio.wait_for(asyncio.gather(changing, resetting), 10)
    assert changed.status_code == reset.status_code == 200
    current = await db_session.scalar(select(User).where(User.id == uid).execution_options(populate_existing=True))
    assert current.token_version == 2
    assert verify_password("ResetRequestPass3", current.hashed_password)
    assert (await client.get("/auth/me", headers=auth_header(changed.json()))).status_code == 401


async def test_cross_ip_failed_logins_require_captcha_without_hard_lock(
        client, registered_user, rate_limits_enabled, monkeypatch):
    monkeypatch.setattr(auth, "LOGIN_ACCOUNT_LIMIT", (2, 900))
    monkeypatch.setattr(auth, "client_ip_from_request", lambda request: request.headers.get("X-Test-Source", "source"))
    email = registered_user["user"]["email"]
    for source in ("source-one", "source-two"):
        response = await client.post("/auth/login", headers={"X-Test-Source": source},
            json={"email": email, "password": "WrongPassword1"})
        assert response.status_code == 401
    blocked = await client.post("/auth/login", headers={"X-Test-Source": "source-three"},
        json={"email": email, "password": "TestPass123"})
    assert blocked.status_code == 429
    assert blocked.json()["detail"]["code"] == "login_captcha_required"
    captcha = await client.get("/auth/captcha", params={"scene": "login", "email": email})
    assert captcha.status_code == 200
    captcha_id = captcha.json()["captcha_id"]
    code = captcha_service._store[captcha_id][0]
    recovered = await client.post("/auth/login", headers={"X-Test-Source": "source-four"}, json={
        "email": email, "password": "TestPass123", "captcha_id": captcha_id, "captcha_code": code})
    assert recovered.status_code == 200
    assert "access_token" in recovered.json()
    replay = await client.post("/auth/login", headers={"X-Test-Source": "source-five"}, json={
        "email": email, "password": "TestPass123", "captcha_id": captcha_id, "captcha_code": code})
    assert replay.status_code == 429
    assert replay.json()["detail"]["code"] == "login_captcha_required"


async def test_login_captcha_is_bound_to_email_and_scene(client, registered_user, rate_limits_enabled, monkeypatch):
    monkeypatch.setattr(auth, "LOGIN_ACCOUNT_LIMIT", (1, 900))
    monkeypatch.setattr(auth, "client_ip_from_request", lambda request: request.headers["X-Test-Source"])
    email = registered_user["user"]["email"]
    assert (await client.post("/auth/login", headers={"X-Test-Source": "initial-failure"}, json={
        "email": email, "password": "WrongPassword1"})).status_code == 401
    register_id, _ = captcha_service.create("register")
    wrong_email_id, _ = captcha_service.create("login", subject="different@example.com")
    for index, captcha_id in enumerate((register_id, wrong_email_id)):
        code = captcha_service._store[captcha_id][0]
        response = await client.post("/auth/login", headers={"X-Test-Source": f"binding-{index}"}, json={
            "email": email, "password": "TestPass123", "captcha_id": captcha_id, "captcha_code": code})
        assert response.status_code == 429
        assert response.json()["detail"]["code"] == "login_captcha_required"


async def test_limiter_read_only_checks_do_not_consume_budget():
    for _ in range(4):
        assert await rate_limit_service.acheck("readonly-regression", 2, 60, record=False) == (True, 0)
    assert await rate_limit_service.acheck("readonly-regression", 2, 60) == (True, 0)
    assert await rate_limit_service.acheck("readonly-regression", 2, 60) == (True, 0)
    assert not (await rate_limit_service.acheck("readonly-regression", 2, 60, record=False))[0]


async def test_successful_logins_do_not_consume_failed_account_budget(
        client, registered_user, rate_limits_enabled, monkeypatch):
    monkeypatch.setattr(auth, "LOGIN_ACCOUNT_LIMIT", (2, 900))
    monkeypatch.setattr(auth, "client_ip_from_request", lambda request: request.headers["X-Test-Source"])
    for index in range(4):
        response = await client.post("/auth/login", headers={"X-Test-Source": f"source-{index}"}, json={
            "email": registered_user["user"]["email"], "password": "TestPass123"})
        assert response.status_code == 200
