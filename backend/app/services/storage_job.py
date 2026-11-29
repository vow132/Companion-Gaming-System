"""Process-shared task ownership and progress, alongside the upload volume it protects."""
import json
import os
from pathlib import Path
from uuid import uuid4

from app.core.config import settings


CONTROL_DIR = ".storage-jobs"


def _directory() -> Path:
    path = Path(settings.UPLOAD_DIR) / CONTROL_DIR
    path.mkdir(parents=True, exist_ok=True)
    return path


def try_lock():
    """Hold until the job ends. The OS releases the lock if its worker dies."""
    handle = (_directory() / "active.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, BlockingIOError):
        handle.close()
        return None
    return handle


def save(kind: str, state: dict) -> None:
    path = _directory() / f"{kind}.json"
    temporary = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def status(kind: str) -> dict:
    try:
        state = json.loads((_directory() / f"{kind}.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if state.get("running"):
        lock = try_lock()
        if lock is not None:
            lock.close()
            state["running"] = False
            state["last_error"] = "后台任务已中断，可重新启动"
    return state


def ask_pause() -> None:
    (_directory() / "pause").touch()


def clear_pause() -> None:
    (_directory() / "pause").unlink(missing_ok=True)


def should_pause() -> bool:
    return (_directory() / "pause").exists()
