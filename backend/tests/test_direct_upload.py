"""图片直传（浏览器 -> COS）端点测试。

全部用例不访问网络：``storage_service.presign_put`` / ``object_info`` 用
替身模拟命中/不存在/超限，既不依赖真实桶也不会误连生产。

覆盖：
* LOCAL 模式 presign 返回 409，前端据此回退 multipart；
* 非订单发布人申请订单附件直传被 403；
* 附件已满 5 张时不发签名；
* commit 拒绝跨 scope 的 key、类型不匹配、对象不存在、超过 10MB；
* commit 成功后写入订单附件，且 URL 保持 /uploads/<key> 契约。
"""

from datetime import timedelta
from io import BytesIO
from types import SimpleNamespace

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select

from app.models.direct_upload import DirectUpload
from app.services import direct_upload_service, storage_service
from tests.conftest import auth_header

_PNG = "image/png"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def fake_cos(monkeypatch):
    """把 COS 侧换成进程内替身：presign 直接给固定 URL，object_info/魔数可控。"""
    png = BytesIO()
    Image.new("RGB", (2, 2)).save(png, "PNG")
    state = {
        "exists": True,
        "size": len(png.getvalue()),
        "content_type": _PNG,
        "head": png.getvalue(),
        "deleted": [],
    }

    async def _presign_put(key, content_type, db, *, size, expires=600, config=None):
        return f"https://fake-cos.example/{key}?sign=stub"

    async def _object_info(key, db, **kwargs):
        if not state["exists"]:
            return None
        return state["size"], state["content_type"]

    async def _read_prefix(key, db, *, length=32, **kwargs):
        return state["head"]

    async def _delete(key, db):
        state["deleted"].append(key)

    async def _config(db):
        return storage_service.StorageConfig(mode="COS", bucket="test-1250000000", region="ap-guangzhou", secret_id="test", secret_key="test")

    async def _versioning(config):
        return ""

    async def _save(*args, **kwargs):
        pass

    monkeypatch.setattr(storage_service, "presign_put", _presign_put)
    monkeypatch.setattr(storage_service, "object_info", _object_info)
    monkeypatch.setattr(storage_service, "read_prefix", _read_prefix)
    monkeypatch.setattr(storage_service, "delete", _delete)
    monkeypatch.setattr(storage_service, "delete_for_config", _delete)
    monkeypatch.setattr(storage_service, "get_storage_config", _config)
    monkeypatch.setattr(storage_service, "bucket_versioning_status", _versioning)
    monkeypatch.setattr(storage_service, "save_bytes_for_config", _save)
    monkeypatch.setattr(storage_service, "_cos_client", lambda cfg: SimpleNamespace(list_objects=lambda **kwargs: {"Contents": []}))
    return state


async def _fund(client: AsyncClient, admin_user: dict, user: dict, amount: int = 1000) -> None:
    resp = await client.post(
        f"/admin/wallets/{user['user']['id']}/adjust",
        json={"amount": amount, "reason": "direct upload test"},
        headers=auth_header(admin_user),
    )
    assert resp.status_code in (200, 201), resp.text


@pytest.fixture
async def publisher(client: AsyncClient, admin_user: dict, registered_user: dict) -> dict:
    """发布人需要有余额托管（否则 create_order 直接 400）。"""
    await _fund(client, admin_user, registered_user)
    return registered_user


async def _create_order(client: AsyncClient, publisher: dict, **overrides) -> dict:
    body = {
        "game_name": "王者荣耀",
        "price": "10.00",
        "title": "直传测试订单",
        "boss_contact": "BOSS-DIRECT",
        **overrides,
    }
    resp = await client.post("/orders/create", json=body, headers=auth_header(publisher))
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_presign_requires_cos_mode(
    client: AsyncClient, publisher: dict
):
    """LOCAL 模式（默认）返回 409，前端必须回退到 multipart。"""
    order = await _create_order(client, publisher)
    resp = await client.post(
        "/uploads/presign",
        json={
            "scope": "order_attachment",
            "order_id": order["id"],
            "filename": "a.png",
            "content_type": _PNG,
            "size": 1234,
        },
        headers=auth_header(publisher),
    )
    assert resp.status_code == 409, resp.text
    assert "直传" in resp.json()["detail"]


async def test_presign_rejects_non_owner(
    client: AsyncClient, publisher: dict, booster_user: dict, fake_cos
):
    """别人的订单不能申请直传。"""
    order = await _create_order(client, publisher)
    resp = await client.post(
        "/uploads/presign",
        json={
            "scope": "order_attachment",
            "order_id": order["id"],
            "filename": "a.png",
            "content_type": _PNG,
            "size": 1234,
        },
        headers=auth_header(booster_user),
    )
    assert resp.status_code == 403, resp.text


async def test_presign_rejects_too_many_attachments(
    client: AsyncClient, db_session, publisher: dict, fake_cos
):
    """已满 5 张时不再签发（避免传完才发现超限）。"""
    from sqlalchemy import update

    from app.models.order import Order

    order = await _create_order(client, publisher)
    await db_session.execute(
        update(Order)
        .where(Order.id == order["id"])
        .values(
            attachments=[
                {
                    "url": f"/uploads/orders/{i}.png",
                    "name": f"{i}.png",
                    "size": 10,
                    "content_type": _PNG,
                }
                for i in range(5)
            ]
        )
    )
    await db_session.commit()

    resp = await client.post(
        "/uploads/presign",
        json={
            "scope": "order_attachment",
            "order_id": order["id"],
            "filename": "a.png",
            "content_type": _PNG,
            "size": 1234,
        },
        headers=auth_header(publisher),
    )
    assert resp.status_code == 400, resp.text
    assert "5张" in resp.json()["detail"]


async def test_presign_returns_key_and_url(
    client: AsyncClient, publisher: dict, fake_cos
):
    order = await _create_order(client, publisher)
    resp = await client.post(
        "/uploads/presign",
        json={
            "scope": "order_attachment",
            "order_id": order["id"],
            "filename": "截图.PNG",
            "content_type": "image/png; charset=binary",
            "size": 1234,
        },
        headers=auth_header(publisher),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["key"].startswith(f"staging/orders/{order['id']}/{publisher['user']['id']}/")
    assert body["key"].endswith(".png")
    assert body["upload_url"].startswith("https://fake-cos.example/")
    assert body["headers"]["Content-Type"] == _PNG


async def test_commit_rejects_foreign_key(
    client: AsyncClient, publisher: dict, fake_cos
):
    order = await _create_order(client, publisher)
    resp = await client.post(
        "/uploads/commit",
        json={
            "scope": "order_attachment",
            "order_id": order["id"],
            "key": "deliveries/abc.png",
            "name": "a.png",
            "content_type": _PNG,
        },
        headers=auth_header(publisher),
    )
    assert resp.status_code == 400, resp.text
    assert "key" in resp.json()["detail"]


async def _staging_key(client, order, publisher, fake_cos):
    if fake_cos.get("key"):
        return fake_cos["key"]
    response = await client.post("/uploads/presign", json={
        "scope": "order_attachment", "order_id": order["id"],
        "filename": "a.png", "content_type": _PNG, "size": len(fake_cos["head"]),
    }, headers=auth_header(publisher))
    assert response.status_code == 200, response.text
    fake_cos["key"] = response.json()["key"]
    return fake_cos["key"]


async def test_commit_rejects_missing_object(
    client: AsyncClient, publisher: dict, fake_cos
):
    fake_cos["exists"] = False
    order = await _create_order(client, publisher)
    resp = await client.post(
        "/uploads/commit",
        json={
            "scope": "order_attachment",
            "order_id": order["id"],
            "key": await _staging_key(client, order, publisher, fake_cos),
            "name": "a.png",
            "content_type": _PNG,
        },
        headers=auth_header(publisher),
    )
    assert resp.status_code == 400, resp.text
    assert "未找到" in resp.json()["detail"]


async def test_commit_rejects_oversized_object(
    client: AsyncClient, publisher: dict, fake_cos
):
    fake_cos["size"] = 11 * 1024 * 1024
    order = await _create_order(client, publisher)
    resp = await client.post(
        "/uploads/commit",
        json={
            "scope": "order_attachment",
            "order_id": order["id"],
            "key": await _staging_key(client, order, publisher, fake_cos),
            "name": "a.png",
            "content_type": _PNG,
        },
        headers=auth_header(publisher),
    )
    assert resp.status_code == 400, resp.text
    assert "10MB" in resp.json()["detail"]


async def test_commit_rejects_type_mismatch(
    client: AsyncClient, publisher: dict, fake_cos
):
    fake_cos["content_type"] = "application/pdf"
    order = await _create_order(client, publisher)
    resp = await client.post(
        "/uploads/commit",
        json={
            "scope": "order_attachment",
            "order_id": order["id"],
            "key": await _staging_key(client, order, publisher, fake_cos),
            "name": "a.png",
            "content_type": _PNG,
        },
        headers=auth_header(publisher),
    )
    assert resp.status_code == 400, resp.text
    assert "类型不匹配" in resp.json()["detail"]


async def test_commit_appends_attachment(
    client: AsyncClient, publisher: dict, fake_cos
):
    order = await _create_order(client, publisher)
    resp = await client.post(
        "/uploads/commit",
        json={
            "scope": "order_attachment",
            "order_id": order["id"],
            "key": await _staging_key(client, order, publisher, fake_cos),
            "name": "截图.png",
            "content_type": _PNG,
        },
        headers=auth_header(publisher),
    )
    assert resp.status_code == 200, resp.text
    item = resp.json()
    assert item["url"].startswith(f"/uploads/orders/{order['id']}/")
    assert item["size"] == len(fake_cos["head"])
    assert item["content_type"] == _PNG

    detail = await client.get(f"/orders/{order['id']}", headers=auth_header(publisher))
    assert detail.status_code == 200, detail.text
    assert "signature=" in item["url"]
    assert any(a["url"].split("?")[0] == item["url"].split("?")[0] for a in detail.json()["attachments"] or [])


async def test_commit_rejects_non_image_content(
    client: AsyncClient, publisher: dict, fake_cos
):
    """魔数不是 PNG 时拒绝落地，并删除脏对象（直传没过 PIL 解码）。"""
    fake_cos["head"] = b"%PDF-1.7 fake payload"
    fake_cos["size"] = len(fake_cos["head"])
    order = await _create_order(client, publisher)
    resp = await client.post(
        "/uploads/commit",
        json={
            "scope": "order_attachment",
            "order_id": order["id"],
            "key": await _staging_key(client, order, publisher, fake_cos),
            "name": "bad.png",
            "content_type": _PNG,
        },
        headers=auth_header(publisher),
    )
    assert resp.status_code == 400, resp.text
    assert "图片内容无效" in resp.json()["detail"]
    assert await _staging_key(client, order, publisher, fake_cos) in fake_cos["deleted"]


async def test_commit_requires_reservation(client, publisher, fake_cos):
    order = await _create_order(client, publisher)
    response = await client.post("/uploads/commit", json={
        "scope": "order_attachment", "order_id": order["id"],
        "key": f"staging/orders/{order['id']}/{publisher['user']['id']}/{'a' * 32}.png",
        "name": "a.png", "content_type": _PNG,
    }, headers=auth_header(publisher))
    assert response.status_code == 400
    assert "申请未找到" in response.text


async def test_commit_rejects_declared_size_mismatch(client, publisher, fake_cos):
    order = await _create_order(client, publisher)
    key = await _staging_key(client, order, publisher, fake_cos)
    fake_cos["size"] += 1
    response = await client.post("/uploads/commit", json={
        "scope": "order_attachment", "order_id": order["id"],
        "key": key, "name": "a.png", "content_type": _PNG,
    }, headers=auth_header(publisher))
    assert response.status_code == 400
    assert "大小与申请不一致" in response.text


async def test_concurrent_presigns_reserve_at_most_five(client, publisher, fake_cos, db_session):
    import asyncio

    order = await _create_order(client, publisher)
    body = {"scope": "order_attachment", "order_id": order["id"],
            "filename": "a.png", "content_type": _PNG, "size": 100}
    responses = await asyncio.gather(*[
        client.post("/uploads/presign", json=body, headers=auth_header(publisher)) for _ in range(6)
    ])
    assert sorted(r.status_code for r in responses) == [200, 200, 200, 200, 200, 429]
    assert len((await db_session.scalars(select(DirectUpload))).all()) == 5


async def test_user_byte_quota_spans_orders(client, publisher, fake_cos):
    order = await _create_order(client, publisher)
    body = {"scope": "order_attachment", "order_id": order["id"],
            "filename": "a.png", "content_type": _PNG, "size": 10 * 1024 * 1024}
    for _ in range(5):
        response = await client.post("/uploads/presign", json=body, headers=auth_header(publisher))
        assert response.status_code == 200, response.text
    second = await _create_order(client, publisher)
    body.update(order_id=second["id"], size=1)
    response = await client.post("/uploads/presign", json=body, headers=auth_header(publisher))
    assert response.status_code == 429


async def test_expired_cleanup_retries_and_keeps_quota_on_failure(client, publisher, fake_cos, db_session, monkeypatch):
    order = await _create_order(client, publisher)
    key = await _staging_key(client, order, publisher, fake_cos)
    row = await db_session.get(DirectUpload, key)
    now = direct_upload_service.utcnow()
    row.expires_at = now - timedelta(seconds=1)
    row.cleanup_after = now + timedelta(seconds=1)
    await db_session.commit()
    response = await client.post("/uploads/commit", json={
        "scope": "order_attachment", "order_id": order["id"],
        "key": key, "name": "a.png", "content_type": _PNG,
    }, headers=auth_header(publisher))
    assert response.status_code == 400 and "过期" in response.text
    assert await direct_upload_service.cleanup_staging(db_session, now=now) == 0
    original_delete = storage_service.delete_for_config

    async def fail(*args):
        raise storage_service.StorageError("retry")

    monkeypatch.setattr(storage_service, "delete_for_config", fail)
    assert await direct_upload_service.cleanup_staging(db_session, now=now + timedelta(seconds=2)) == 0
    assert await db_session.get(DirectUpload, key) is not None
    monkeypatch.setattr(storage_service, "delete_for_config", original_delete)
    assert await direct_upload_service.cleanup_staging(db_session, now=now + timedelta(seconds=63)) == 1
    assert await db_session.get(DirectUpload, key) is None


async def test_inventory_sweeps_old_orphans_and_preserves_new_uploads(fake_cos, db_session, monkeypatch):
    now = direct_upload_service.utcnow()
    objects = [
        {"Key": "staging/legacy.png", "LastModified": (now - timedelta(hours=2)).isoformat() + "Z"},
        {"Key": "staging/new.png", "LastModified": now.isoformat() + "Z"},
    ]
    monkeypatch.setattr(storage_service, "_cos_client", lambda cfg: SimpleNamespace(
        list_objects=lambda **kwargs: {"Contents": objects, "IsTruncated": "false"}))
    await direct_upload_service.cleanup_staging(db_session, now=now)
    assert fake_cos["deleted"] == ["staging/legacy.png"]


def test_real_cos_sdk_signs_exact_length():
    from urllib.parse import parse_qs, urlsplit

    from qcloud_cos import CosConfig, CosS3Client

    client = CosS3Client(CosConfig(Region="ap-guangzhou", SecretId="test", SecretKey="test"))
    first = storage_service._cos_presign_put(client, "test-1250000000", "staging/a.png", _PNG, 600, 7)
    second = storage_service._cos_presign_put(client, "test-1250000000", "staging/a.png", _PNG, 600, 8)
    first_query = parse_qs(urlsplit(first).query)
    second_query = parse_qs(urlsplit(second).query)
    assert "content-length" in first_query["q-header-list"][0].split(";")
    assert first_query["q-signature"] != second_query["q-signature"]


async def test_commit_retry_is_idempotent_and_keeps_replay_reservation(client, publisher, fake_cos, db_session):
    order = await _create_order(client, publisher)
    key = await _staging_key(client, order, publisher, fake_cos)
    body = {"scope": "order_attachment", "order_id": order["id"],
            "key": key, "name": "a.png", "content_type": _PNG}
    first = await client.post("/uploads/commit", json=body, headers=auth_header(publisher))
    second = await client.post("/uploads/commit", json=body, headers=auth_header(publisher))
    assert first.status_code == second.status_code == 200
    assert "signature=" in first.json()["url"]
    assert "signature=" in second.json()["url"]
    assert {**first.json(), "url": first.json()["url"].split("?")[0]} == {
        **second.json(), "url": second.json()["url"].split("?")[0]
    }
    row = await db_session.get(DirectUpload, key)
    assert row is not None and row.committed
    assert row.cleanup_after > row.expires_at


async def test_shared_target_byte_quota_is_enforced(client, publisher, fake_cos, monkeypatch):
    monkeypatch.setattr(direct_upload_service, "MAX_TARGET_BYTES", 5)
    order = await _create_order(client, publisher)
    body = {"scope": "order_attachment", "order_id": order["id"],
            "filename": "a.png", "content_type": _PNG, "size": 3}
    first = await client.post("/uploads/presign", json=body, headers=auth_header(publisher))
    second = await client.post("/uploads/presign", json=body, headers=auth_header(publisher))
    assert first.status_code == 200
    assert second.status_code == 429


async def test_inventory_cursor_survives_delete_failure_and_bucket_switch(fake_cos, db_session, monkeypatch):
    from app.models.direct_upload import UploadTarget

    cfg = await storage_service.get_storage_config(db_session)
    target = await direct_upload_service.register_target(db_session, cfg)
    target.scan_marker = "old-marker"
    target_id = target.id
    await db_session.commit()
    calls = []

    def list_objects(**kwargs):
        calls.append(kwargs)
        return {"Contents": [{"Key": "staging/orphan.png", "LastModified": "2020-01-01T00:00:00Z"}],
                "IsTruncated": "true", "NextMarker": "next-marker"}

    monkeypatch.setattr(storage_service, "_cos_client", lambda cfg: SimpleNamespace(list_objects=list_objects))

    async def local_config(db):
        return storage_service.StorageConfig(mode="LOCAL")

    monkeypatch.setattr(storage_service, "get_storage_config", local_config)
    original_delete = storage_service.delete_for_config

    async def fail(*args):
        raise storage_service.StorageError("retry")

    monkeypatch.setattr(storage_service, "delete_for_config", fail)
    await direct_upload_service.cleanup_staging(db_session)
    target = await db_session.get(UploadTarget, target_id)
    assert target.scan_marker == "old-marker"
    monkeypatch.setattr(storage_service, "delete_for_config", original_delete)
    await direct_upload_service.cleanup_staging(db_session)
    target = await db_session.get(UploadTarget, target_id)
    assert target.scan_marker == "next-marker"
    assert all(call["Bucket"] == cfg.bucket and call["Marker"] == "old-marker" for call in calls)


@pytest.mark.usefixtures("registered_users_are_boosters")
async def test_delivery_presigns_and_accept_follow_user_target_order_lock_order(
    client, admin_user, booster_user, registered_user, fake_cos, db_session, monkeypatch,
):
    """Force the former three-transaction deadlock without timing sleeps.

    Accept A holds User A. B holds the shared delivery Order. A's other-order
    presign attempts User A. Previously that presign held Target first, so
    resuming accept and B closed Order -> Target -> User -> Order.
    """
    import asyncio
    from contextvars import ContextVar

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.api.endpoints import uploads

    shared = await _create_order(client, admin_user, max_claims=3)
    other = await _create_order(client, admin_user, max_claims=3)
    for order, booster in ((shared, registered_user), (other, booster_user)):
        response = await client.put(f"/orders/{order['id']}/accept", headers=auth_header(booster))
        assert response.status_code == 200, response.text
    cfg = await storage_service.get_storage_config(db_session)
    await direct_upload_service.register_target(db_session, cfg)
    await db_session.commit()

    actor = ContextVar("upload_lock_test_actor", default="")
    accept_has_user = asyncio.Event()
    accept_may_continue = asyncio.Event()
    accept_attempts_order = asyncio.Event()
    b_has_order = asyncio.Event()
    b_may_continue = asyncio.Event()
    a_presign_attempts_user = asyncio.Event()
    b_presign_attempts_user = asyncio.Event()
    locks = {"a_presign": [], "b_presign": []}
    original_execute = AsyncSession.execute
    original_scalar = AsyncSession.scalar
    original_load_claim = uploads._load_claim_for_delivery

    async def observe(session, statement, operation, *args, **kwargs):
        name = actor.get()
        locking = getattr(statement, "_for_update_arg", None) is not None
        sql = str(statement) if locking else ""
        table = next((t for t in ("users", "upload_targets", "orders") if f"FROM {t}" in sql), None)
        if name == "a_presign" and table == "users":
            a_presign_attempts_user.set()
        if name == "b_presign" and table == "users":
            b_presign_attempts_user.set()
        if name == "accept" and table == "orders":
            accept_attempts_order.set()
        result = await operation(session, statement, *args, **kwargs)
        if name in locks and table:
            locks[name].append(table)
        if name == "accept" and table == "users":
            accept_has_user.set()
            await accept_may_continue.wait()
        return result

    async def execute(session, statement, *args, **kwargs):
        return await observe(session, statement, original_execute, *args, **kwargs)

    async def scalar(session, statement, *args, **kwargs):
        return await observe(session, statement, original_scalar, *args, **kwargs)

    async def load_claim(*args, **kwargs):
        result = await original_load_claim(*args, **kwargs)
        if actor.get() == "b_presign":
            b_has_order.set()
            await b_may_continue.wait()
        return result

    async def request(name, method, url, **kwargs):
        token = actor.set(name)
        try:
            return await client.request(method, url, **kwargs)
        finally:
            actor.reset(token)

    def body(order):
        return {"scope": "delivery_attachment", "order_id": order["id"],
                "filename": "a.png", "content_type": _PNG, "size": len(fake_cos["head"])}

    monkeypatch.setattr(AsyncSession, "execute", execute)
    monkeypatch.setattr(AsyncSession, "scalar", scalar)
    monkeypatch.setattr(uploads, "_load_claim_for_delivery", load_claim)
    tasks = []
    try:
        tasks.append(asyncio.create_task(request("accept", "PUT", f"/orders/{shared['id']}/accept",
                                                 headers=auth_header(booster_user))))
        await asyncio.wait_for(accept_has_user.wait(), 10)
        tasks.append(asyncio.create_task(request("b_presign", "POST", "/uploads/presign",
                                                 json=body(shared), headers=auth_header(registered_user))))
        await asyncio.wait_for(b_presign_attempts_user.wait(), 10)
        tasks.append(asyncio.create_task(request("a_presign", "POST", "/uploads/presign",
                                                 json=body(other), headers=auth_header(booster_user))))
        await asyncio.wait_for(a_presign_attempts_user.wait(), 10)
        accept_may_continue.set()
        await asyncio.wait_for(accept_attempts_order.wait(), 10)
        await asyncio.wait_for(b_has_order.wait(), 10)
        b_may_continue.set()
        responses = await asyncio.wait_for(asyncio.gather(*tasks), 15)
        assert [r.status_code for r in responses] == [200, 200, 200], [r.text for r in responses]
        phases = {name: [table for index, table in enumerate(trace) if index == 0 or table != trace[index - 1]]
                  for name, trace in locks.items()}
        assert all(trace[:3] == ["users", "upload_targets", "orders"] for trace in phases.values()), phases
        reservations = (await db_session.scalars(select(DirectUpload))).all()
        assert {(r.order_id, r.user_id, r.scope) for r in reservations} == {
            (shared["id"], registered_user["user"]["id"], "delivery_attachment"),
            (other["id"], booster_user["user"]["id"], "delivery_attachment"),
        }
    finally:
        accept_may_continue.set()
        b_may_continue.set()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.usefixtures("registered_users_are_boosters")
async def test_delivery_commits_and_accept_preserve_each_multi_slot_claim(
    client, admin_user, booster_user, registered_user, fake_cos, db_session, monkeypatch,
):
    import asyncio
    from contextvars import ContextVar

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.api.endpoints import uploads
    from app.models.order import OrderClaim

    order = await _create_order(client, admin_user, max_claims=3)
    response = await client.put(f"/orders/{order['id']}/accept", headers=auth_header(booster_user))
    assert response.status_code == 200, response.text
    keys = []
    for _ in range(2):
        response = await client.post("/uploads/presign", json={
            "scope": "delivery_attachment", "order_id": order["id"],
            "filename": "a.png", "content_type": _PNG, "size": len(fake_cos["head"]),
        }, headers=auth_header(booster_user))
        assert response.status_code == 200, response.text
        keys.append(response.json()["key"])

    actor = ContextVar("commit_lock_test_actor", default="")
    first_has_order = asyncio.Event()
    first_may_continue = asyncio.Event()
    second_attempts_order = asyncio.Event()
    accept_attempts_order = asyncio.Event()
    second_attempts_user = asyncio.Event()
    accept_attempts_user = asyncio.Event()
    original_execute = AsyncSession.execute
    original_scalar = AsyncSession.scalar
    original_load_claim = uploads._load_claim_for_delivery

    async def observe(session, statement, operation, *args, **kwargs):
        name = actor.get()
        if getattr(statement, "_for_update_arg", None) is not None:
            sql = str(statement)
            if "FROM users" in sql:
                if name == "second":
                    second_attempts_user.set()
                if name == "accept":
                    accept_attempts_user.set()
            if "FROM orders" in sql:
                if name == "second":
                    second_attempts_order.set()
                if name == "accept":
                    accept_attempts_order.set()
            if name in ("first", "second"):
                assert "FROM upload_targets" not in sql
        return await operation(session, statement, *args, **kwargs)

    async def execute(session, statement, *args, **kwargs):
        return await observe(session, statement, original_execute, *args, **kwargs)

    async def scalar(session, statement, *args, **kwargs):
        return await observe(session, statement, original_scalar, *args, **kwargs)

    async def load_claim(*args, **kwargs):
        result = await original_load_claim(*args, **kwargs)
        if actor.get() == "first":
            first_has_order.set()
            await first_may_continue.wait()
        return result

    async def request(name, method, url, **kwargs):
        token = actor.set(name)
        try:
            return await client.request(method, url, **kwargs)
        finally:
            actor.reset(token)

    def commit_body(key):
        return {"scope": "delivery_attachment", "order_id": order["id"],
                "key": key, "name": "a.png", "content_type": _PNG}

    monkeypatch.setattr(AsyncSession, "execute", execute)
    monkeypatch.setattr(AsyncSession, "scalar", scalar)
    monkeypatch.setattr(uploads, "_load_claim_for_delivery", load_claim)
    tasks = []
    try:
        tasks.append(asyncio.create_task(request("first", "POST", "/uploads/commit",
                                                 json=commit_body(keys[0]), headers=auth_header(booster_user))))
        await asyncio.wait_for(first_has_order.wait(), 10)
        tasks.append(asyncio.create_task(request("second", "POST", "/uploads/commit",
                                                 json=commit_body(keys[1]), headers=auth_header(booster_user))))
        tasks.append(asyncio.create_task(request("accept", "PUT", f"/orders/{order['id']}/accept",
                                                 headers=auth_header(registered_user))))
        await asyncio.wait_for(second_attempts_user.wait(), 10)
        await asyncio.wait_for(accept_attempts_user.wait(), 10)
        first_may_continue.set()
        responses = await asyncio.wait_for(asyncio.gather(*tasks), 15)
        assert second_attempts_order.is_set() and accept_attempts_order.is_set()
        assert [r.status_code for r in responses] == [200, 200, 200], [r.text for r in responses]
        claims = (await db_session.scalars(select(OrderClaim).where(OrderClaim.order_id == order["id"]))).all()
        by_user = {claim.booster_id: claim for claim in claims}
        attachments = by_user[booster_user["user"]["id"]].delivery_attachments
        assert len(attachments) == 2
        assert all("signature=" in r.json()["url"] for r in responses[:2])
        assert {item["url"] for item in attachments} == {
            responses[0].json()["url"].split("?")[0],
            responses[1].json()["url"].split("?")[0],
        }
        assert not by_user[registered_user["user"]["id"]].delivery_attachments
    finally:
        first_may_continue.set()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
