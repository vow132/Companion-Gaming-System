"""Stage 1: operational access and complete redacted audit details."""
from types import SimpleNamespace

from sqlalchemy import select

from app.models.admin_audit import AdminAuditLog
from app.models.user import User, UserRole
from app.services.admin_audit_service import _value
from app.services.admin_security import permitted
from tests.conftest import auth_header


async def test_operator_catalog_crud_and_booster_controls(client, admin_user, booster_user, db_session):
    actor = await db_session.get(User, admin_user["user"]["id"])
    actor.admin_role = "OPERATOR"
    await db_session.commit()
    headers = auth_header(admin_user)
    created = await client.post("/admin/product-categories", headers=headers, json={"name": "运营分类"})
    assert created.status_code == 201, created.text
    cid = created.json()["id"]
    assert (await client.get("/admin/product-categories", headers=headers)).status_code == 200
    changed = await client.put(f"/admin/product-categories/{cid}", headers=headers, json={"name": "更新分类"})
    assert changed.status_code == 200 and changed.json()["name"] == "更新分类"
    assert (await client.delete(f"/admin/product-categories/{cid}", headers=headers)).status_code == 200
    audit = await db_session.scalar(select(AdminAuditLog).where(AdminAuditLog.method == "DELETE", AdminAuditLog.path.endswith(f"/product-categories/{cid}")).order_by(AdminAuditLog.id.desc()))
    assert audit.changes[0]["fields"]["name"] == {"before": "更新分类", "after": None}
    assert (await client.put(f"/admin/boosters/{booster_user['user']['id']}", headers=headers, json={"booster_level": "ACE"})).status_code == 200
    assert (await client.put(f"/admin/boosters/{actor.id}", headers=headers, json={"role": "USER"})).status_code == 400
    assert (await client.put(f"/admin/boosters/{booster_user['user']['id']}", headers=headers, json={"role": "ADMIN"})).status_code == 422
    assert (await client.post(f"/admin/users/{booster_user['user']['id']}/adjust-balance", headers=headers, json={"amount": 1, "reason": "not finance"})).status_code == 403


async def test_operator_pauses_resumes_but_cannot_release_funds(client, admin_user, db_session):
    headers = auth_header(admin_user)
    created = await client.post("/orders/create", headers=headers, json={"game_name": "王者荣耀", "current_rank": "黄金", "target_rank": "钻石", "price": "10"})
    assert created.status_code == 201
    actor = await db_session.get(User, admin_user["user"]["id"])
    actor.admin_role = "OPERATOR"
    await db_session.commit()
    for action, expected in (("pause", 200), ("resume", 200), ("close", 403), ("archive", 403)):
        result = await client.put(f"/orders/{created.json()['id']}/claim-control", headers=headers, json={"action": action})
        assert result.status_code == expected, result.text
    assert (await client.put(f"/orders/{created.json()['id']}/refund", headers=headers)).status_code == 403


async def test_audit_endpoint_returns_source_target_and_changes(client, admin_user, registered_user, db_session):
    uid = registered_user["user"]["id"]
    result = await client.post("/admin/users/bulk-publish-permission", headers=auth_header(admin_user), json={"scope": "selected", "user_ids": [uid], "can_publish": False})
    assert result.status_code == 200
    audit = await db_session.scalar(select(AdminAuditLog).where(AdminAuditLog.path.endswith("/bulk-publish-permission")).order_by(AdminAuditLog.id.desc()))
    assert audit.ip_address and audit.session_id and audit.target_ids["user_ids"] == [uid]
    assert audit.changes[0]["before"] and audit.changes[0]["after"]["can_publish"] is False
    loaded = await client.get("/admin/audit", headers=auth_header(admin_user))
    assert loaded.status_code == 200
    row = next(row for row in loaded.json()["items"] if row["id"] == audit.id)
    assert row["ip_address"] and row["target_ids"] and row["changes"]


def test_json_audit_redacts_nested_credentials():
    clean = _value("settings", {"labels": ["分类"], "credentials": {"password": "secret"}, "headers": {"Authorization": "Bearer secret"}})
    assert clean["labels"] == ["分类"]
    assert clean["credentials"] == "[REDACTED]" and clean["headers"]["Authorization"] == "[REDACTED]"


def test_unknown_job_never_falls_back_to_finance():
    actor = SimpleNamespace(role=UserRole.ADMIN, admin_role="UNRECOGNIZED")
    assert not permitted(actor, "/api/v1/admin/users/3/adjust-balance", "POST")
    assert not permitted(actor, "/api/v1/admin/withdrawals", "GET")
