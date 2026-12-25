"""Render the real Compose model to validate scheduler and restore topology."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from textwrap import dedent

import pytest

ROOT = Path(__file__).resolve().parents[2]


def compose_command():
    override = os.environ.get("COMPOSE_VALIDATION_BIN")
    local = ROOT / ".work/tools/docker-compose.exe"
    if override:
        return [override]
    if local.exists():
        return [str(local)]
    if shutil.which("docker"):
        return ["docker", "compose"]
    if shutil.which("docker-compose"):
        return ["docker-compose"]
    pytest.skip("Docker Compose CLI unavailable")


def render(*, restore=False, development=False, override=None):
    command = compose_command() + ["-f", str(ROOT / "docker-compose.yml")]
    if development:
        command += ["-f", str(ROOT / "docker-compose.dev.yml")]
    if override is not None:
        command += ["-f", str(override)]
    if restore:
        command += ["--profile", "restore-drill"]
    env = {
        **os.environ,
        "MYSQL_ROOT_PASSWORD": "compose-validation-only",
        "MYSQL_PASSWORD": "compose-validation-only",
        "REDIS_PASSWORD": "compose-validation-only",
        "BACKEND_CORS_ORIGINS": "https://compose.example.com",
        "SECRET_KEY": "compose-validation-only-secret-key",
        "DATA_ENCRYPTION_KEYS": "compose-validation-only-key",
        "DB_READ_URL": "",
        "BACKEND_IMAGE": "test-backend:local",
        "FRONTEND_IMAGE": "test-frontend:local",
    }
    result = subprocess.run(
        command + ["config", "--format", "json"],
        cwd=ROOT,
        env=env,
        check=True,
        text=True,
        capture_output=True,
        timeout=30,
    )
    return json.loads(result.stdout)["services"]


def test_default_stack_isolates_scheduler_and_excludes_restore_database():
    services = render()
    assert set(services) == {"db", "redis", "backend", "scheduler", "frontend"}
    web, scheduler = services["backend"], services["scheduler"]
    assert web["environment"]["ENABLE_BACKGROUND_TASKS"] == "false"
    assert scheduler["environment"]["ENABLE_BACKGROUND_TASKS"] == "true"
    assert scheduler["command"] == ["python", "-m", "scripts.scheduler_worker"]
    assert scheduler["environment"]["WEB_CONCURRENCY"] == "1"
    assert scheduler["environment"]["PROMETHEUS_MULTIPROC_DIR"] == ""
    assert scheduler["image"] == web["image"]
    assert scheduler["depends_on"]["backend"]["condition"] == "service_healthy"
    assert scheduler["healthcheck"]["test"][0] == "CMD"


def test_explicit_restore_profile_preserves_reader_and_socket_dependencies():
    services = render(restore=True)
    assert {"restore-db", "restore-reader-init", "restore-drill"} <= services.keys()
    restore = services["restore-drill"]
    assert restore["depends_on"]["restore-reader-init"]["condition"] == "service_completed_successfully"
    assert services["restore-db"]["network_mode"] == "none"


def test_development_stack_builds_scheduler_from_the_same_local_source():
    services = render(development=True)
    assert "frontend-dev" in services
    assert services["scheduler"]["build"]["context"] == services["backend"]["build"]["context"]
    assert services["scheduler"]["environment"]["DEBUG"] == "true"
    assert services["backend"]["environment"]["ENABLE_BACKGROUND_TASKS"] == "false"


def test_ci_stack_uses_local_scheduler_image_and_shared_mail_relay(tmp_path):
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    match = re.search(r"cat > docker-compose.override.yml <<'YML'\n(.*?)\n[ \t]+YML", workflow, re.S)
    assert match is not None
    override = tmp_path / "ci-compose.override.yml"
    override.write_text(dedent(match.group(1)) + "\n", encoding="utf-8")
    services = render(restore=True, override=override)
    for service in ("backend", "scheduler", "frontend"):
        assert services[service]["pull_policy"] == "never"
    assert services["scheduler"]["image"] == services["backend"]["image"]
    assert services["scheduler"]["environment"]["SMTP_INTERNAL_RELAY"] == "mailpit:1025"
    assert services["backend"]["environment"]["SMTP_INTERNAL_RELAY"] == "mailpit:1025"


def bash_command():
    override = os.environ.get("BASH_VALIDATION_BIN")
    native_git = Path(r"C:\Program Files\Git\bin\bash.exe")
    if override:
        return override
    if native_git.exists():
        return str(native_git)
    if shutil.which("bash"):
        return shutil.which("bash")
    pytest.skip("Bash unavailable")


@pytest.mark.parametrize("restore_enabled, old_containers", [("false", True), ("false", False), ("true", True)])
def test_deployment_stops_only_disabled_project_restore_containers(tmp_path, restore_enabled, old_containers):
    source = (ROOT / "scripts/deploy-production.sh").read_text(encoding="utf-8")
    assert 'project=companion-gaming-system' in source
    assert 'compose=(docker compose --project-name "$project"' in source
    start = source.index("if [[ $restore_enabled == false ]]; then")
    shutdown = source[start:source.index("\nif already_healthy; then", start)]
    call_log = tmp_path / "docker-calls.txt"
    script = """
set -euo pipefail
project=companion-gaming-system
compose=(docker compose --project-name "$project")
docker() {
    printf '%s\n' "$*" >> "$CALL_LOG"
    if [[ "$*" == *'ps --all --quiet'* && $OLD_CONTAINERS == true ]]; then
        case "$*" in
            *restore-drill) printf '%s\n' old-drill-one old-drill-two ;;
            *restore-db) printf '%s\n' old-restore-db ;;
            *) exit 2 ;;
        esac
    fi
}
""" + shutdown
    subprocess.run([bash_command(), "-c", script], cwd=ROOT, check=True, capture_output=True, text=True,
                   env={**os.environ, "CALL_LOG": str(call_log).replace("\\", "/"),
                        "restore_enabled": restore_enabled, "OLD_CONTAINERS": str(old_containers).lower()}, timeout=30)
    calls = call_log.read_text(encoding="utf-8").splitlines() if call_log.exists() else []
    if restore_enabled == "true":
        assert calls == []
        return
    queries = [call for call in calls if "ps --all --quiet" in call]
    assert len(queries) == 2
    assert all(call.startswith("compose --project-name companion-gaming-system ") for call in queries)
    stops = [call for call in calls if "stop --timeout" in call]
    restarts = [call for call in calls if call.startswith("update ")]
    expected = ["old-drill-one", "old-drill-two", "old-restore-db"] if old_containers else []
    assert stops == ["compose --project-name companion-gaming-system stop --timeout 45 restore-drill restore-db"]
    assert restarts == [f"update --restart=no {container}" for container in expected]
    assert all(not call.startswith(("rm ", "volume ")) for call in calls)


def test_warm_mode_exits_before_restore_shutdown_and_script_is_valid_bash():
    path = ROOT / "scripts/deploy-production.sh"
    source = path.read_text(encoding="utf-8")
    start = source.index("if [[ $mode == warm ]]; then")
    warm_branch = source[start:source.index("\nfi\n", start)]
    assert "exec timeout" in warm_branch
    assert "stop --timeout" not in warm_branch
    stop = source.index("if [[ $restore_enabled == false ]]; then")
    assert stop > source.index("\nfi\n", start)
    assert stop < source.index("if already_healthy; then")
    subprocess.run([bash_command(), "-n", str(path)], check=True, capture_output=True, text=True, timeout=30)
