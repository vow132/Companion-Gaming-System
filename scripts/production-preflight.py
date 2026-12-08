"""Read-only checks for externally installed deployment code and backup custody.

Production files and cloud credentials are never changed. GPG inspects a temporary
copy containing public keyrings only. Missing evidence remains UNKNOWN.
"""
# ruff: noqa: UP017 -- The host entry point supports Python 3.10 as well as 3.12.

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_NAMES = ("deploy-production.sh", "offsite-backup.sh", "warm-production-layers.py")
SHA256 = re.compile(r"[a-f0-9]{64}")
FINGERPRINT = re.compile(r"[A-F0-9]{40}")


def platform_supported():
    return os.name == "posix"


def digest(path):
    checksum = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def public_key_id(secret_id):
    return hashlib.sha256(secret_id.encode()).hexdigest()


def manifest(root):
    root = Path(root)
    return {
        "version": 1,
        "algorithm": "sha256",
        "scripts": {name: digest(root / "scripts" / name) for name in SCRIPT_NAMES},
    }


def load_json(path):
    """Evidence files are bounded, operator supplied JSON; errors expose no contents."""
    with Path(path).open("r", encoding="utf-8-sig") as source:
        content = source.read(1024 * 1024 + 1)
    if len(content) > 1024 * 1024:
        raise ValueError("evidence-too-large")
    data = json.loads(content)
    if not isinstance(data, dict):
        raise ValueError("evidence-must-be-object")
    return data


def manifest_scripts(data):
    if data.get("version") != 1 or data.get("algorithm") != "sha256":
        raise ValueError("manifest-schema-invalid")
    scripts = data.get("scripts")
    if not isinstance(scripts, dict) or set(scripts) != set(SCRIPT_NAMES):
        raise ValueError("manifest-script-scope-invalid")
    if any(not isinstance(value, str) or not SHA256.fullmatch(value) for value in scripts.values()):
        raise ValueError("manifest-digest-invalid")
    return scripts


def safe_root_path(path, exact_mode=None, directory=False):
    path = Path(path)
    if not path.is_absolute():
        return False
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or info.st_uid != 0:
        return False
    if directory != stat.S_ISDIR(info.st_mode):
        return False
    if not directory and not stat.S_ISREG(info.st_mode):
        return False
    mode = stat.S_IMODE(info.st_mode)
    if exact_mode is not None and mode != exact_mode:
        return False
    if mode & 0o022:
        return False
    for parent in path.absolute().parents:
        item = parent.lstat()
        if stat.S_ISLNK(item.st_mode) or item.st_uid != 0 or stat.S_IMODE(item.st_mode) & 0o022:
            return False
    return True


def inspect_public_keyring(keyring, recipient):
    keyring = Path(keyring)
    secret_dir = keyring / "private-keys-v1.d"
    if secret_dir.is_symlink() or (keyring / "secring.gpg").is_symlink():
        return False, "unsafe-secret-key-material-path"
    if secret_dir.exists() and any(secret_dir.iterdir()):
        return False, "secret-key-material-present"
    if (keyring / "secring.gpg").exists() and (keyring / "secring.gpg").stat().st_size:
        return False, "secret-key-material-present"
    with tempfile.TemporaryDirectory(prefix="companion-preflight-") as temporary:
        os.chmod(temporary, 0o700)
        copied = False
        for name in ("pubring.kbx", "pubring.gpg"):
            source = keyring / name
            if not source.exists():
                continue
            if not safe_root_path(source):
                return False, "unsafe-public-keyring-file"
            target = Path(temporary) / name
            shutil.copyfile(source, target)
            target.chmod(0o600)
            copied = True
        if not copied:
            return False, "public-keyring-missing"
        gpg = "/usr/bin/gpg"
        if not safe_root_path(gpg):
            return False, "trusted-gpg-binary-unavailable"
        result = subprocess.run(
            [
                gpg,
                "--no-options",
                "--homedir",
                temporary,
                "--batch",
                "--no-tty",
                "--no-autostart",
                "--no-auto-check-trustdb",
                "--with-colons",
                "--with-fingerprint",
                "--list-keys",
                recipient,
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if result.returncode:
            return False, "public-key-not-found"
        now = datetime.now(timezone.utc).timestamp()
        fingerprints, primary_ok, encryption = [], False, False
        primary_fingerprint = False
        for line in result.stdout.splitlines():
            fields = line.split(":")
            if fields[0] in ("pub", "sub") and len(fields) < 12:
                return False, "malformed-public-key-metadata"
            if fields[0] == "fpr" and len(fields) < 10:
                return False, "malformed-public-key-metadata"
            if fields[0] == "pub":
                primary_fingerprint = True
                primary_ok = fields[1] not in ("r", "e", "d") and (
                    not fields[6] or (fields[6].isdigit() and int(fields[6]) > now)
                )
            elif fields[0] == "fpr" and primary_fingerprint:
                fingerprints.append(fields[9])
                primary_fingerprint = False
            if fields[0] in ("pub", "sub"):
                usable = fields[1] not in ("r", "e", "d") and (
                    not fields[6] or (fields[6].isdigit() and int(fields[6]) > now)
                )
                # Uppercase E is an aggregate capability and can refer to a
                # subkey; require an actual usable encryption key's lowercase e.
                encryption = encryption or (usable and "e" in fields[11])
        return primary_ok and encryption and fingerprints == [recipient], "public-encryption-key-checked"


def cos_status(legacy, inventory):
    """Assess explicitly supplied CAM evidence; do not infer that keys rotated."""
    if legacy.get("version") != 1 or legacy.get("status") != "OBSERVED":
        return "UNKNOWN", {"reason": "live-signature-report-invalid-or-unavailable"}
    try:
        observed = datetime.fromisoformat(legacy["observed_at"].replace("Z", "+00:00"))
        if observed.tzinfo is None or abs((datetime.now(timezone.utc) - observed).total_seconds()) > 3600:
            return "UNKNOWN", {"reason": "live-signature-report-not-current"}
        rows = legacy["keys"]
        if not isinstance(rows, list) or any(
            not isinstance(row, dict)
            or not isinstance(row.get("key_id_hash"), str)
            or not SHA256.fullmatch(row["key_id_hash"])
            or type(row.get("legacy_long_lived")) is not int
            or row["legacy_long_lived"] < 0
            for row in rows
        ):
            return "UNKNOWN", {"reason": "live-signature-report-invalid"}
        legacy_ids = {item["key_id_hash"] for item in rows if item.get("legacy_long_lived", 0)}
    except (KeyError, TypeError, ValueError, AttributeError):
        return "UNKNOWN", {"reason": "live-signature-report-invalid"}
    if inventory is None:
        return "UNKNOWN", {"reason": "CAM-inventory-not-provided", "known_legacy_keys": len(legacy_ids)}
    if "old_key_id_hashes" not in inventory:
        return "UNKNOWN", {"reason": "historical-key-scope-not-confirmed"}
    try:
        observed = datetime.fromisoformat(inventory["observed_at"].replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError, AttributeError):
        return "UNKNOWN", {"reason": "invalid-CAM-observation-time"}
    if observed.tzinfo is None or abs((datetime.now(timezone.utc) - observed).total_seconds()) > 3600:
        return "UNKNOWN", {"reason": "CAM-inventory-not-current"}
    try:
        old_ids = inventory["old_key_id_hashes"]
        if not isinstance(old_ids, list) or any(
            not isinstance(value, str) or not SHA256.fullmatch(value) for value in old_ids
        ):
            raise ValueError("invalid-historical-key-scope")
        legacy_ids.update(old_ids)
        statuses = {}
        for row in inventory["keys"]:
            if not isinstance(row, dict) or not isinstance(row.get("secret_id"), str) or not row["secret_id"]:
                raise ValueError("invalid-key-id")
            key_hash = public_key_id(row["secret_id"])
            if row.get("status") not in ("Active", "Inactive") or key_hash in statuses:
                raise ValueError("ambiguous-key-status")
            statuses[key_hash] = row["status"]
    except (KeyError, TypeError, ValueError):
        return "UNKNOWN", {"reason": "CAM-inventory-invalid-or-ambiguous"}
    active = sorted(key for key in legacy_ids if statuses.get(key) == "Active")
    unknown = sorted(key for key in legacy_ids if statuses.get(key) != "Inactive" and key not in active)
    detail = {
        "evidence": "operator-supplied-CAM-read-only-export",
        "active_old_key_hashes": active,
        "unconfirmed_old_key_hashes": unknown,
        "known_legacy_keys": len(legacy_ids),
    }
    incomplete_signatures = legacy.get("unparsed_private_records", 0) != 0
    if incomplete_signatures:
        detail["reason"] = "cached-signature-metadata-incomplete"
    return ("FAIL" if active else "UNKNOWN" if unknown or incomplete_signatures else "PASS"), detail


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", metavar="REPOSITORY", help="Print audited local script SHA256 values only")
    parser.add_argument("--base", default="/opt/companion-gaming-system")
    parser.add_argument("--deploy-command", help="Actual forced-command path discovered from SSH configuration")
    parser.add_argument("--expected-manifest", help="Local audited SHA256 manifest JSON copied to the check host")
    parser.add_argument("--expected-backup-fingerprint", help="Out-of-band confirmed recipient fingerprint")
    parser.add_argument("--legacy-cos-report", help="Read-only cos-signature-preflight JSON output")
    parser.add_argument("--cos-inventory", help="Current operator-supplied CAM ListAccessKeys JSON export")
    args = parser.parse_args(argv)
    if args.manifest:
        print(json.dumps(manifest(args.manifest), indent=2, sort_keys=True))
        return 0
    checks = []

    def record(name, status, **detail):
        checks.append({"check": name, "status": status, **detail})

    if not args.deploy_command or not args.expected_manifest:
        parser.error("--deploy-command and --expected-manifest are required for remote inspection")
    try:
        expected = manifest_scripts(load_json(args.expected_manifest))
    except (OSError, ValueError, TypeError):
        print(
            json.dumps(
                {
                    "version": 1,
                    "status": "UNKNOWN",
                    "checks": [
                        {"check": "audited-manifest", "status": "UNKNOWN", "reason": "manifest-missing-or-invalid"}
                    ],
                }
            )
        )
        return 2
    if not platform_supported():
        print(
            json.dumps(
                {
                    "version": 1,
                    "status": "UNKNOWN",
                    "checks": [
                        {"check": "host-platform", "status": "UNKNOWN", "reason": "POSIX-root-mode-checks-required"}
                    ],
                }
            )
        )
        return 2
    paths = {
        "deploy-production.sh": args.deploy_command,
        "offsite-backup.sh": "/usr/local/libexec/companion-offsite-backup",
        "warm-production-layers.py": "/usr/local/libexec/companion-warm-layers",
    }
    for name, path in paths.items():
        try:
            actual = digest(path) if safe_root_path(path) else None
            record(
                name,
                "PASS" if actual == expected.get(name) and actual else "FAIL",
                actual_sha256=actual,
                expected_sha256=expected.get(name),
                installed_path=str(path),
            )
        except OSError:
            record(name, "FAIL", reason="installed-command-missing-or-unreadable")
    base = Path(args.base)
    try:
        record("production-root", "PASS" if safe_root_path(base, directory=True) else "FAIL")
        recipient_file, keyring = base / "backup-recipient", base / "backup-keyring"
        recipient_safe = safe_root_path(recipient_file, 0o600)
        keyring_safe = safe_root_path(keyring, 0o700, directory=True)
        record("backup-recipient-mode-600", "PASS" if recipient_safe else "FAIL")
        record("backup-keyring-mode-700", "PASS" if keyring_safe else "FAIL")
        recipient = recipient_file.read_text().strip() if recipient_safe else ""
        if not FINGERPRINT.fullmatch(recipient):
            record("recipient-fingerprint", "FAIL", reason="noncanonical-fingerprint")
        elif args.expected_backup_fingerprint is None:
            record(
                "recipient-fingerprint",
                "UNKNOWN",
                actual_fingerprint=recipient,
                reason="out-of-band-identity-not-provided",
            )
        elif not FINGERPRINT.fullmatch(args.expected_backup_fingerprint):
            record("recipient-fingerprint", "FAIL", reason="expected-fingerprint-noncanonical")
        else:
            record(
                "recipient-fingerprint",
                "PASS" if recipient == args.expected_backup_fingerprint else "FAIL",
                actual_fingerprint=recipient,
            )
        if recipient_safe and keyring_safe and FINGERPRINT.fullmatch(recipient):
            usable, reason = inspect_public_keyring(keyring, recipient)
            record("public-encryption-key", "PASS" if usable else "FAIL", reason=reason)
    except (OSError, subprocess.SubprocessError):
        record("backup-custody", "FAIL", reason="backup-evidence-unavailable")
    if args.legacy_cos_report:
        try:
            legacy = load_json(args.legacy_cos_report)
            inventory = load_json(args.cos_inventory) if args.cos_inventory else None
            status, detail = cos_status(legacy, inventory)
            record("legacy-COS-credentials", status, **detail)
        except (OSError, ValueError, TypeError):
            record("legacy-COS-credentials", "UNKNOWN", reason="COS-evidence-missing-or-invalid")
    else:
        record("legacy-COS-credentials", "UNKNOWN", reason="live-signature-report-not-provided")
    status = (
        "FAIL"
        if any(check["status"] == "FAIL" for check in checks)
        else "UNKNOWN"
        if any(check["status"] == "UNKNOWN" for check in checks)
        else "PASS"
    )
    print(
        json.dumps(
            {"version": 1, "status": status, "observed_at": datetime.now(timezone.utc).isoformat(), "checks": checks},
            indent=2,
            sort_keys=True,
        )
    )
    return 0 if all(check["status"] == "PASS" for check in checks) else 2


if __name__ == "__main__":
    raise SystemExit(main())
