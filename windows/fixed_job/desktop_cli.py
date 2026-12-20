"""Owner-configured argv templates on a signed-in Windows desktop. No listener."""
from hashlib import sha256
import ctypes
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

PROTOCOL = "desktop-command/v1"
LOCK = threading.RLock()
ACTIVE = {}
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{7,63}")
HERE = Path(__file__).resolve()


def require(ok, code):
    if not ok:
        raise ValueError(code)


def digest(data):
    return sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def config(root, uid, actor):
    require(not ctypes.windll.shell32.IsUserAnAdmin(), "ELEVATED")
    policy = json.loads((root / "commands.json").read_bytes())
    require(policy["node_uid"] == uid and policy["actor"] == actor and
            re.fullmatch("[a-f0-9]{64}", actor) and policy["enabled"] is True,
            "COMMAND_DENIED")
    return policy


def verify_files(profile):
    exe = Path(profile["prefix"][0])
    require(exe.is_absolute() and exe.suffix.lower() in (".exe", ".com")
            and str(exe) in profile["files"], "EXECUTABLE")
    for filename, expected in profile["files"].items():
        file = Path(filename)
        require(file.is_absolute() and file.resolve(strict=True) == file
                and digest(file.read_bytes()) == expected, "BINDING_CHANGED")


def save(folder, record):
    tmp = folder / "receipt.tmp"
    with tmp.open("wb") as stream:
        stream.write(canonical(record))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, folder / "receipt.json")


def read(folder, actor, uid, op):
    try:
        r = json.loads((folder / "receipt.json").read_bytes())
    except (OSError, ValueError):
        return dict(state="UNKNOWN", operation_id=op, retry_submit=False)
    require(r["node_uid"] == uid and r["actor"] == actor and r["operation_id"] == op, "COMMAND_DENIED")
    if r["state"] == "RUNNING" and folder not in ACTIVE:
        r.update(state="UNKNOWN", retry_submit=False)
    return r


def public(record):
    return {k: v for k, v in record.items() if k not in ("actor", "node_uid")}


def invoke(root, uid, actor, request):
    """Actor and node are supplied only by the authenticated transport."""
    root = Path(root).resolve(strict=True)
    with LOCK:
        policy = config(root, uid, actor)
        action = request["action"]
        if action == "list":
            require(set(request) == {"action"}, "BAD_FIELDS")
            return dict(protocol=PROTOCOL, commands=[
                dict(argv=entry["argv"], input=entry["input"], timeout=entry["timeout"],
                     expires=entry.get("expires"))
                for entry in policy["commands"] if entry.get("expires", float("inf")) > time.time()])
        op = request["operation_id"]
        require(isinstance(op, str) and ID.fullmatch(op), "BAD_OPERATION")
        folder = root / "runs" / digest(canonical([actor, uid, op]))
        fields = {"action", "operation_id"}
        if action in ("read", "cancel"):
            require(set(request) == fields, "BAD_FIELDS")
            if not folder.exists():
                return dict(state="NOT_FOUND", operation_id=op)
            record = read(folder, actor, uid, op)
            if action == "cancel" and folder in ACTIVE:
                ACTIVE[folder].set()
                return public(dict(record, cancel_requested=True))
            return public(record)
        require(action == "start" and set(request) in (fields | {"argv"}, fields | {"argv", "text"}), "BAD_FIELDS")
        spec = digest(canonical(request))
        if folder.exists():
            record = read(folder, actor, uid, op)
            require(record.get("spec_digest", spec) == spec, "OPERATION_CONFLICT")
            return public(record)
        profiles = [e for e in policy["commands"] if e["argv"] == request["argv"]]
        require(len(profiles) == 1, "COMMAND_DENIED")
        profile = profiles[0]
        require(profile["input"] in ("none", "file", "stdin")
                and ("text" in request) == (profile["input"] != "none"), "BAD_INPUT")
        raw = request.get("text", "").encode("utf-8")
        require(len(raw) <= 4096 and profile.get("input_digest", digest(raw)) == digest(raw), "BAD_INPUT")
        require(profile.get("operation_id", op) == op, "BAD_OPERATION")
        require(1 <= profile["timeout"] <= 300 and not ACTIVE, "COMMAND_BUSY")
        require(profile.get("expires", float("inf")) > time.time(), "COMMAND_EXPIRED")
        verify_files(profile)
        require(sum(1 for _ in (root / "runs").iterdir()) < 256, "RECEIPT_CAPACITY")
        folder.mkdir()
        record = dict(operation_id=op, actor=actor, node_uid=uid, spec_digest=spec,
                      profile_digest=digest(canonical(profile)), accepted=time.time(), state="RUNNING")
        save(folder, record)
        event = ACTIVE[folder] = threading.Event()
        try:
            threading.Thread(target=execute, args=(root, folder, record.copy(), profile, event, raw),
                             daemon=True).start()
        except Exception:
            ACTIVE.pop(folder, None)
            raise
        return public(record)


def execute(root, folder, record, profile, event, raw):
    child = None
    state = "UNKNOWN"
    try:
        # Load the adjacent, owner-installed Job Object implementation under -P.
        import runpy
        Tree = runpy.run_path(str(HERE.with_name("job_tree.py")))["Tree"]
        with Tree() as tree:
            names = ("SystemRoot", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA", "USERPROFILE", "ProgramFiles")
            env = {k: os.environ[k] for k in names if k in os.environ}
            env["PATH"] = str(Path(env["SystemRoot"]) / "System32")
            argv = [*profile["prefix"], *profile["argv"][1:]]
            if profile["input"] == "file":
                (folder / "input.txt").write_bytes(raw)
                argv += [profile["input_flag"], str(folder / "input.txt")]
            elif profile["input"] == "stdin":
                (folder / "input.txt").write_bytes(raw)
            with (folder / "stdout.bin").open("xb") as output:
                child = subprocess.Popen(
                    [str(Path(sys.executable).with_name("python.exe")), "-I", "-S", "-B", str(HERE)],
                    cwd=folder, env=env, stdin=subprocess.PIPE, stdout=output, stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                tree.attach(child)
                p = config(root, record["node_uid"], record["actor"])
                require(profile in p["commands"] and time.time() < profile.get("expires", float("inf")),
                        "COMMAND_REVOKED")
                verify_files(profile)
                if not event.is_set():
                    child.stdin.write(canonical([argv, profile["input"] == "stdin"]))
                child.stdin.close()
                until = time.monotonic() + profile["timeout"]
                while tree.active():
                    if event.wait(.05) or time.monotonic() >= until or output.tell() > 1048576:
                        tree.stop()
                        state = "CANCELLED" if event.is_set() else "LIMIT_REACHED"
                        break
                code = child.wait(timeout=3)
                record["exit_code"] = code
                if state == "UNKNOWN":
                    state = "SUCCEEDED" if code == 0 else "FAILED"
            with (folder / "stdout.bin").open("rb") as output:
                data = output.read(6001)
            record.update(stdout=data[:6000].decode("utf-8", "replace"), truncated=len(data) > 6000)
    except Exception:
        state = "UNKNOWN"
    finally:
        if child is not None and child.stdin and not child.stdin.closed:
            child.stdin.close()
        with LOCK:
            ACTIVE.pop(folder, None)
            record.update(state=state, finished=time.time(), retry_submit=False)
            save(folder, record)


if __name__ == "__main__":
    # No command runs before assignment to the job. No inherited network handles.
    payload = sys.stdin.buffer.read()
    if not payload:
        sys.exit(125)
    argv, feed = json.loads(payload)
    data = Path("input.txt").read_bytes() if feed else b""
    sys.exit(subprocess.run(argv, input=data, shell=False).returncode)

