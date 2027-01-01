"""Local input for one operator-installed, target-bound receiver. No cluster authority."""
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import uuid
import warnings

LIMIT = 65536
PROFILE = Path(__file__).resolve().with_name("receiver.json")
STATES = ("ACCEPTED", "LOADED", "VERIFIED", "REJECTED", "UNKNOWN", "REVOKED")


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def profile():
    cfg = json.loads(PROFILE.read_bytes(), object_pairs_hook=unique)
    if set(cfg) != {"target", "argv", "files", "synthetic"}:
        raise ValueError
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,95}", cfg["target"]):
        raise ValueError
    args = cfg["argv"]
    if type(cfg["synthetic"]) is not bool or not isinstance(args, list) or not args:
        raise ValueError
    if not all(isinstance(a, str) and a and not any(c in a for c in "\0\r\n") for a in args):
        raise ValueError
    exe = Path(args[0])
    if os.name == "nt" and exe.suffix.lower() != ".exe":
        raise ValueError
    files = cfg["files"]
    if not isinstance(files, dict) or args[0] not in files:
        raise ValueError
    for name, digest in files.items():
        path = Path(name)
        if not path.is_absolute() or name.startswith(("\\\\", "//")) or path.is_symlink():
            raise ValueError
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError
    return cfg


def material(mode):
    if mode == "synthetic":
        return secrets.token_hex(32).encode("ascii")
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise ValueError
    if mode == "prompt":
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass("Private input: ").encode("utf-8")
    if mode != "file":
        raise ValueError
    from tkinter import Tk, filedialog
    root = Tk()
    root.withdraw()
    try:
        name = filedialog.askopenfilename(parent=root, title="Select protected local file")
    finally:
        root.destroy()
    p = Path(name)
    if (not p.is_absolute() or name.startswith(("//", "\\\\")) or p.is_symlink()
            or not stat.S_ISREG(p.stat().st_mode)):
        raise ValueError
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(p.anchor) != 3:
            raise ValueError
    with p.open("rb") as source:
        return source.read(LIMIT + 1)


def exchange(cfg, action, rid, data, timeout=90):
    try:
        if profile() != cfg:
            return "UNKNOWN"
        result = subprocess.run(
            [*cfg["argv"], action, rid], input=data, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=timeout, cwd=PROFILE.parent,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
        if result.returncode or len(result.stdout) > 512:
            return "UNKNOWN"
        receipt = json.loads(result.stdout.decode("utf-8"), object_pairs_hook=unique)
        if (set(receipt) == {"request_id", "state"} and receipt["request_id"] == rid
                and receipt["state"] in STATES):
            return receipt["state"]
    except (Exception, KeyboardInterrupt):
        pass
    return "UNKNOWN"


def main(args):
    rid = None
    try:
        cfg = profile()
        target = cfg["target"]
        if len(args) != 2 or args[0] != target:
            raise ValueError
        mode = args[1]
        if mode in ("prompt", "file", "synthetic"):
            if cfg["synthetic"] != (mode == "synthetic"):
                raise ValueError
            print("Target", target, file=sys.stderr, flush=True)
            data = material(mode)
            if not data or len(data) > LIMIT:
                raise ValueError
            action = "submit"
            rid = str(uuid.uuid4())
            print(json.dumps(dict(target=target, request_id=rid, state="PREPARED")), flush=True)
        else:
            parsed = uuid.UUID(mode)
            if str(parsed) != mode or parsed.version != 4:
                raise ValueError
            rid, action, data = mode, "status", b""
        state = exchange(cfg, action, rid, data)
        print(json.dumps(dict(target=target, request_id=rid, state=state)), flush=True)
        return 3 if state == "UNKNOWN" else 4 if state in ("REJECTED", "REVOKED") else 0
    except (Exception, KeyboardInterrupt):
        if rid:
            print(json.dumps(dict(request_id=rid, state="UNKNOWN")), file=sys.stderr)
            return 3
        print("NOT_SENT", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
