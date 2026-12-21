"""Offline K3s Linux amd64 asset selection for enrollment and reinstallation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

ASSETS = ("k3s", "k3s-airgap-images-amd64.tar.zst")


def pins(release, version):
    # The caller obtains this metadata from the approved release authority,
    # independently of all candidate directories. Do not accept URLs from it.
    if (not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+\+k3s[0-9]+", version)
            or release["tag_name"] != version or release["draft"] is not False
            or release["prerelease"] is not False):
        raise ValueError
    result = []
    for name in ASSETS:
        asset, = [a for a in release["assets"] if a["name"] == name]
        size, digest = asset["size"], asset["digest"]
        if (type(size) is not int or size <= 0 or asset["state"] != "uploaded"
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
            raise ValueError
        result.append((name, size, digest))
    return result


def probe(path, size, digest):
    try:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_size != size:
            return "invalid"
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        flags |= getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not os.path.samestat(before, opened) or not stat.S_ISREG(opened.st_mode):
                return "changed"
            sha = hashlib.sha256()
            remaining = size
            while remaining:
                chunk = stream.read(min(remaining, 1024 * 1024))
                if not chunk:
                    return "invalid"
                remaining -= len(chunk)
                sha.update(chunk)
            after = path.lstat()
            if (not os.path.samestat(opened, after) or after.st_size != size
                    or before.st_mtime_ns != after.st_mtime_ns):
                return "changed"
        return "match" if "sha256:" + sha.hexdigest() == digest else "invalid"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unreadable"


def plan(release, version, directories):
    assets = []
    for name, size, digest in pins(release, version):
        checks = []
        selected = None
        for index, directory in enumerate(directories):
            result = probe(directory / name, size, digest)
            checks.append(result)
            if result == "match":
                selected = index
                break
        assets.append(dict(name=name, size=size, digest=digest, selected=selected, checks=checks))
    return dict(version=version, platform="linux/amd64", assets=assets,
                complete=all(item["selected"] is not None for item in assets))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--platform", required=True, choices=["linux/amd64"])
    parser.add_argument("--cache", type=Path, action="append", required=True)
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(2**22 + 1)
        if len(raw) > 2**22 or any(not d.is_dir() for d in args.cache):
            raise ValueError
        result = plan(json.loads(raw), args.version, args.cache)
    except (KeyError, TypeError, ValueError, RecursionError, OSError):
        print('{"error":"CHECK_RELEASE_OR_CACHE"}')
        return 2
    print(json.dumps(result, separators=(",", ":")))
    return 0 if result["complete"] else 3


if __name__ == "__main__":
    sys.exit(main())
