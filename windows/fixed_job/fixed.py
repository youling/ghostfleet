"""Offline adapter. Only the trusted local binding supplies root and principal."""
from contextlib import contextmanager
from hashlib import sha256
import ctypes
import csv
import json
import msvcrt
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import uuid

PROTOCOL = "fleet-fixed-job/v1"
FIELDS = set("""work node_uid operation_id session_generation submitter observer executor
             launcher_sha256 input_sha256 route budget runtime_seconds
             submit_until observe_until dispatch_enabled""".split())
TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED", "TIMED_OUT", "REVOKED", "EXPIRED"}
HERE = Path(__file__).resolve()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def executor_id():
    require(not ctypes.windll.shell32.IsUserAnAdmin(), "ELEVATED")
    directory = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetSystemDirectoryW(directory, len(directory))
    require(0 < n < len(directory), "SYSTEM_DIRECTORY")
    line = subprocess.check_output([str(Path(directory.value) / "whoami.exe"),
                                    "/user", "/fo", "csv", "/nh"], timeout=5)
    sid = next(csv.reader([line.decode("ascii", "replace").strip()]))[-1]
    require(re.fullmatch("S-1-[0-9-]+", sid), "IDENTITY")
    return digest(sid.encode("ascii"))


def policy(root):
    p = json.loads((root / "profile.json").read_bytes())
    require(isinstance(p, dict) and set(p) in (FIELDS, FIELDS | {"cancel_until"}), "PROFILE")
    for key in FIELDS - {"dispatch_enabled", "runtime_seconds", "observe_until", "submit_until"}:
        require(isinstance(p[key], str) and re.fullmatch(r"[a-zA-Z0-9_:.-]{1,160}", p[key]), "PROFILE")
    for key in ("launcher_sha256", "input_sha256", "executor"):
        require(re.fullmatch("[a-f0-9]{64}", p[key]), "DIGEST")
    require(len({p["submitter"], p["observer"], p["executor"]}) == 3, "ROLES")
    require(type(p["dispatch_enabled"]) is bool and all(
        type(p[k]) is int for k in ("runtime_seconds", "submit_until", "observe_until"))
        and 1 <= p["runtime_seconds"] <= 3600 and 0 < p["submit_until"] <= p["observe_until"], "BOUNDS")
    # Old profiles keep both their exact digest and their original deadline.
    if "cancel_until" in p:
        require(type(p["cancel_until"]) is int and
                p["submit_until"] <= p["cancel_until"] <= p["observe_until"], "BOUNDS")
    binding = {k: v for k, v in p.items() if k != "dispatch_enabled"}
    return p, digest(canonical(binding))


def write(root, record):
    state = root / "state"
    tmp = state / "pending"
    with tmp.open("wb") as stream:
        stream.write(canonical(record))
        stream.flush()
        os.fsync(stream.fileno())
    # Readers can briefly hold the destination open on Windows.
    for attempt in range(50):
        try:
            os.replace(tmp, state / "receipt.json")
            return
        except PermissionError:
            if attempt == 49:
                raise
            time.sleep(.01)


def prepare(root):
    """Provision once by owner, never via the request path."""
    p, spec = policy(root)
    state = root / "state"
    state.mkdir()
    for key in ("lock", "lease"):
        (state / key).write_bytes(b"0")
    write(root, dict(protocol=PROTOCOL, work=p["work"], node_uid=p["node_uid"],
                     operation_id=p["operation_id"], spec_digest=spec, executor=p["executor"],
                     input_sha256=p["input_sha256"], launcher_sha256=p["launcher_sha256"],
                     session_generation=p["session_generation"], generation=uuid.uuid4().hex,
                     state="READY", cancel_requested=False, harness_state="UNVERIFIED"))
    return spec


@contextmanager
def locked(root, key="lock"):
    with (root / "state" / key).open("r+b") as f:
        for attempt in range(100):
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if attempt == 99:
                    raise
                time.sleep(.02)
        yield  # closing releases the byte lock even on process death


def receipt(root, spec):
    r = json.loads((root / "state/receipt.json").read_bytes())
    require(isinstance(r, dict) and {"spec_digest", "state", "operation_id", "generation",
            "cancel_requested", "session_generation"} <= r.keys(), "INVALID_RECEIPT")
    require(r["spec_digest"] == spec, "BINDING_CHANGED")
    return r


def snapshot(root, spec):
    r = receipt(root, spec)
    if r["state"] == "SUCCEEDED":
        result = root / "state/result.bin"
        if result.stat().st_size > 1048576 or digest(result.read_bytes()) != r["result_sha256"]:
            return dict(r, state="UNKNOWN", reason="result_mismatch", retry_submit=False)
    if r["state"] in ("RESERVED", "RUNNING"):
        with (root / "state/lease").open("rb", buffering=0) as f:
            try:
                # Read-only check of the monitor's exclusive Windows byte lock.
                f.read(1)
            except OSError as exc:
                if exc.errno != 13:
                    raise
            else:
                r = receipt(root, spec)
                if r["state"] in ("RESERVED", "RUNNING"):
                    return dict(r, state="UNKNOWN", reason="owner_not_confirmed", retry_submit=False)
                return snapshot(root, spec)
    return r


def action_denial(p, principal, action, now):
    """One policy for the local catalogue and every invocation, including under lock."""
    if action in ("status", "read"):
        role, deadline = "observer", p["observe_until"]
    elif action in ("start", "cancel"):
        role, deadline = "submitter", p["submit_until"]
        if action == "cancel":
            deadline = p.get("cancel_until", deadline)
    else:
        return "DENIED"
    if principal != p[role]:
        return "DENIED"
    if now >= deadline:
        return "EXPIRED"
    if action == "start" and not p["dispatch_enabled"]:
        return "REVOKED"
    return None


def check_generation(root, spec, p, generation):
    current = receipt(root, spec)
    require(current["generation"] == generation and current.get("protocol") == PROTOCOL
            and all(current.get(k) == p[k] for k in (
                "work", "node_uid", "operation_id", "session_generation",
                "executor", "input_sha256", "launcher_sha256")),
            "STALE")


def invoke(root, principal, request, *, expected_generation=None):
    """principal comes from the authenticated transport, never from request."""
    root = Path(root).resolve(strict=True)
    require(set(request) == {"protocol", "action", "operation_id", "spec_digest"}
            and request["protocol"] == PROTOCOL, "REQUEST")
    action = request["action"]
    require(action in ("start", "cancel", "status", "read"), "ACTION")
    observe = action in ("read", "status")

    def authorize():
        p, spec = policy(root)
        denial = action_denial(p, principal, action, time.time())
        if denial:
            raise ValueError(denial)
        require(request["operation_id"] == p["operation_id"], "OPERATION")
        require(request["spec_digest"] == spec, "CONFLICT")
        if expected_generation is not None:
            check_generation(root, spec, p, expected_generation)
        return p, spec

    p, spec = authorize()
    try:
        if observe:
            r = snapshot(root, spec)
            expired = time.time() >= p["submit_until"]
            return dict(r, dispatch_expired=expired,
                        state="EXPIRED" if expired and r["state"] == "READY" else r["state"])
        with locked(root):
            p, spec = authorize()
            r = receipt(root, spec)
            if action == "cancel":
                if r["state"] == "READY":
                    r.update(state="CANCELLED", finished=time.time(), started=False)
                elif r["state"] in TERMINAL:
                    return snapshot(root, spec)
                else:
                    r["cancel_requested"] = True
                write(root, r)
            elif r["state"] == "READY":
                validate(root, spec, r["generation"])
                p, spec = authorize()
                r.update(state="RESERVED", accepted=time.time())
                write(root, r)
                # Lost replies or launch failures never reset a durable reservation.
                monitor_process = subprocess.Popen(
                    command("monitor", root, spec, r["generation"]), stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW, cwd=root, env=environment())
                threading.Thread(target=monitor_process.wait, daemon=True).start()
                return r
        return snapshot(root, spec)
    except (OSError, json.JSONDecodeError):
        return dict(state="UNKNOWN", operation_id=p["operation_id"], spec_digest=spec,
                    retry_submit=False, harness_state="UNVERIFIED")


def environment():
    return {k: os.environ[k] for k in ("SystemRoot", "TEMP", "TMP") if k in os.environ}


def command(mode, root, spec, generation):
    return [sys.executable, "-I", "-B", "-S", str(HERE), mode, str(root), spec, generation]


def validate(root, spec, generation):
    p, current = policy(root)
    require(p["executor"] == executor_id(), "EXECUTOR")
    require(current == spec, "CONFLICT")
    r = receipt(root, spec)
    require(r["generation"] == generation, "GENERATION")
    for name, key in (("launcher.py", "launcher_sha256"), ("input.bin", "input_sha256")):
        path = root / name
        require(path.stat().st_size <= 1048576 and digest(path.read_bytes()) == p[key], "DIGEST")
    return p, r


def gate(root, spec, generation):
    # No workload code before assignment to the job and persisted execution identity.
    require(sys.stdin.buffer.read(1) == b"G", "NO_GRANT")
    p, r = validate(root, spec, generation)
    require(r["state"] == "RUNNING" and r["pid"] == os.getpid() and not r["cancel_requested"]
            and p["dispatch_enabled"] and time.time() < p["submit_until"], "STALE")
    import runpy
    sys.argv = [str(root / "launcher.py"), str(root / "input.bin"), str(root / "state/result.bin")]
    runpy.run_path(sys.argv[0], run_name="__main__")


def monitor(root, spec, generation):
    sys.path.insert(0, str(HERE.parent))
    from job_tree import Tree
    with locked(root, "lease"), Tree() as tree:
        with locked(root):
            p, r = validate(root, spec, generation)
            require(r["state"] == "RESERVED", "ALREADY_ATTEMPTED")
            if r["cancel_requested"] or not p["dispatch_enabled"] or time.time() >= p["submit_until"]:
                reason = "CANCELLED" if r["cancel_requested"] else (
                    "REVOKED" if not p["dispatch_enabled"] else "EXPIRED")
                write(root, dict(r, state=reason, finished=time.time(), started=False))
                return
            result = root / "state/result.bin"
            require(not result.exists(), "STALE_RESULT")
            child = subprocess.Popen(command("gate", root, spec, generation), stdin=subprocess.PIPE,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     cwd=root, env=environment(), creationflags=subprocess.CREATE_NO_WINDOW)
            with child.stdin:
                tree.attach(child)
                r.update(state="RUNNING", pid=child.pid, started_at=time.time())
                write(root, r)
                child.stdin.write(b"G")
        end = time.monotonic() + p["runtime_seconds"]
        reason = None
        while tree.active():
            if receipt(root, spec)["cancel_requested"]:
                reason = "CANCELLED"
            elif time.monotonic() >= end:
                reason = "TIMED_OUT"
            if reason:
                tree.stop()
                break
            time.sleep(.05)
        code = child.wait(timeout=3)
        with locked(root):
            r = receipt(root, spec)
            require(r["generation"] == generation and r["state"] == "RUNNING", "STALE")
            if not reason and result.is_file() and result.stat().st_size <= 1048576:
                r["result_sha256"] = digest(result.read_bytes())
                r["result_ref"] = generation + "/result.bin"
            reason = reason or ("SUCCEEDED" if code == 0 and "result_sha256" in r else "FAILED")
            write(root, dict(r, state=reason, exit_code=code, active_processes=0, finished=time.time()))


if __name__ == "__main__":
    mode, directory, key, token = sys.argv[1:]
    require(not ctypes.windll.shell32.IsUserAnAdmin(), "ELEVATED")
    {"monitor": monitor, "gate": gate}[mode](Path(directory), key, token)
