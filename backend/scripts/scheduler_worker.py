"""Run periodic jobs separately from the HTTP/WebSocket workers.

Production entry point: python -m scripts.scheduler_worker
"""

import asyncio
import hmac
import logging
import os
import signal
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from app.core.config import settings
from app.core.deployment import _check_deployment_config
from app.core.redis_client import close_redis
from app.db.session import close_db, init_db
from app.services.background_tasks import start_background_tasks, stop_background_tasks

logger = logging.getLogger(__name__)


def configure_single_process_metrics() -> None:
    # prometheus_client selects mmap mode by presence, even for an empty value.
    # This entry point runs one process; remove both aliases before metrics import
    # so container restarts cannot count stale PID files from a previous run.
    os.environ.pop("PROMETHEUS_MULTIPROC_DIR", None)
    os.environ.pop("prometheus_multiproc_dir", None)


def metrics_response(path: str, authorization: str) -> tuple[int, bytes, str]:
    """Keep the API metrics access policy when jobs move to another process."""
    if path != "/metrics":
        return 404, b"Not found", "text/plain"
    supplied = authorization.removeprefix("Bearer ")
    if not settings.METRICS_TOKEN or not hmac.compare_digest(supplied, settings.METRICS_TOKEN):
        return 403, b"Forbidden", "text/plain"
    from app.core.metrics import render

    body, content_type = render()
    return 200, body, content_type


def start_metrics_server() -> ThreadingHTTPServer:
    class MetricsHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            code, body, content_type = metrics_response(self.path, self.headers.get("Authorization", ""))
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("0.0.0.0", 9102), MetricsHandler)
    server.daemon_threads = True
    Thread(target=server.serve_forever, name="scheduler-metrics", daemon=True).start()
    return server


async def _heartbeat_loop(path: Path) -> None:
    while True:
        path.touch()
        await asyncio.sleep(15)


async def run_scheduler(stop_event: asyncio.Event | None = None) -> None:
    _check_deployment_config()
    managed_signals = stop_event is None
    stop_event = stop_event if stop_event is not None else asyncio.Event()
    loop = asyncio.get_running_loop()
    installed = []
    fallback_handlers = {}
    tasks = []
    heartbeat = Path(settings.UPLOAD_DIR) / ".scheduler-heartbeat"
    try:
        if managed_signals:
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    loop.add_signal_handler(sig, stop_event.set)
                    installed.append(sig)
                except NotImplementedError:
                    fallback_handlers[sig] = signal.getsignal(sig)
                    signal.signal(sig, lambda *_args: loop.call_soon_threadsafe(stop_event.set))
        await init_db()
        heartbeat.parent.mkdir(parents=True, exist_ok=True)
        heartbeat.touch()
        tasks = start_background_tasks()
        tasks.append(asyncio.create_task(_heartbeat_loop(heartbeat), name="scheduler:heartbeat"))
        logger.info("Scheduler worker ready; HTTP and WebSocket serving disabled")
        await stop_event.wait()
    finally:
        await stop_background_tasks(tasks)
        heartbeat.unlink(missing_ok=True)
        try:
            await close_redis()
        finally:
            await close_db()
        for sig in installed:
            with suppress(NotImplementedError):
                loop.remove_signal_handler(sig)
        for sig, handler in fallback_handlers.items():
            signal.signal(sig, handler)
        logger.info("Scheduler worker stopped")


if __name__ == "__main__":
    configure_single_process_metrics()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    _check_deployment_config()
    metrics_server = start_metrics_server()
    try:
        asyncio.run(run_scheduler())
    finally:
        metrics_server.shutdown()
        metrics_server.server_close()
