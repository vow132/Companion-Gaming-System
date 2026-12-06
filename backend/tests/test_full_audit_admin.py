"""December audit: real authorization, audit records and moderation regressions."""
from datetime import datetime

from sqlalchemy import select

from app.models.admin_audit import AdminAuditLog
from app.models.database_backup import DatabaseBackup, STATUS_SUCCESS
from app.models.user import User, UserRole
from app.models.user_session import UserSession
from app.services import admin_security
from tests.conftest import auth_header


async def test_admin_job_permissions_are_checked_server_side(client, admin_user, db_session):
    user = await db_session.get(User, admin_user["user"]["id"])
    user.admin_role = "OPERATOR"
    await db_session.commit()
    assert (await client.get("/admin/backup/settings", headers=auth_header(admin_user))).status_code == 403
    assert (await client.get("/admin/payment/settings", headers=auth_header(admin_user))).status_code == 403
    assert (await client.get("/admin/moderation/reviews", headers=auth_header(admin_user))).status_code == 200
    assert (await client.put("/orders/999/confirm", json={}, headers=auth_header(admin_user))).status_code == 403
    assert (await client.put("/admin/orders/999/intervene", json={"status": "COMPLETED"}, headers=auth_header(admin_user))).status_code == 403
    user.admin_role = "FINANCE"
    await db_session.commit()
    assert (await client.get("/admin/withdrawals", headers=auth_header(admin_user))).status_code == 200
    assert (await client.get("/admin/moderation/reviews", headers=auth_header(admin_user))).status_code == 403
    assert (await client.get(f"/admin/users/{user.id}/balance", headers=auth_header(admin_user))).status_code == 200
    assert (await client.get(f"/admin/users/{user.id}", headers=auth_header(admin_user))).status_code == 403
    assert (await client.post("/orders/create", json={}, headers=auth_header(admin_user))).status_code == 403


async def test_sensitive_operation_requires_real_password_and_current_session(client, admin_user, db_session):
    admin_security._reauth.clear()
    redis = admin_security.redis_client.get_redis()
    if redis is not None:
        from app.core.security import verify_token
        claims = verify_token(admin_user["access_token"], token_type="access")
        await redis.delete(admin_security.redis_client.key("admin_reauth", f"{admin_user['user']['id']}:{claims['sid']}:{claims.get('ver', 0)}"))
    denied = await client.post("/admin/backup/runs/999/download-link", headers=auth_header(admin_user))
    assert denied.status_code == 403 and denied.headers["x-admin-reauth"] == "required"
    wrong = await client.post("/admin/security/reauth", json={"password": "wrong"}, headers=auth_header(admin_user))
    assert wrong.status_code == 403
    verified = await client.post("/admin/security/reauth", json={"password": "AdminPass123"}, headers=auth_header(admin_user))
    assert verified.status_code == 200
    assert (await client.post("/admin/backup/runs/999/download-link", headers=auth_header(admin_user))).status_code == 404


async def test_backup_cookie_is_invalid_after_logout(client, admin_user, db_session):
    run = DatabaseBackup(status=STATUS_SUCCESS, started_at=datetime(2026, 12, 6),
                         object_key="db-backups/a.sql.gz", size_bytes=1)
    db_session.add(run)
    await db_session.commit()
    link = await client.post(f"/admin/backup/runs/{run.id}/download-link", headers=auth_header(admin_user))
    assert link.status_code == 200 and "?" not in link.json()["url"]
    sessions = (await db_session.scalars(select(UserSession).where(UserSession.user_id == admin_user["user"]["id"]))).all()
    for session in sessions:
        session.revoked_at = datetime(2026, 12, 6)
    await db_session.commit()
    assert (await client.get("/admin/backup/download")).status_code == 403


async def test_admin_audit_captures_target_and_redacts_password(client, admin_user, registered_user, db_session):
    target_id = registered_user["user"]["id"]
    response = await client.post(f"/admin/users/{target_id}/reset-password", json={"password": "NewSecure123"},
                                 headers={**auth_header(admin_user), "X-Admin-Reason": "Identity verified before password reset"})
    assert response.status_code == 200, response.text
    audit = await db_session.scalar(select(AdminAuditLog).where(AdminAuditLog.path.endswith("/reset-password")).order_by(AdminAuditLog.id.desc()))
    assert audit.ip_address and audit.target_ids["user_id"] == target_id
    assert audit.session_id and audit.changes
    assert "NewSecure123" not in str(audit.changes)
    assert "[REDACTED]" in str(audit.changes)


async def test_booster_moderation_and_follows_are_persistent(client, admin_user, registered_user, db_session):
    booster = User(email="follow@example.com", username="FollowBooster", hashed_password="unused",
                   role=UserRole.BOOSTER, is_active=True)
    db_session.add(booster)
    await db_session.commit()
    headers = auth_header(registered_user)
    assert (await client.put(f"/users/me/favorite-boosters/{booster.id}", headers=headers)).status_code == 200
    assert (await client.put(f"/users/me/favorite-boosters/{booster.id}", headers=headers)).status_code == 200
    assert len((await client.get("/users/me/favorite-boosters", headers=headers)).json()["items"]) == 1
    hidden = await client.patch(f"/admin/moderation/boosters/{booster.id}", json={"profile_hidden": True}, headers=auth_header(admin_user))
    assert hidden.status_code == 200
    assert (await client.get("/users/me/favorite-boosters", headers=headers)).json()["items"] == []
    assert (await client.put(f"/users/me/favorite-boosters/{booster.id}", headers=headers)).status_code == 404
    assert (await client.delete(f"/users/me/favorite-boosters/{booster.id}", headers=headers)).status_code == 200


async def test_customer_cannot_lock_funds_in_booster_deposit(client, registered_user, admin_user):
    for path in ("/wallet/deposit", "/wallet/deposit/in", "/wallet/deposit/out"):
        response = await client.get(path, headers=auth_header(registered_user)) if path.endswith("deposit") else await client.post(path, json={"amount": 1}, headers=auth_header(registered_user))
        assert response.status_code == 403
    response = await client.post(f"/admin/users/{registered_user['user']['id']}/adjust-deposit",
                                  json={"delta": 10, "remark": "wrong destination"}, headers=auth_header(admin_user))
    assert response.status_code == 403


async def test_bulk_sql_permission_change_has_structured_audit(client, admin_user, registered_user, db_session):
    target_id = registered_user["user"]["id"]
    response = await client.post("/admin/users/bulk-publish-permission",
                                  json={"scope": "selected", "user_ids": [target_id], "can_publish": False},
                                  headers=auth_header(admin_user))
    assert response.status_code == 200
    audit = await db_session.scalar(select(AdminAuditLog).where(AdminAuditLog.path.endswith("/bulk-publish-permission")).order_by(AdminAuditLog.id.desc()))
    assert audit.target_ids["count"] == 1 and audit.target_ids["user_ids"] == [target_id]
    assert audit.changes[0]["before"] and audit.changes[0]["after"]["can_publish"] is False
    assert audit.ip_address and audit.session_id
