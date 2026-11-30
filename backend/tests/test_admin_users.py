"""Administrator user management API tests."""

from decimal import Decimal

from httpx import AsyncClient

from app.models.wallet import Wallet
from tests.conftest import auth_header


async def test_admin_can_list_and_view_users(client: AsyncClient, registered_user: dict, admin_user: dict):
    response = await client.get("/admin/users", headers=auth_header(admin_user))
    assert response.status_code == 200
    data = response.json()
    assert data["total"] >= 1
    assert all("hashed_password" not in item for item in data["items"])
    assert all("publish_banned" in item for item in data["items"])

    user_id = registered_user["user"]["id"]
    response = await client.get(f"/admin/users/{user_id}", headers=auth_header(admin_user))
    assert response.status_code == 200
    assert response.json()["id"] == user_id
    assert "hashed_password" not in response.json()


async def test_admin_user_views_include_current_deposit_balance(
    client: AsyncClient,
    registered_user: dict,
    admin_user: dict,
    db_session,
):
    user_id = registered_user["user"]["id"]
    wallet = Wallet(user_id=user_id, deposit_balance=Decimal("88.50"))
    db_session.add(wallet)
    await db_session.commit()

    response = await client.get("/admin/users", headers=auth_header(admin_user))
    assert response.status_code == 200
    item = next(item for item in response.json()["items"] if item["id"] == user_id)
    assert item["wallet"]["deposit_balance"] == "88.50"

    response = await client.get(f"/admin/users/{user_id}", headers=auth_header(admin_user))
    assert response.status_code == 200
    assert response.json()["wallet"]["deposit_balance"] == "88.50"


async def test_non_admin_cannot_manage_users(client: AsyncClient, registered_user: dict):
    response = await client.get("/admin/users", headers=auth_header(registered_user))
    assert response.status_code == 403


async def test_admin_can_update_and_reset_password(
    client: AsyncClient, registered_user: dict, admin_user: dict
):
    user_id = registered_user["user"]["id"]
    response = await client.patch(
        f"/admin/users/{user_id}",
        json={"username": "UpdatedName", "is_verified": True},
        headers=auth_header(admin_user),
    )
    assert response.status_code == 200
    assert response.json()["username"] == "UpdatedName"
    obsolete = await client.patch(f"/admin/users/{user_id}", json={"booster_quota": 3}, headers=auth_header(admin_user))
    assert obsolete.status_code == 422

    response = await client.post(
        f"/admin/users/{user_id}/reset-password",
        json={"password": "NewStrongPass1"},
        headers=auth_header(admin_user),
    )
    assert response.status_code == 200
    assert "password" not in response.json()


async def test_admin_passwords_cannot_be_reset_from_user_management(
    client: AsyncClient, registered_user: dict, admin_user: dict
):
    headers = auth_header(admin_user)
    self_id = admin_user["user"]["id"]

    response = await client.post(
        f"/admin/users/{self_id}/reset-password",
        json={"password": "AnotherStrongPass1"},
        headers=headers,
    )
    assert response.status_code == 400
    assert "管理员密码不能" in response.json()["detail"]

    other_id = registered_user["user"]["id"]
    response = await client.patch(
        f"/admin/users/{other_id}",
        json={"role": "ADMIN"},
        headers=headers,
    )
    assert response.status_code == 200

    response = await client.post(
        f"/admin/users/{other_id}/reset-password",
        json={"password": "AnotherStrongPass1"},
        headers=headers,
    )
    assert response.status_code == 400
    assert "管理员密码不能" in response.json()["detail"]


async def test_admin_cannot_disable_self(client: AsyncClient, admin_user: dict):
    user_id = admin_user["user"]["id"]
    response = await client.post(
        f"/admin/users/{user_id}/status",
        json={"is_active": False},
        headers=auth_header(admin_user),
    )
    assert response.status_code == 400


async def test_admin_adjust_balance_records_transaction(
    client: AsyncClient, registered_user: dict, admin_user: dict
):
    user_id = registered_user["user"]["id"]
    response = await client.post(
        f"/admin/users/{user_id}/adjust-balance",
        json={"amount": "12.50", "reason": "测试补款"},
        headers=auth_header(admin_user),
    )
    assert response.status_code == 200
    assert response.json()["available"] == "12.50"
    assert response.json()["transaction_id"]


async def test_concurrent_admin_suspensions_preserve_access(client, admin_user, registered_user, db_session):
    import asyncio
    from sqlalchemy import select
    from app.models.user import User, UserRole

    first_id, second_id = admin_user["user"]["id"], registered_user["user"]["id"]
    second = await db_session.get(User, second_id)
    second.role = UserRole.ADMIN
    await db_session.commit()
    login = await client.post("/auth/login", json={"email": second.email, "password": "TestPass123"})
    assert login.status_code == 200
    async def suspend(actor, target):
        return await client.post(f"/admin/users/{target}/status", json={"is_active": False}, headers=auth_header(actor))
    attempts = await asyncio.gather(suspend(admin_user, second_id), suspend(login.json(), first_id))
    assert sum(result.status_code == 200 for result in attempts) == 1
    assert all(result.status_code in (200, 401, 403, 409) for result in attempts)
    await db_session.commit()
    enabled = set(await db_session.scalars(select(User.id).where(User.role == UserRole.ADMIN, User.is_active.is_(True))))
    assert len(enabled & {first_id, second_id}) == 1

async def test_booster_application_review_requires_current_pending_version(client, registered_user, admin_user, db_session):
    from app.models.user import User, BoosterApplicationStatus
    user = await db_session.get(User, registered_user["user"]["id"])
    user.booster_application_status = BoosterApplicationStatus.PENDING
    user.booster_application_version = 2
    await db_session.commit()
    route = f"/admin/users/{registered_user['user']['id']}/review"
    auth = auth_header(admin_user)
    stale = await client.put(route, json={"approve": False, "version": 1}, headers=auth)
    assert stale.status_code == 409
    approved = await client.put(route, json={"approve": True, "version": 2}, headers=auth)
    assert approved.status_code == 200, approved.text
    assert approved.json()["role"] == "BOOSTER"
    repeated = await client.put(route, json={"approve": False, "version": 2}, headers=auth)
    assert repeated.status_code == 409
