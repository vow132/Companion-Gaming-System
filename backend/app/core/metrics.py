"""Prometheus 指标（/metrics，只在容器内网可达，nginx 不转发）。

多 worker：设置 PROMETHEUS_MULTIPROC_DIR 时用 prometheus_client 的多进程模式，
各 worker 写各自的 mmap 文件，/metrics 汇总（docker-entrypoint 启动前清空该目录）。

指标：
- http_requests_total{method,route,status} / http_request_duration_seconds{method,route}
  route 用路由模板（/orders/{order_id}），不用原始路径，避免标签爆炸；
- db_pool_checked_out / db_pool_size：连接池占用（池满是最常见的故障前兆）；
- ws_connections：当前 WebSocket 连接数；
- background_job_runs_total{job,result} / background_job_duration_seconds{job}；
- new_order_broadcast_pushed_total：新单实时推送人次。
"""

from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

_MULTIPROC = bool(os.environ.get("PROMETHEUS_MULTIPROC_DIR"))
if _MULTIPROC:
    # 入口脚本会清空并创建该目录；但不走入口脚本的启动方式（开发环境的
    # uvicorn --reload、docker compose run backend python ...）也必须能用，
    # 否则下面创建无标签 Gauge 时就会因目录不存在而导入失败。
    os.makedirs(os.environ["PROMETHEUS_MULTIPROC_DIR"], exist_ok=True)

HTTP_REQUESTS = Counter(
    "http_requests_total", "HTTP requests", ["method", "route", "status"]
)
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
DB_POOL_CHECKED_OUT = Gauge(
    "db_pool_checked_out", "DB connections in use", multiprocess_mode="livesum"
)
DB_POOL_SIZE = Gauge(
    "db_pool_size", "DB pool size (excl. overflow)", multiprocess_mode="livesum"
)
WS_CONNECTIONS = Gauge(
    "ws_connections", "Open WebSocket connections", multiprocess_mode="livesum"
)
JOB_RUNS = Counter(
    "background_job_runs_total", "Background job runs", ["job", "result"]
)
JOB_DURATION = Histogram(
    "background_job_duration_seconds",
    "Background job duration",
    ["job"],
    buckets=(0.1, 0.5, 1, 5, 15, 60, 300, 900, 3600),
)
BROADCAST_PUSHED = Counter(
    "new_order_broadcast_pushed_total", "Realtime new-order pushes (recipients)"
)


def render() -> tuple[bytes, str]:
    """生成 /metrics 输出（多进程模式下汇总所有 worker）。"""
    _sample_pool()
    if _MULTIPROC:
        from prometheus_client import multiprocess

        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return generate_latest(registry), CONTENT_TYPE_LATEST
    return generate_latest(), CONTENT_TYPE_LATEST


def _sample_pool() -> None:
    try:
        from app.db.session import engine

        pool = engine.pool
        DB_POOL_CHECKED_OUT.set(pool.checkedout())
        DB_POOL_SIZE.set(pool.size())
    except Exception:  # noqa: BLE001 - 指标采样不能影响服务
        pass


@asynccontextmanager
async def track_job(name: str):
    """记录后台任务的耗时与成败：async with track_job("payout_scan"): ..."""
    started = time.perf_counter()
    try:
        yield
    except BaseException as exc:
        import asyncio

        if not isinstance(exc, asyncio.CancelledError):
            JOB_RUNS.labels(name, "error").inc()
        raise
    else:
        JOB_RUNS.labels(name, "ok").inc()
    finally:
        JOB_DURATION.labels(name).observe(time.perf_counter() - started)


class MetricsMiddleware:
    """纯 ASGI 中间件：按路由模板记录请求数与耗时（WebSocket 不计入）。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope.get("path") == "/metrics":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status_holder = {"code": 500}

        async def send_wrapper(message) -> None:
            if message["type"] == "http.response.start":
                status_holder["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            route = scope.get("route")
            # Included FastAPI routers keep their local route and the full matched template separately.
            effective = scope.get("fastapi", {}).get("effective_route_context")
            template = getattr(effective, "path_format", None) or getattr(route, "path", None) or "unmatched"
            if scope.get("path", "").startswith("/uploads/"):
                template = "/uploads/*"
            method = scope.get("method", "GET")
            HTTP_REQUESTS.labels(method, template, str(status_holder["code"])).inc()
            HTTP_LATENCY.labels(method, template).observe(time.perf_counter() - started)
