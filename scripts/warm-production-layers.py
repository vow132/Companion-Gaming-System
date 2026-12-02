#!/usr/bin/env python3
"""Receive selected GHCR layers over the production SSH channel before Compose pulls."""

import base64
from contextlib import suppress
import hashlib
import http.client
import json
import platform
import re
import secrets
import shutil
import subprocess
import sys
from urllib.parse import urlencode


DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
REPOSITORY = "vow132/companion-gaming-system"
INDEX_TYPES = ("application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json")
MANIFEST_TYPES = ("application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json")
LAYER_TYPES = {
    "application/vnd.oci.image.layer.v1.tar",
    "application/vnd.oci.image.layer.v1.tar+gzip",
    "application/vnd.oci.image.layer.v1.tar+zstd",
    "application/vnd.docker.image.rootfs.diff.tar",
    "application/vnd.docker.image.rootfs.diff.tar.gzip",
}
METADATA_LIMIT = 4 * 1024 * 1024
MIB = 1024 * 1024
CTR = ["ctr", "-n", "moby"]
GC_ROOT = "containerd.io/gc.root"
INSTALLED_HELPER = "/usr/local/libexec/companion-warm-layers"


class WarmError(Exception):
    """Diagnostic that does not include credentials or registry URLs."""


def fetch(host, path, headers):
    # HTTPSConnection does not follow redirects. Authorization remains on ghcr.io.
    connection = http.client.HTTPSConnection(host, timeout=40)
    try:
        connection.request("GET", path, headers={"User-Agent": "companion-production", **headers})
        response = connection.getresponse()
        if response.status != 200:
            raise WarmError(f"{host} returned HTTP {response.status}")
        body = response.read(METADATA_LIMIT + 1)
        if len(body) > METADATA_LIMIT:
            raise WarmError("Registry metadata exceeds the limit")
        return body
    finally:
        connection.close()


def checked_manifest(path, token, expected, types, size=None):
    raw = fetch("ghcr.io", path, {"Authorization": "Bearer " + token, "Accept": ", ".join(types)})
    if (size is not None and len(raw) != size) or "sha256:" + hashlib.sha256(raw).hexdigest() != expected:
        raise WarmError("Registry manifest differs from the approved digest or size")
    manifest = json.loads(raw)
    if manifest["schemaVersion"] != 2 or manifest["mediaType"] not in types:
        raise WarmError("Unsupported registry manifest format")
    return manifest


def descriptor(entry):
    digest, size = entry["digest"], entry["size"]
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest) or type(size) is not int or size < 0:
        raise WarmError("Invalid registry descriptor")
    return digest, size


def release_layers(component, sha, approved, basic):
    package = f"{REPOSITORY}-{component}"
    query = urlencode({"service": "ghcr.io", "scope": f"repository:{package}:pull"})
    token = json.loads(fetch("ghcr.io", "/token?" + query, {"Authorization": basic}))["token"]
    endpoint = f"/v2/{package}/manifests/"
    index = checked_manifest(endpoint + "sha-" + sha, token, approved, INDEX_TYPES)
    children = [
        entry for entry in index["manifests"]
        if entry.get("platform", {}).get("os") == "linux" and entry["platform"].get("architecture") == "amd64"
        and entry["mediaType"] in MANIFEST_TYPES
    ]
    if len(children) != 1:
        raise WarmError("Expected one linux/amd64 image manifest")
    digest, size = descriptor(children[0])
    if not 0 < size <= METADATA_LIMIT:
        raise WarmError("Invalid platform manifest size")
    manifest = checked_manifest(endpoint + digest, token, digest, MANIFEST_TYPES, size)
    return [descriptor(layer) for layer in manifest["layers"] if layer["mediaType"] in LAYER_TYPES and not layer.get("urls")]


def cached_content():
    if platform.machine().lower() not in ("amd64", "x86_64") or not shutil.which("ctr"):
        return None
    driver = subprocess.run(["docker", "info", "--format", "{{json .DriverStatus}}"],
                            capture_output=True, timeout=20)
    if driver.returncode or ["driver-type", "io.containerd.snapshotter.v1"] not in (json.loads(driver.stdout) or []):
        return None
    listed = subprocess.run([*CTR, "content", "ls", "-q"], capture_output=True, text=True, timeout=20)
    if listed.returncode:
        return None
    return set(listed.stdout.splitlines())


def release_pins(batch=None):
    if not shutil.which("ctr"):
        return
    if batch is not None and not re.fullmatch(r"companion-warm-[0-9a-f]{32}", batch):
        raise WarmError("Invalid cache batch")
    match = "==" + batch if batch else "~=^companion-warm-[0-9a-f]{32}$"
    listed = subprocess.check_output([*CTR, "content", "ls", "-q", f'labels."{GC_ROOT}"{match}'],
                                     stderr=subprocess.DEVNULL, text=True, timeout=20)
    for digest in listed.splitlines():
        if not DIGEST.fullmatch(digest):
            raise WarmError("Invalid local content digest")
        subprocess.run([*CTR, "content", "label", digest, GC_ROOT + "="], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)


def schedule_release(batch):
    if not shutil.which("systemd-run"):
        return False
    # The normal pull releases pins first. This timer also covers interrupted
    # SSH sessions and an Actions run cancelled before its deploy step.
    timer = ["systemd-run", "--quiet", "--collect", "--unit=" + batch, "--on-active=1h",
             "/usr/bin/flock", "-w", "3600", "/opt/companion-gaming-system/.deploy.lock",
             "/usr/bin/python3", "-I", INSTALLED_HELPER, "--release-pins", batch]
    return subprocess.run(timer, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20).returncode == 0


def receive(component, digest, size, stream):
    key = "companion-warm-" + secrets.token_hex(16)
    command = [*CTR, "content", "ingest", "--expected-size", str(size), "--expected-digest", digest, key]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
        try:
            print(f"BLOB {component} {digest} {size}", flush=True)
            checksum = hashlib.sha256()
            remaining = size
            writer = process.stdin
            while remaining:
                chunk = stream.read(min(MIB, remaining))
                if not chunk:
                    raise WarmError("Layer frame ended early")
                checksum.update(chunk)
                remaining -= len(chunk)
                if writer:
                    try:
                        writer.write(chunk)
                    except BrokenPipeError:
                        # A simultaneous Docker pull may already have committed the blob.
                        writer = None
            with suppress(BrokenPipeError):
                process.stdin.close()
            if "sha256:" + checksum.hexdigest() != digest or process.wait(timeout=60) != 0:
                raise WarmError("Layer content failed verification or ingest")
        finally:
            if process.poll() is None:
                process.kill()
            with suppress(BrokenPipeError):
                process.stdin.close()


def main(sha, backend, frontend, actor):
    stream = sys.stdin.buffer
    token = stream.readline(8194)
    if not re.fullmatch(rb"[\x21-\x7e]{1,8192}\n", token):
        raise WarmError("Invalid package token frame")
    basic = "Basic " + base64.b64encode(actor.encode("ascii") + b":" + token[:-1]).decode("ascii")
    ref = json.loads(fetch("api.github.com", "/repos/vow132/Companion-Gaming-System/git/ref/heads/main",
                          {"Authorization": "Bearer " + token[:-1].decode("ascii"),
                           "Accept": "application/vnd.github+json", "Cache-Control": "no-cache"}))
    if ref["ref"] != "refs/heads/main" or ref["object"]["type"] != "commit" or ref["object"]["sha"] != sha:
        raise WarmError("Requested commit is no longer main")
    cached = cached_content()
    if cached is not None:
        # Authenticate both tag/manifest chains before requesting any bytes.
        layers = {}
        for component, expected in (("backend", backend), ("frontend", frontend)):
            for digest, size in release_layers(component, sha, expected, basic):
                first = layers.setdefault(digest, (component, size))
                if first[1] != size:
                    raise WarmError("Conflicting sizes for one content digest")
        count = total = 0
        batch = "companion-warm-" + secrets.token_hex(16)
        for digest, (component, size) in layers.items():
            if digest in cached or not MIB <= size <= 1024 * MIB:
                continue
            if count >= 256 or total + size > 4096 * MIB:
                continue
            if count == 0:
                if not schedule_release(batch):
                    break
            receive(component, digest, size, stream)
            # An overlapping native pull could have rooted this digest while
            # it was in flight. Preserve that owner's root if it exists.
            rooted = subprocess.check_output([*CTR, "content", "ls", "-q", f'digest=={digest},labels."{GC_ROOT}"'],
                                             stderr=subprocess.DEVNULL, timeout=20)
            if not rooted.strip():
                subprocess.run([*CTR, "content", "label", digest, GC_ROOT + "=" + batch], check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
            count += 1
            total += size
    print("READY", flush=True)


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["--release-pins"]:
            release_pins(*sys.argv[2:])
        else:
            main(*sys.argv[1:])
    except WarmError as error:
        sys.exit(f"Warm-up failed: {error}")
    except (OSError, EOFError, ValueError, TypeError, KeyError, subprocess.SubprocessError, http.client.HTTPException) as error:
        # Exception details may include authentication headers or signed URLs.
        sys.exit(f"Warm-up failed ({type(error).__name__})")
