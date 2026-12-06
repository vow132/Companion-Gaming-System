"""/metrics：路由模板标签、后台任务计数。"""

import pytest

from app.core.metrics import JOB_RUNS, track_job


async def test_metrics_use_route_templates(client, raw_client, admin_user, monkeypatch):
    from tests.conftest import auth_header
    from app.core.config import settings
    monkeypatch.setattr(settings, "METRICS_TOKEN", "metrics-test-token")

    await client.get("/orders/999999", headers=auth_header(admin_user))
    assert (await raw_client.get("http://test/metrics")).status_code == 403
    resp = await raw_client.get("http://test/metrics", headers={"Authorization": "Bearer metrics-test-token"})
    assert resp.status_code == 200
    text = resp.text
    assert "http_requests_total" in text
    # 路由模板而不是原始路径（避免每个订单 ID 一个标签）
    assert 'route="/api/v1/orders/{order_id}"' in text
    assert "/orders/999999" not in text
    assert "db_pool_checked_out" in text


async def test_track_job_counts_ok_and_error():
    before_ok = JOB_RUNS.labels("unit_job", "ok")._value.get()
    before_err = JOB_RUNS.labels("unit_job", "error")._value.get()
    async with track_job("unit_job"):
        pass
    with pytest.raises(RuntimeError):
        async with track_job("unit_job"):
            raise RuntimeError("boom")
    assert JOB_RUNS.labels("unit_job", "ok")._value.get() == before_ok + 1
    assert JOB_RUNS.labels("unit_job", "error")._value.get() == before_err + 1
