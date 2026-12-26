"""Verify two real CLI formatters against a synthetic LocalAPI. Never start a daemon."""
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import socketserver
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import peer_guard as guard
from test_guard import fixture

b, uid, status, interface, dns = fixture(1)
status["Self"]["Online"] = False
status["TailscaleIPs"] = sorted(interface)
for peer in status["Peer"].values():
    peer["Online"] = False
status["Peer"] = {p["PublicKey"]: p for p in status["Peer"].values()}
requests = []
target = "100.80.0.2"


class LocalAPI(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, data):
        payload = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        assert urlsplit(self.path).path == "/localapi/v0/status", self.path
        self.respond(status)

    def do_POST(self):
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        assert url.path == "/localapi/v0/ping" and query["type"] == ["TSMP"]
        assert query["ip"] == [target]
        requests.append("TSMP")
        self.respond(dict(IP=target, NodeIP=target, NodeName="fixture", LatencySeconds=0.002,
                          PeerAPIPort=12345 if len(requests) == 1 else 0))


with tempfile.TemporaryDirectory() as root:
    socket = str(Path(root) / "fixture.sock")
    with socketserver.UnixStreamServer(socket, LocalAPI) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def cli(program, *args):
            assert program == "tailscale"
            output = subprocess.check_output([sys.argv[1], "--socket="+socket, *args],
                                             text=True, timeout=4)
            if args[0] == "ping":
                print(output.strip())
            return output

        actual = json.loads(cli("tailscale", "status", "--json"))
        local, peers, errors = guard.inspect_map(b, uid, actual, interface, dns.get, True)
        assert not errors and len(peers) == 2 and local.identity and not local.online
        assert all(peer.identity and not peer.online for peer in peers.values())
        with patch.object(guard, "call", cli):
            assert guard.probe(target)
            assert guard.probe(target)
        assert requests == ["TSMP", "TSMP"]
        server.shutdown()
        print("offline CLI status and both TSMP response formats accepted")
