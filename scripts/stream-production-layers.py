"""Send the production host missing OCI layers through its restricted SSH command."""

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


REPOSITORY = "vow132/companion-gaming-system"
CDN = "pkg-containers.githubusercontent.com"
MANIFEST_TYPES = ", ".join((
    "application/vnd.oci.image.index.v1+json", "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.docker.distribution.manifest.v2+json",
))
DIGEST = r"sha256:[0-9a-f]{64}"
BLOB = re.compile(rb"BLOB (backend|frontend) (sha256:[0-9a-f]{64}) ([1-9][0-9]{0,9})\n")
GIB = 1024**3


class StreamError(Exception):
    """A diagnostic safe to print in public CI logs."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def bounded_read(response, limit):
    data = response.read(limit + 1)
    if len(data) > limit:
        raise StreamError("Registry metadata exceeds the size limit.")
    return data


class Registry:
    def __init__(self, actor, token):
        self.basic = base64.b64encode(f"{actor}:{token}".encode()).decode()
        self.http = build_opener(ProxyHandler({}), NoRedirect())
        self.bearers = {}

    def open(self, component, path):
        repo = f"{REPOSITORY}-{component}"
        for attempt in range(2):
            if component not in self.bearers:
                auth = Request(f"https://ghcr.io/token?service=ghcr.io&scope=repository:{repo}:pull",
                               headers={"Authorization": f"Basic {self.basic}"})
                with self.http.open(auth, timeout=30) as response:
                    self.bearers[component] = json.loads(bounded_read(response, 65536))["token"]
            request = Request(f"https://ghcr.io/v2/{repo}/{path}", headers={
                "Authorization": f"Bearer {self.bearers[component]}",
                "Accept": MANIFEST_TYPES if path.startswith("manifests/") else "application/octet-stream",
            })
            try:
                return self.http.open(request, timeout=60)
            except HTTPError as error:
                error.close()
                if error.code == 401 and attempt == 0:
                    del self.bearers[component]
                    continue
                if not path.startswith("blobs/") or error.code not in (301, 302, 303, 307, 308):
                    raise
                location = error.headers.get("Location", "")
                target = urlsplit(location)
                if target.scheme != "https" or target.netloc != CDN:
                    raise StreamError("GHCR supplied an unexpected blob redirect.") from None
                # Start a new request so GHCR credentials never travel to the CDN.
                return self.http.open(Request(location), timeout=60)

    def manifest(self, component, digest):
        if not re.fullmatch(DIGEST, digest):
            raise StreamError("Invalid manifest digest.")
        with self.open(component, f"manifests/{digest}") as response:
            raw = bounded_read(response, 4 * 1024**2)
        if "sha256:" + hashlib.sha256(raw).hexdigest() != digest:
            raise StreamError("Manifest content does not match its digest.")
        return json.loads(raw)

    def layer_sizes(self, component, index_digest):
        index = self.manifest(component, index_digest)
        manifests = [m for m in index["manifests"] if m.get("platform", {}).get("os") == "linux"
                     and m["platform"].get("architecture") == "amd64"]
        if len(manifests) != 1:
            raise StreamError("Expected one linux/amd64 application manifest.")
        manifest = self.manifest(component, manifests[0]["digest"])
        return {layer["digest"]: layer["size"] for layer in manifest["layers"]}

    def send_blob(self, component, digest, size, output):
        checksum = hashlib.sha256()
        with self.open(component, f"blobs/{digest}") as response:
            length = response.headers.get("Content-Length")
            if response.status != 200 or (length is not None and int(length) != size):
                raise StreamError("Registry blob size or response status is unexpected.")
            remaining = size
            while remaining:
                chunk = response.read(min(remaining, 256 * 1024))
                if not chunk:
                    raise StreamError("Registry blob ended early.")
                checksum.update(chunk)
                output.write(chunk)
                remaining -= len(chunk)
            if response.read(1) or "sha256:" + checksum.hexdigest() != digest:
                raise StreamError("Registry blob failed integrity verification.")
        output.flush()


def warm(ssh_args):
    token = os.environ["GH_TOKEN"]
    actor = os.environ["GITHUB_ACTOR"]
    sha = os.environ["GITHUB_SHA"]
    indices = {c: os.environ[f"{c.upper()}_DIGEST"] for c in ("backend", "frontend")}
    if (not re.fullmatch(r"[0-9a-f]{40}", sha)
            or not all(re.fullmatch(DIGEST, digest) for digest in indices.values())
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*(\[bot\])?", actor)):
        raise StreamError("Invalid release identity.")
    registry = Registry(actor, token)
    layers = {}
    count = total = 0
    command = f"warm {sha} {indices['backend']} {indices['frontend']} {actor}"
    ssh = subprocess.Popen(["ssh", *ssh_args, command], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL)
    try:
        ssh.stdin.write(token.encode() + b"\n")
        ssh.stdin.flush()
        while True:
            line = ssh.stdout.readline(128)
            if line == b"READY\n":
                ssh.stdin.close()
                if ssh.wait(timeout=30) or ssh.stdout.read(1):
                    raise StreamError("The production cache did not finish cleanly.")
                print(f"Streamed {count} missing layers ({total} bytes).")
                return
            match = BLOB.fullmatch(line)
            if not match:
                raise StreamError("Invalid or incomplete production cache request.")
            component, digest, size_text = (field.decode() for field in match.groups())
            size = int(size_text)
            count += 1
            total += size
            if size > GIB or count > 256 or total > 4 * GIB:
                raise StreamError("The production cache request exceeds transfer limits.")
            if component not in layers:
                layers[component] = registry.layer_sizes(component, indices[component])
            if layers[component].get(digest) != size:
                raise StreamError("The requested layer is outside the published manifest.")
            registry.send_blob(component, digest, size, ssh.stdin)
    finally:
        if ssh.poll() is None:
            ssh.kill()
        ssh.wait()
        ssh.stdout.close()
        try:
            ssh.stdin.close()
        except BrokenPipeError:
            pass


if __name__ == "__main__":
    try:
        warm(sys.argv[1:])
    except StreamError as error:
        sys.exit(str(error))
    except HTTPError as error:
        sys.exit(f"Production layer streaming received HTTP {error.code}.")
    except Exception as error:
        # Third-party diagnostics may contain signed URLs or private connection details.
        sys.exit(f"Production layer streaming failed ({type(error).__name__}).")
