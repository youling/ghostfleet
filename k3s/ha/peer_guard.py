#!/usr/bin/env python3
"""Refresh one host-owned K3s HA peer set. Never create or reconfigure a member."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

UID = r"node-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
FIELDS = {"node_uid": UID, "node_id": r"[A-Za-z0-9_-]{1,64}",
          "host": rf"{LABEL}\.{LABEL}\.ts\.net", "tag": r"tag:[A-Za-z][A-Za-z0-9-]{0,62}"}
TAIL = ipaddress.ip_network("100.64.0.0/10")
SET = "gf_ha4"
MAX_WINDOW = 1800
LEASE = 90
CALL_TIMEOUT = 4


class Refused(Exception):
    pass


def require(condition, code):
    if not condition:
        raise Refused(code)


def call(*args, data=None):
    return subprocess.run(args, input=data, capture_output=True, text=True,
                          timeout=CALL_TIMEOUT, check=True).stdout


def resolve(host):
    # Query the local Tailscale forwarder, independent of DHCP and host NSS.
    fqdn = host + "."
    reply = json.loads(call("tailscale", "dns", "query", "--json", fqdn, "A"))
    require(isinstance(reply, dict) and reply.get("Name") == fqdn and
            reply.get("QueryType") == "A" and reply.get("ResponseCode") == "RCodeSuccess", "dns")
    answers = reply.get("Answers")
    require(isinstance(answers, list) and len(answers) == 1, "dns")
    answer = answers[0]
    require(isinstance(answer, dict) and answer.get("Name") == fqdn and
            answer.get("Class") == "ClassINET" and answer.get("Type") == "TypeA" and
            isinstance(answer.get("Body"), str), "dns")
    return {answer["Body"]}


def name(dev):
    value = dev.get("DNSName")
    return value.lower().removesuffix(".") if isinstance(value, str) else ""


def addresses(dev):
    ips = dev.get("TailscaleIPs")
    return ips if isinstance(ips, list) else []


@dataclass(frozen=True)
class Endpoint:
    ip: str
    online: bool
    identity: str | None
    expires: float | None


def key_expiry(dev):
    require(dev.get("Expired", False) is False, "expired")
    if "KeyExpiry" not in dev:
        return None
    value = dev["KeyExpiry"]
    require(isinstance(value, str), "expiry")
    # Go emits RFC3339Nano. Python 3.10 only accepts 3 or 6 fractional digits.
    value = re.sub(r"\.\d+(?=Z|[+-])", "", value).replace("Z", "+00:00")
    stamp = datetime.fromisoformat(value)
    require(stamp.tzinfo is not None and stamp > datetime.now(timezone.utc), "expired")
    return stamp.timestamp()


def verify(binding, devices, local, lookup, continuity):
    matches = [d for d in devices if d.get("ID") == binding["node_id"]]
    require(len(matches) == 1, "device")
    dev = matches[0]
    require((dev is devices[0]) == local, "self" if local else "device")
    require(dev.get("InNetworkMap", local and not continuity) is True, "map")
    online = dev.get("Online")
    require(online is True or (continuity and online is False), "self" if local else "offline")
    expires = key_expiry(dev)
    host = binding["host"]
    require(name(dev) == host and sum(name(d) == host for d in devices) == 1, "name")
    require(isinstance(dev.get("Tags"), list) and binding["tag"] in dev["Tags"], "role")
    values = addresses(dev)
    require(all(isinstance(v, str) for v in values), "address")
    ips = [v for v in values if ipaddress.ip_address(v).version == 4]
    require(len(ips) == 1 and ipaddress.ip_address(ips[0]) in TAIL, "address")
    ip = ips[0]
    require(not any(ip in addresses(d) for d in devices if d is not dev), "ownership")
    require(lookup(host) == {ip}, "dns")
    key = dev.get("PublicKey")
    identity = None
    if isinstance(key, str) and re.fullmatch(r"nodekey:[a-f0-9]{64}", key) and key != "nodekey:" + "0" * 64:
        identity = hashlib.sha256(json.dumps([local, binding, ip, key, expires], sort_keys=True).encode()).hexdigest()
    return Endpoint(ip, online, identity, expires)


def inspect_map(bindings, uid, status, interface, lookup, continuity):
    require(isinstance(bindings, list) and bindings, "profile")
    for b in bindings:
        require(isinstance(b, dict) and b.keys() == FIELDS.keys() and
                all(isinstance(b[k], str) and re.fullmatch(p, b[k]) for k, p in FIELDS.items()), "profile")
    for field in ("node_uid", "node_id", "host"):
        require(len({b[field] for b in bindings}) == len(bindings), "duplicate_binding")
    by_uid = {b["node_uid"]: b for b in bindings}
    require(uid in by_uid, "local_binding")
    require(isinstance(status, dict) and status.get("BackendState") == "Running" and
            isinstance(status.get("Self"), dict), "provider")
    peers = status.get("Peer")
    if peers is None:
        peers = {}
    require(isinstance(peers, dict), "provider")
    require(all(isinstance(d, dict) for d in peers.values()), "provider")
    devices = [status["Self"], *peers.values()]
    local = verify(by_uid.pop(uid), devices, True, lookup, continuity)
    require(interface == {local.ip}, "interface")

    def peer(binding):
        try:
            return verify(binding, devices, False, lookup, continuity), None
        except Refused as exc:
            return None, str(exc)
        except (OSError, ValueError, subprocess.SubprocessError):
            return None, "unverified"

    verified, excluded = {}, {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for key, (endpoint, reason) in zip(by_uid, pool.map(peer, by_uid.values())):
            if reason:
                excluded[key] = reason
            else:
                verified[key] = endpoint
    return local, verified, excluded


def select(bindings, uid, status, interface, lookup=resolve):
    # Stateless adapters have no proof of earlier admission. Keep their strict contract.
    local, verified, excluded = inspect_map(bindings, uid, status, interface, lookup, False)
    return sorted((peer.ip, local.ip) for peer in verified.values()), excluded


def check_data(root):
    member = root / "server/db/etcd/member"

    def populated(path):
        return path.is_file() and path.stat().st_size > 0

    require(populated(member / "snap/db") and any(populated(p) for p in (member / "wal").glob("*.wal")),
            "missing_member_data")


def replace(table, pairs, leases=None):
    # Both statements are one nft transaction. No chain, rule or other set writes.
    target = f"inet {table} {SET}"
    batch = f"flush set {target}\n"
    if pairs:
        elements = ", ".join(f"{src} . {dst} timeout {(leases or {}).get(src, LEASE)}s"
                             for src, dst in pairs)
        batch += f"add element {target} {{ {elements} }}\n"
    call("nft", "-f", "-", data=batch)


def observe(args, continuity=False):
    check_data(args.data_dir)
    bindings = json.loads(args.bindings.read_text(encoding="utf-8"))
    status = json.loads(call("tailscale", "status", "--json"))
    links = json.loads(call("ip", "-j", "-4", "addr", "show", "dev", "tailscale0"))
    ips = {addr["local"] for link in links if "UP" in link["flags"]
           for addr in link["addr_info"] if addr["family"] == "inet"}
    return inspect_map(bindings, args.local_uid, status, ips, resolve, continuity)


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def boottime():
    return int(time.clock_gettime(time.CLOCK_BOOTTIME))


def probe(ip):
    # Exit 0 alone also covers the CLI's local-IP shortcut. Require the targeted pong.
    try:
        reply = call("tailscale", "ping", "--tsmp", "--c=1", "--timeout=3s", ip)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return re.fullmatch(r"pong from [^\r\n]* \(" + re.escape(ip) +
                        r"(?:, [0-9]+)?\) via TSMP in [^\r\n]+", reply.strip()) is not None


def take(path, boot, window):
    # One use under the host lock. Crash or refusal cannot leave a reusable old grant.
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {}
    path.unlink()
    try:
        record = json.loads(raw)
    except ValueError:
        return {}
    if (window and isinstance(record, dict) and record.get("boot") == boot
            and record.get("window") == window and isinstance(record.get("seen"), dict)):
        return record["seen"]
    return {}


def recent(seen, endpoint, now, window):
    at = seen.get(endpoint.identity)
    return (endpoint.identity is not None and type(at) is int and 0 <= now - at < window)


def plan(args, window, previous, report):
    started = boottime() if window else 0
    local, peers, excluded = observe(args, bool(window))
    report.update(self_online=local.online, excluded=excluded, continued={},
                  self_online_age_s=0 if local.online else None)
    seen = {}
    if local.online:
        if local.identity:
            seen[local.identity] = started
    else:
        require(recent(previous, local, started, window), "self_unconfirmed")
        seen[local.identity] = previous[local.identity]
        report["self_online_age_s"] = started - previous[local.identity]

    # Only the very same pair can continue. An online change of local identity
    # must not carry forward the remote half of an old grant.
    if not recent(previous, local, started, window):
        previous = {}
    pending = {}
    for uid, peer in peers.items():
        if local.online and peer.online:
            if window and local.identity and peer.identity:
                seen[peer.identity] = started
        elif recent(previous, peer, started, window):
            pending[uid] = peer
        else:
            excluded[uid] = "no_recent_pair"

    if pending:
        with ThreadPoolExecutor(max_workers=8) as pool:
            replies = dict(zip(pending, pool.map(probe, [p.ip for p in pending.values()])))
        # Bind each response to the same device and address on both sides of the probe.
        after, current, rejected = observe(args, True)
        require(after.identity == local.identity, "self_changed")
        if local.online and not after.online:
            require(recent(previous, local, started, window), "self_unconfirmed")
            seen[local.identity] = previous[local.identity]
            report.update(self_online=False, self_online_age_s=started - previous[local.identity])
            local = after
        for uid, peer in peers.items():
            check = current.get(uid)
            if (not check or check.identity != peer.identity or check.ip != peer.ip or
                    (uid not in pending and not (local.online and check.online))):
                excluded[uid] = rejected.get(uid, "changed")
                seen.pop(peer.identity, None)
            elif uid in pending:
                seen[peer.identity] = previous[peer.identity]
                if not replies[uid]:
                    excluded[uid] = "no_tsmp"

    now = boottime() if window else 0
    if not local.online:
        require(recent(previous, local, now, window), "self_expired")
    leases = {}
    for uid, peer in peers.items():
        if uid in excluded:
            continue
        ttl = LEASE
        if uid in pending:
            age = now - previous[peer.identity]
            ttl = min(ttl, window - age - CALL_TIMEOUT - 1)
        for endpoint in (local, peer):
            if endpoint.expires is not None:
                ttl = min(ttl, int(endpoint.expires - time.time()) - CALL_TIMEOUT)
        if ttl <= 0:
            excluded[uid] = "lease_expired"
            seen.pop(peer.identity, None)
            continue
        if uid in pending:
            report["continued"][uid] = dict(both_online_age_s=age, peer_online=peer.online,
                                            tsmp=True, lease_s=ttl)
        leases[peer.ip] = ttl
    return sorted((ip, local.ip) for ip in leases), leases, seen


def reconcile(args, *, run_dir=Path("/run")):
    path = run_dir / f"ghostfleet-ha.{args.table}.json"
    report = {}
    try:
        window = getattr(args, "continuity_seconds", 0)
        require(type(window) is int and 0 <= window <= MAX_WINDOW, "window")
        boot = boot_id() if window else None
        previous = take(path, boot, window)
        pairs, leases, seen = plan(args, window, previous, report)
        replace(args.table, pairs, leases)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, Refused) else type(exc).__name__
        try:
            replace(args.table, [])
            state = "cleared"
        except Exception:
            state = "unconfirmed_wait_for_expiry"
        report.pop("continued", None)
        report.update(start=False, reason=reason, set=state)
        print(json.dumps(report), file=sys.stderr)
        return 1
    if window and seen:
        # A failed checkpoint must not flush a successful refresh.
        try:
            payload = json.dumps(dict(boot=boot, window=window, seen=seen))
            with open(path, "x", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
                stream.write(payload)
            report["checkpoint"] = "saved"
        except OSError:
            report["checkpoint"] = "unconfirmed"
    print(json.dumps(dict(report, start=True, admitted=len(pairs))))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindings", type=Path, required=True)
    parser.add_argument("--local-uid", required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--table", required=True)
    parser.add_argument("--continuity-seconds", type=int, default=os.getenv("GF_HA_CONTINUITY_SECONDS", "0"))
    args = parser.parse_args()
    if not re.fullmatch("[a-zA-Z_][a-zA-Z0-9_]{0,63}", args.table):
        parser.error("invalid table")
    with open("/run/ghostfleet-ha.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return reconcile(args)


if __name__ == "__main__":
    sys.exit(main())
