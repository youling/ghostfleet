#!/usr/bin/env python3
"""Release-owner CLI. Renew only a pinned reporter, then check its published bytes."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

MAX_AGE = 86400
PROGRAM_LIMIT = 262144


class ReleaseError(Exception):
    pass


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(value, code):
    if not value:
        raise ReleaseError(code)


def checked_source(path, version, digest):
    require(re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", version), "INVALID_VERSION")
    require(re.fullmatch("[0-9a-f]{64}", digest), "INVALID_PIN")
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= PROGRAM_LIMIT, "INVALID_SOURCE")
    program = path.read_bytes().replace(b"\r\n", b"\n")
    require(sha(program) == digest, "UNAPPROVED_SOURCE")
    require(re.findall(rb"^VERSION = '([^']+)'$", program, re.M) == [version.encode()], "VERSION_MISMATCH")
    return program


def index(version, digest, start):
    return f"ghostfleet-presence/v1 stable {version} {digest} {start} {start + MAX_AGE}\n".encode("ascii")


def check_bundle(raw, sig, version, digest, ring, ring_sha, signer, now):
    require(re.fullmatch(r"(?:[A-F0-9]{40}|[A-F0-9]{64})", signer), "INVALID_SIGNER")
    require(0 < len(raw) <= 512 and 0 < len(sig) <= 8192, "INVALID_RELEASE_SIZE")
    require(ring.is_absolute() and not ring.is_symlink() and ring.is_file()
            and 0 < ring.stat().st_size <= 65536, "INVALID_KEYRING")
    public = ring.read_bytes()
    require(sha(public) == ring_sha, "KEYRING_PIN_MISMATCH")
    with tempfile.TemporaryDirectory() as temp:
        key = Path(temp) / "public.gpg"
        proof = Path(temp) / "index.sig"
        key.write_bytes(public)
        proof.write_bytes(sig)
        result = subprocess.run(["/usr/bin/gpgv", "--homedir", temp, "--keyring", str(key),
                                 "--status-fd", "1", str(proof), "-"], input=raw, capture_output=True,
                                timeout=10, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
    valid = [line.split() for line in result.stdout.splitlines() if line.startswith(b"[GNUPG:] VALIDSIG ")]
    require(result.returncode == 0 and len(valid) == 1 and len(valid[0]) >= 12
            and valid[0][-1] == signer.encode("ascii"), "INVALID_SIGNATURE_OR_SIGNER")
    parts = raw.split(b" ")
    require(len(parts) == 6 and re.fullmatch(rb"[0-9]{10}", parts[4]), "INVALID_INDEX")
    start = int(parts[4])
    require(raw == index(version, digest, start), "INDEX_PIN_MISMATCH")
    require(start <= now < start + MAX_AGE, "INDEX_OUTSIDE_WINDOW")
    return start + MAX_AGE


def renew(args):
    # Invoked by a trusted signer on its own machine. No key is passed to the builder.
    checked_source(args.source, args.version, args.sha256)
    require(re.fullmatch(r"(?:[A-F0-9]{40}|[A-F0-9]{64})", args.signer), "INVALID_SIGNER")
    require(not args.directory.exists(), "NEW_DIRECTORY_REQUIRED")
    require(args.keyring.is_absolute() and not args.keyring.is_symlink() and args.keyring.is_file()
            and 0 < args.keyring.stat().st_size <= 65536
            and sha(args.keyring.read_bytes()) == args.keyring_sha256, "KEYRING_PIN_MISMATCH")
    raw = index(args.version, args.sha256, int(time.time()))
    result = subprocess.run(["/usr/bin/gpg", "--no-options", "--batch", "--no-tty",
                             "--pinentry-mode", "error", "--local-user", args.signer,
                             "--detach-sign", "--output", "-", "-"], input=raw,
                            capture_output=True, timeout=30)
    require(result.returncode == 0, "SIGNER_UNAVAILABLE")
    sig = result.stdout
    expiry = check_bundle(raw, sig, args.version, args.sha256, args.keyring,
                          args.keyring_sha256, args.signer, int(time.time()))
    args.directory.mkdir(mode=0o700)
    (args.directory / "stable.txt.sig").write_bytes(sig)
    (args.directory / "stable.txt").write_bytes(raw)
    return {"status": "SIGNED_NOT_PUBLISHED", "expires_at": expiry, "index_sha256": sha(raw)}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ReleaseError("REDIRECT_REFUSED")


def download(origin, name, limit):
    url = origin + "/bootstrap/" + name
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    request = urllib.request.Request(url, headers={"User-Agent": "GhostFleet-Reporter/1"})
    try:
        with opener.open(request, timeout=12) as response:
            require(response.status == 200 and response.geturl() == url, "UNEXPECTED_RESPONSE")
            data = response.read(limit + 1)
    except urllib.error.HTTPError as error:
        error.close()
        stage = {"stable.txt": "INDEX", "stable.txt.sig": "SIGNATURE"}.get(name, "ARTIFACT")
        raise ReleaseError(f"{stage}_HTTP_{error.code}") from None
    require(0 < len(data) <= limit, "INVALID_DOWNLOAD_SIZE")
    return data


def readback(args):
    try:
        origin = urllib.parse.urlsplit(args.origin)
        require(origin.scheme == "https" and origin.hostname and origin.geturl() == args.origin
                and not (origin.path or origin.query or origin.fragment)
                and re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?", origin.netloc)
                and origin.port != 0, "INVALID_ORIGIN")
    except ValueError:
        raise ReleaseError("INVALID_ORIGIN") from None
    program = checked_source(args.source, args.version, args.sha256)
    raw = download(args.origin, "stable.txt", 512)
    sig = download(args.origin, "stable.txt.sig", 8192)
    require(raw == (args.directory / "stable.txt").read_bytes()
            and sig == (args.directory / "stable.txt.sig").read_bytes(), "PUBLISHED_PAIR_MISMATCH")
    expiry = check_bundle(raw, sig, args.version, args.sha256, args.keyring,
                          args.keyring_sha256, args.signer, int(time.time()))
    require(download(args.origin, args.sha256 + ".py", PROGRAM_LIMIT) == program, "ARTIFACT_MISMATCH")
    require(int(time.time()) < expiry, "INDEX_OUTSIDE_WINDOW")
    return {"status": "PUBLISHED_NODE_NOT_CHECKED", "expires_at": expiry, "index_sha256": sha(raw)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("renew", "readback"))
    for name in ("version", "sha256", "signer", "keyring-sha256"):
        parser.add_argument("--" + name, required=True)
    for name in ("keyring", "directory", "source"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--origin")
    args = parser.parse_args()
    if (args.action == "readback") != bool(args.origin):
        parser.error("Only readback requires --origin")
    try:
        print(json.dumps(renew(args) if args.action == "renew" else readback(args)))
    except ReleaseError as error:
        print(json.dumps({"status": "FAILED", "reason": str(error)}))
        return 1
    except (ValueError, OSError, subprocess.SubprocessError):
        print(json.dumps({"status": "FAILED", "reason": "IO_OR_PROCESS_FAILURE"}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
