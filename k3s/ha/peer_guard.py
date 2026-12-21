#!/usr/bin/env python3
"""Refresh one host-owned K3s HA peer set. Never create or reconfigure a member."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import sys

UID = r"node-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
FIELDS = {"node_uid": UID, "node_id": r"[A-Za-z0-9_-]{1,64}",
          "host": rf"{LABEL}\.{LABEL}\.ts\.net", "tag": r"tag:[A-Za-z][A-Za-z0-9-]{0,62}"}
TAIL = ipaddress.ip_network("100.64.0.0/10")
SET = "gf_ha4"


class Refused(Exception):
    pass


def require(condition, code):
    if not condition:
        raise Refused(code)


def call(*args, data=None):
    return subprocess.run(args, input=data, capture_output=True, text=True,
                          timeout=4, check=True).stdout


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


def verify(binding, devices, local, lookup):
    matches = [d for d in devices if d.get("ID") == binding["node_id"]]
    require(len(matches) == 1, "device")
    dev = matches[0]
    if local:
        require(dev is devices[0] and dev.get("Online") is True, "self")
    else:
        require(dev is not devices[0] and dev.get("Online") is True and
                dev.get("InNetworkMap") is True, "offline")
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
    return ip


def select(bindings, uid, status, interface, lookup=resolve):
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
    devices = [status["Self"], *(d for d in peers.values() if isinstance(d, dict))]
    local = verify(by_uid.pop(uid), devices, True, lookup)
    require(interface == {local}, "interface")

    def peer(binding):
        try:
            return verify(binding, devices, False, lookup), None
        except Refused as exc:
            return None, str(exc)
        except (OSError, ValueError, subprocess.SubprocessError):
            return None, "unverified"

    allowed, excluded = [], {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for key, (ip, reason) in zip(by_uid, pool.map(peer, by_uid.values())):
            if reason:
                excluded[key] = reason
            else:
                allowed.append((ip, local))
    return sorted(allowed), excluded


def check_data(root):
    member = root / "server/db/etcd/member"

    def populated(path):
        return path.is_file() and path.stat().st_size > 0

    require(populated(member / "snap/db") and any(populated(p) for p in (member / "wal").glob("*.wal")),
            "missing_member_data")


def replace(table, pairs):
    # Both statements are one nft transaction. No chain, rule or other set writes.
    target = f"inet {table} {SET}"
    batch = f"flush set {target}\n"
    if pairs:
        elements = ", ".join(f"{src} . {dst} timeout 90s" for src, dst in pairs)
        batch += f"add element {target} {{ {elements} }}\n"
    call("nft", "-f", "-", data=batch)


def observe(args):
    check_data(args.data_dir)
    bindings = json.loads(args.bindings.read_text(encoding="utf-8"))
    status = json.loads(call("tailscale", "status", "--json"))
    links = json.loads(call("ip", "-j", "-4", "addr", "show", "dev", "tailscale0"))
    ips = {addr["local"] for link in links if "UP" in link["flags"]
           for addr in link["addr_info"] if addr["family"] == "inet"}
    return select(bindings, args.local_uid, status, ips)


def reconcile(args):
    try:
        pairs, excluded = observe(args)
        replace(args.table, pairs)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, Refused) else type(exc).__name__
        try:
            replace(args.table, [])
            state = "cleared"
        except Exception:
            state = "unconfirmed_wait_for_expiry"
        print(json.dumps({"start": False, "reason": reason, "set": state}), file=sys.stderr)
        return 1
    print(json.dumps({"start": True, "admitted": len(pairs), "excluded": excluded}))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindings", type=Path, required=True)
    parser.add_argument("--local-uid", required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--table", required=True)
    args = parser.parse_args()
    if not re.fullmatch("[a-zA-Z_][a-zA-Z0-9_]{0,63}", args.table):
        parser.error("invalid table")
    with open("/run/ghostfleet-ha.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return reconcile(args)


if __name__ == "__main__":
    sys.exit(main())
