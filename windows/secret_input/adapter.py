"""One immutable object per protected installation. No Secret reads or retries."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parent
LIMIT = 65536
ALIAS = r"[a-z0-9][a-z0-9.-]{0,95}"
DNS = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
FIELDS = {"target", "subject", "generation", "namespace", "secret", "key",
          "context", "kubectl", "kubeconfig", "ledger"}


def require(result):
    if not result:
        raise ValueError


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def read(path):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 16384)
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def local(name):
    p = Path(name)
    if os.name == "nt":
        import ctypes
        require(ctypes.windll.kernel32.GetDriveTypeW(p.anchor) == 3)
        require(all(":" not in part for part in p.parts[1:]))
    require(p.is_absolute() and ".." not in p.parts and not name.startswith(("//", "\\\\")))
    require(not any(part.is_symlink() or getattr(part, "is_junction", lambda: False)()
                    for part in (p, *p.parents)))
    return p


def setup():
    spec = ROOT / "k3s.json"
    profile = read(ROOT / "receiver.json")
    cfg = read(spec)
    require(set(cfg) == FIELDS and all(type(x) is str for x in cfg.values()))
    require(cfg["target"] == profile["target"] and type(profile["synthetic"]) is bool)
    for k in ("subject", "target", "generation", "context"):
        require(re.fullmatch(ALIAS, cfg[k]))
    for k in ("namespace", "secret"):
        require(re.fullmatch(DNS, cfg[k]))
    require(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,127}", cfg["key"]))
    binary = local(cfg["kubectl"])
    require(binary.name.lower() == ("kubectl.exe" if os.name == "nt" else "kubectl"))
    require(local(cfg["ledger"]).is_dir())
    for p in (spec, binary, ROOT / "adapter.py"):
        with p.open("rb") as stream:
            require(hashlib.file_digest(stream, "sha256").hexdigest() == profile["files"][str(p)])
    return cfg, profile["synthetic"]


def once(path, record):
    with path.open("xb") as f:
        f.write(json.dumps(record, sort_keys=True).encode("ascii"))
        f.flush()
        os.fsync(f.fileno())


def check_receipt(record, claim, states):
    require(set(record) == set(claim) | {"uid", "state"})
    require(all(record[k] == v for k, v in claim.items()))
    require(record["state"] in states)
    require(str(uuid.UUID(record["uid"])) == record["uid"])


def reconcile(folder, claim):
    if read(folder / "claim.json") != claim:
        return "UNKNOWN"
    accepted = folder / "accepted.json"
    observed = folder / "observed.json"
    uid = None
    if os.path.lexists(accepted):
        obj = read(accepted)
        check_receipt(obj, claim, ("ACCEPTED",))
        uid = obj["uid"]
    if os.path.lexists(observed):
        # A separately protected observer can resolve a lost create response.
        obj = read(observed)
        check_receipt(obj, claim, ("ACCEPTED", "LOADED", "VERIFIED", "REVOKED"))
        require(uid is None or uid == obj["uid"])
        return obj["state"]
    return "ACCEPTED" if uid else "UNKNOWN"


def create(cfg, rid, raw):
    manifest = dict(apiVersion="v1", kind="Secret", type="Opaque", immutable=True,
                    metadata=dict(name=cfg["secret"], namespace=cfg["namespace"],
                                  labels={"request": rid}),
                    data={cfg["key"]: base64.b64encode(raw).decode("ascii")})
    args = [cfg["kubectl"], "--kubeconfig", cfg["kubeconfig"], "--context", cfg["context"],
            "--namespace", cfg["namespace"], "--request-timeout=30s",
            "create", "-f", "-", "-o", "jsonpath={.metadata.uid}"]
    result = subprocess.run(args, input=json.dumps(manifest).encode("ascii"),
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=50,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    require(result.returncode == 0 and len(result.stdout) <= 64)
    return result.stdout.decode("ascii").strip()


def handle(action, rid, raw):
    cfg, synthetic = setup()
    folder = Path(cfg["ledger"])
    claim = {k: cfg[k] for k in ("target", "subject", "generation", "context",
                                  "namespace", "secret", "key")}
    claim["request_id"] = rid
    if action == "status":
        require(not raw)
        return reconcile(folder, claim)
    require(action == "submit")
    if not 0 < len(raw) <= LIMIT or (synthetic and not re.fullmatch(b"[a-f0-9]{64}", raw)):
        return "REJECTED"
    if not local(cfg["kubeconfig"]).is_file():
        return "REJECTED"
    if any(os.path.lexists(folder / name) for name in ("accepted.json", "observed.json")):
        return "UNKNOWN"
    # One slot across all request IDs. Never unlink, even after an ambiguous failure.
    once(folder / "claim.json", claim)
    uid = create(cfg, rid, raw)
    record = dict(claim, uid=uid, state="ACCEPTED")
    check_receipt(record, claim, ("ACCEPTED",))
    once(folder / "accepted.json", record)
    return "ACCEPTED"


def main(args):
    try:
        action, rid = args
        parsed = uuid.UUID(rid)
        require(parsed.version == 4 and str(parsed) == rid)
    except Exception:
        return 2
    try:
        state = handle(action, rid, sys.stdin.buffer.read(LIMIT + 1))
    except (Exception, KeyboardInterrupt):
        state = "UNKNOWN"
    print(json.dumps(dict(request_id=rid, state=state)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
