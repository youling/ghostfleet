#!/usr/bin/env python3
"""OpenSSH ProxyCommand for an owner-bound native Tailscale endpoint."""
import argparse
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from threading import Thread

FLEET_UID = re.compile(r"node-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
DEVICE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
MAGIC_DNS = re.compile(rf"{LABEL}\.{LABEL}\.ts\.net")
TAG = re.compile(r"tag:[a-zA-Z][a-zA-Z0-9-]{0,62}")
USER_ID = re.compile(r"[1-9][0-9]{0,19}")


class BindingError(Exception):
    pass


def require(condition, code):
    if not condition:
        raise BindingError(code)


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def validate(binding):
    required = {"node_uid", "node_id", "host", "port"}
    require(isinstance(binding, dict) and
            (set(binding) == required | {"tag"} or set(binding) == required | {"user_id"}),
            "INVALID_PROFILE")
    require(matches(FLEET_UID, binding["node_uid"]) and matches(DEVICE_ID, binding["node_id"]) and
            matches(MAGIC_DNS, binding["host"]) and type(binding["port"]) is int and
            1 <= binding["port"] <= 65535, "INVALID_PROFILE")
    require(matches(TAG, binding.get("tag")) or matches(USER_ID, binding.get("user_id")), "INVALID_ROLE")


def addresses(peer):
    value = peer.get("TailscaleIPs")
    if value is None:
        return set()
    require(isinstance(value, list), "INVALID_PEER_ADDRESSES")
    return {ipaddress.ip_address(address) for address in value}


def tailscale_query(*args):
    executable = shutil.which("tailscale")
    require(executable and os.path.isabs(executable), "TAILSCALE_UNAVAILABLE")
    result = subprocess.run([executable, *args], stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=5, check=False)
    require(result.returncode == 0 and len(result.stdout) <= 1024 * 1024, "TAILSCALE_QUERY_UNAVAILABLE")
    return json.loads(result.stdout)


def magicdns(fqdn, family):
    reply = tailscale_query("dns", "query", "--json", fqdn, family)
    require(isinstance(reply, dict) and reply.get("Name") == fqdn and
            reply.get("QueryType") == family and reply.get("ResponseCode") == "RCodeSuccess",
            "TAILSCALE_DNS_UNAVAILABLE")
    answers = reply.get("Answers")
    require(isinstance(answers, list) and len(answers) == 1, "TAILSCALE_DNS_UNAVAILABLE")
    answer = answers[0]
    require(isinstance(answer, dict) and answer.get("Name") == fqdn and
            answer.get("Class") == "ClassINET" and answer.get("Type") == "Type" + family and
            isinstance(answer.get("Body"), str), "TAILSCALE_DNS_UNAVAILABLE")
    return [answer["Body"]]


def select_address(binding, status, resolve=magicdns):
    validate(binding)
    require(status.get("BackendState") == "Running" and isinstance(status.get("Peer"), dict) and
            isinstance(status.get("Self"), dict), "TAILSCALE_STATUS_UNAVAILABLE")
    peers = list(status["Peer"].values())
    name = binding["host"]
    candidates = [peer for peer in peers if isinstance(peer.get("DNSName"), str) and
                  peer["DNSName"].removesuffix(".").lower() == name]
    require(len(candidates) == 1, "TAILSCALE_NAME_UNVERIFIED")
    (target,) = candidates
    require(target.get("ID") == binding["node_id"] and target.get("InNetworkMap") is True and
            sum(peer.get("ID") == binding["node_id"] for peer in peers) == 1, "TAILSCALE_IDENTITY_MISMATCH")
    tags = target.get("Tags")
    if tags is None:
        tags = []
    require(isinstance(tags, list) and (binding["tag"] in tags if "tag" in binding else
            not tags and type(target.get("UserID")) is int and str(target["UserID"]) == binding["user_id"]),
            "TAILSCALE_ROLE_MISMATCH")
    owned = addresses(target)
    version = 4 if any(addr.version == 4 for addr in owned) else 6
    require(owned, "INVALID_PEER_ADDRESSES")
    result = [ipaddress.ip_address(item) for item in resolve(name + ".", "A" if version == 4 else "AAAA")]
    conflicts = set().union(*(addresses(peer) for peer in [status["Self"], *peers] if peer is not target))
    require(len(result) == 1 and result[0].version == version and result[0] in owned
            and result[0] not in conflicts, "TAILSCALE_DNS_IDENTITY_MISMATCH")
    return str(result[0])


def local_status():
    return tailscale_query("status", "--json")


def copy_ssh(conn):
    if os.name == "nt":
        import msvcrt
        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)

    def send():
        try:
            while data := os.read(sys.stdin.fileno(), 65536):
                conn.sendall(data)
            conn.shutdown(socket.SHUT_WR)
        except OSError:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    Thread(target=send, daemon=True).start()
    while data := conn.recv(65536):
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", help="local, owner-controlled endpoint binding")
    parser.add_argument("host")
    parser.add_argument("port", type=int)
    args = parser.parse_args()
    try:
        with open(args.profile, "rb") as handle:
            raw = handle.read(4097)
        require(len(raw) <= 4096, "PROFILE_TOO_LARGE")
        binding = json.loads(raw)
        validate(binding)
        require(args.host == binding["host"] and args.port == binding["port"], "SSH_PROFILE_ENDPOINT_MISMATCH")
        address = select_address(binding, local_status())
        with socket.create_connection((address, binding["port"]), timeout=10) as conn:
            conn.settimeout(None)
            copy_ssh(conn)
    except BindingError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.TimeoutExpired):
        print("TAILSCALE_SSH_UNAVAILABLE", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
