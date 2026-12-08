"""Standalone read-only operations contract: run with pytest --noconftest."""

import asyncio
import hashlib
import importlib.util
import json
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _module(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


preflight = _module("production-preflight")
signatures = _module("cos-signature-preflight")
FINGERPRINT = "AB" * 20
OLD_KEY = "AKID-old-public-identity"
OLD_HASH = hashlib.sha256(OLD_KEY.encode()).hexdigest()


def legacy(**overrides):
    return {
        "version": 1,
        "status": "OBSERVED",
        "observed_at": datetime.now(UTC).isoformat(),
        "keys": [{"key_id_hash": OLD_HASH, "legacy_long_lived": 1}],
        **overrides,
    }


def inventory(**overrides):
    return {
        "observed_at": datetime.now(UTC).isoformat(),
        "old_key_id_hashes": [OLD_HASH],
        "keys": [{"secret_id": OLD_KEY, "status": "Inactive"}],
        **overrides,
    }


@pytest.mark.parametrize(
    "evidence,status",
    [
        (None, "UNKNOWN"),
        (inventory(keys=[{"secret_id": OLD_KEY, "status": "Active"}]), "FAIL"),
        (inventory(), "PASS"),
        (inventory(keys=[]), "UNKNOWN"),
        (inventory(keys=[{"secret_id": OLD_KEY, "status": "Deleted"}]), "UNKNOWN"),
        (
            inventory(keys=[{"secret_id": OLD_KEY, "status": "Active"}, {"secret_id": OLD_KEY, "status": "Inactive"}]),
            "UNKNOWN",
        ),
        (inventory(observed_at=(datetime.now(UTC) - timedelta(hours=2)).isoformat()), "UNKNOWN"),
        (inventory(observed_at="2026-12-06T01:00:00"), "UNKNOWN"),
        (inventory(old_key_id_hashes=["not-a-hash"]), "UNKNOWN"),
        (inventory(old_key_id_hashes=None), "UNKNOWN"),
    ],
)
def test_cam_status_needs_recent_explicit_unambiguous_evidence(evidence, status):
    actual, detail = preflight.cos_status(legacy(), evidence)
    assert actual == status
    assert OLD_KEY not in json.dumps(detail)


@pytest.mark.parametrize(
    "report",
    [
        {"status": "UNKNOWN"},
        legacy(keys=[{"key_id_hash": None, "legacy_long_lived": 1}]),
        legacy(keys=[{"key_id_hash": OLD_HASH, "legacy_long_lived": "1"}]),
        legacy(unparsed_private_records=1),
        legacy(observed_at=(datetime.now(UTC) - timedelta(hours=2)).isoformat()),
    ],
)
def test_incomplete_signature_report_cannot_prove_old_credentials_disabled(report):
    assert preflight.cos_status(report, inventory())[0] == "UNKNOWN"


def test_empty_cache_does_not_hide_confirmed_old_active_key():
    assert (
        preflight.cos_status(legacy(keys=[]), inventory(keys=[{"secret_id": OLD_KEY, "status": "Active"}]))[0] == "FAIL"
    )
    unconfirmed = inventory()
    del unconfirmed["old_key_id_hashes"]
    assert preflight.cos_status(legacy(keys=[]), unconfirmed)[0] == "UNKNOWN"


@pytest.mark.parametrize(
    "owner,mode,parent_mode,parent_symlink,expected",
    [
        (0, 0o600, 0o755, False, True),
        (1000, 0o600, 0o755, False, False),
        (0, 0o640, 0o755, False, False),
        (0, 0o600, 0o777, False, False),
        (0, 0o600, 0o755, True, False),
    ],
)
def test_custody_requires_root_exact_mode_and_trusted_parent_chain(
    tmp_path, monkeypatch, owner, mode, parent_mode, parent_symlink, expected
):
    target = tmp_path / "backup-recipient"

    def metadata(path):
        if path == target:
            return SimpleNamespace(st_uid=owner, st_mode=stat.S_IFREG | mode)
        kind = stat.S_IFLNK if parent_symlink and path == tmp_path else stat.S_IFDIR
        return SimpleNamespace(st_uid=0, st_mode=kind | parent_mode)

    monkeypatch.setattr(preflight.Path, "lstat", metadata)
    assert preflight.safe_root_path(target, 0o600) is expected


def _gpg_listing(fingerprint=FINGERPRINT, validity="-", expiry="", capability="e"):
    fields = ["pub", validity, "2048", "1", "KEYID", "1", expiry, "", "", "", "", capability, ""]
    return ":".join(fields) + "\nfpr:::::::::" + fingerprint + ":\n"


@pytest.mark.parametrize(
    "listing,ok",
    [
        (_gpg_listing(), True),
        (_gpg_listing("CD" * 20), False),
        (_gpg_listing(validity="r"), False),
        (_gpg_listing(expiry="1"), False),
        (_gpg_listing(capability="E"), False),
        ("pub:malformed", False),
    ],
)
def test_gpg_reads_temporary_public_copy_and_checks_identity_and_encryption(tmp_path, monkeypatch, listing, ok):
    keyring = tmp_path / "keyring"
    keyring.mkdir()
    (keyring / "pubring.kbx").write_bytes(b"public-keyring")
    before = {path.name: path.read_bytes() for path in keyring.iterdir()}
    monkeypatch.setattr(preflight, "safe_root_path", lambda *args, **kwargs: True)

    def fake_gpg(command, **kwargs):
        temporary = Path(command[command.index("--homedir") + 1])
        assert temporary != keyring
        assert (temporary / "pubring.kbx").read_bytes() == b"public-keyring"
        assert "--no-options" in command and "--no-autostart" in command and "--list-keys" in command
        assert not any(action in command for action in ("--import", "--encrypt", "--delete-key"))
        (temporary / "trustdb.gpg").write_bytes(b"only-temporary")
        return SimpleNamespace(returncode=0, stdout=listing)

    monkeypatch.setattr(preflight.subprocess, "run", fake_gpg)
    assert preflight.inspect_public_keyring(keyring, FINGERPRINT)[0] is ok
    assert {path.name: path.read_bytes() for path in keyring.iterdir()} == before


def test_server_private_key_material_is_rejected_without_launching_gpg(tmp_path, monkeypatch):
    secret = tmp_path / "private-keys-v1.d"
    secret.mkdir()
    (secret / "private.key").write_bytes(b"do-not-read-or-export")
    monkeypatch.setattr(preflight.subprocess, "run", lambda *args, **kwargs: pytest.fail("GPG must not launch"))
    assert preflight.inspect_public_keyring(tmp_path, FINGERPRINT) == (False, "secret-key-material-present")


def test_manifest_is_reviewed_script_bytes_and_invalid_json_is_sanitized(tmp_path, capsys):
    result = preflight.manifest(ROOT)
    assert (
        result["scripts"]["deploy-production.sh"]
        == hashlib.sha256((ROOT / "scripts" / "deploy-production.sh").read_bytes()).hexdigest()
    )
    assert preflight.manifest_scripts(result) == result["scripts"]
    bad = tmp_path / "bad.json"
    bad.write_text('{"private-password-do-not-print":', encoding="utf-8")
    assert preflight.main(["--deploy-command", "/wrong", "--expected-manifest", str(bad)]) == 2
    output = capsys.readouterr().out
    assert json.loads(output)["status"] == "UNKNOWN"
    assert "private-password" not in output


def test_platform_without_posix_permissions_does_not_report_pass(tmp_path, capsys, monkeypatch):
    manifest = tmp_path / "expected.json"
    manifest.write_text(json.dumps(preflight.manifest(ROOT)))
    monkeypatch.setattr(preflight, "platform_supported", lambda: False)
    assert preflight.main(["--deploy-command", "/discovered/command", "--expected-manifest", str(manifest)]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "UNKNOWN"


def test_installed_script_mismatch_is_reported_without_running_it(tmp_path, capsys, monkeypatch):
    manifest = tmp_path / "expected.json"
    manifest.write_text(
        json.dumps(
            {"version": 1, "algorithm": "sha256", "scripts": {name: "a" * 64 for name in preflight.SCRIPT_NAMES}}
        )
    )
    monkeypatch.setattr(preflight, "platform_supported", lambda: True)
    monkeypatch.setattr(preflight, "safe_root_path", lambda *args, **kwargs: True)
    monkeypatch.setattr(preflight, "digest", lambda *args: "b" * 64)
    monkeypatch.setattr(
        preflight.subprocess, "run", lambda *args, **kwargs: pytest.fail("Installed scripts must never execute")
    )
    assert (
        preflight.main(
            ["--base", str(tmp_path), "--deploy-command", "/discovered/command", "--expected-manifest", str(manifest)]
        )
        == 2
    )
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "FAIL"
    for check in result["checks"][:3]:
        assert check["status"] == "FAIL" and check["actual_sha256"] == "b" * 64 and check["expected_sha256"] == "a" * 64


@pytest.mark.parametrize("expected_fingerprint,status", [(FINGERPRINT, "PASS"), (None, "UNKNOWN"), ("CD" * 20, "FAIL")])
def test_preflight_reports_installed_hash_and_independent_fingerprint_without_writes(
    tmp_path, monkeypatch, capsys, expected_fingerprint, status
):
    scripts = {name: "a" * 64 for name in preflight.SCRIPT_NAMES}
    manifest = tmp_path / "expected.json"
    manifest.write_text(json.dumps({"version": 1, "algorithm": "sha256", "scripts": scripts}))
    recipient = tmp_path / "backup-recipient"
    recipient.write_text(FINGERPRINT + "\n")
    keyring = tmp_path / "backup-keyring"
    keyring.mkdir()
    cam = tmp_path / "cam.json"
    cam.write_text(json.dumps(inventory()))
    cos = tmp_path / "cos.json"
    cos.write_text(json.dumps(legacy()))
    before = {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    monkeypatch.setattr(preflight, "platform_supported", lambda: True)
    monkeypatch.setattr(preflight, "safe_root_path", lambda *args, **kwargs: True)
    monkeypatch.setattr(preflight, "digest", lambda path: "a" * 64)
    monkeypatch.setattr(preflight, "inspect_public_keyring", lambda *args: (True, "public-encryption-key-checked"))
    args = [
        "--base",
        str(tmp_path),
        "--deploy-command",
        "/discovered/forced-command",
        "--expected-manifest",
        str(manifest),
        "--legacy-cos-report",
        str(cos),
        "--cos-inventory",
        str(cam),
    ]
    if expected_fingerprint is not None:
        args += ["--expected-backup-fingerprint", expected_fingerprint]
    code = preflight.main(args)
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == status and code == (0 if status == "PASS" else 2)
    installed = next(check for check in result["checks"] if check["check"] == "deploy-production.sh")
    assert (
        installed["installed_path"] == "/discovered/forced-command"
        and installed["actual_sha256"] == scripts["deploy-production.sh"]
    )
    assert before == {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}


@pytest.mark.parametrize(
    "query",
    ["q-ak=a&q-ak=b&q-sign-time=1;2000000000", "q-ak=a&q-sign-time=nan;inf", "q-ak=a&q-sign-time=20;10", "q-ak=a"],
)
def test_ambiguous_or_malformed_cos_signature_is_unknown(query):
    assert signatures.signature_metadata("https://private.invalid/object?" + query) is None


def test_cos_export_hashes_identity_and_uses_actual_signature_expiry():
    groups = {}
    now = 1_800_000_000
    url = f"https://private.invalid/private-object?q-ak={OLD_KEY}&q-sign-time={now};{now + 86400}&q-signature=private-signature"
    assert signatures.record_signature(groups, "uploads/chat/private-object", url, now) == 0
    assert groups[OLD_HASH]["max_expires_at"] == now + 86400
    assert groups[OLD_HASH]["legacy_long_lived"] == 1
    assert signatures.record_signature(groups, "products/public-object", "invalid", now) == 0
    assert signatures.record_signature(groups, "orders/private-object", "invalid", now) == 1
    assert signatures.record_signature(groups, "chat/private-object", url, now + 86400) == 0
    output = json.dumps(groups)
    assert all(private not in output for private in (OLD_KEY, "private.invalid", "private-object", "private-signature"))


def test_cos_database_commands_are_session_read_only_then_select_only(monkeypatch, capsys):
    import sqlalchemy.ext.asyncio

    monkeypatch.setenv("DB_URL", "mysql+aiomysql://test@127.0.0.1/preflight_fixture")
    monkeypatch.setenv("SECRET_KEY", "preflight-test-key-not-for-production")

    commands = []

    class Connection:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def execute(self, sql):
            commands.append(str(sql))
            assert str(sql).startswith(("SET SESSION TRANSACTION READ ONLY", "SELECT "))
            return SimpleNamespace(first=lambda: SimpleNamespace(storage_mode="COS", cos_secret_id=security.encrypt_text(OLD_KEY)))

        async def stream(self, sql):
            commands.append(str(sql))
            assert str(sql) == "SELECT object_key, url FROM signed_url_cache"

            async def rows():
                if False:
                    yield None

            return rows()

        async def commit(self):
            commands.append("COMMIT")

        async def rollback(self):
            commands.append("ROLLBACK")

    class Engine:
        def connect(self):
            return Connection()

        async def dispose(self):
            commands.append("DISPOSE")

    monkeypatch.setattr(sqlalchemy.ext.asyncio, "create_async_engine", lambda *args, **kwargs: Engine())
    from app.core import security
    asyncio.run(signatures.main())
    assert commands == [
        "SET SESSION TRANSACTION READ ONLY",
        "COMMIT",
        "SELECT storage_mode, cos_secret_id FROM site_settings WHERE id=1",
        "SELECT object_key, url FROM signed_url_cache",
        "ROLLBACK",
        "DISPOSE",
    ]
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "OBSERVED" and result["current_key_id_hash"] == OLD_HASH
    assert result["current_key_id_status"] == "OBSERVED"
    assert OLD_KEY not in json.dumps(result)
    monkeypatch.setattr(security, "decrypt_text", lambda value: None)
    asyncio.run(signatures.main())
    unknown = json.loads(capsys.readouterr().out)
    assert unknown["current_key_id_status"] == "UNKNOWN" and unknown["current_key_id_hash"] is None
