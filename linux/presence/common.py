#!/usr/bin/python3
# GhostFleet presence v1 — standard-library client; no remote command protocol.
"""One-shot reporting and one-time installation. Never configures SSH/providers."""
from __future__ import annotations
import argparse
import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

VERSION = '1.1.8'
USER_AGENT = 'GhostFleet-Reporter/1'
LOCK_DIR = Path('/run/ghostfleet-presence')
UID = re.compile(r'node-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}')
TICKET = re.compile(r'ticket-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}')
TOKEN = re.compile(r'gf_hb_[A-Za-z0-9_-]{43}')
UNIT = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.@:-]{0,120}\.service')
DEFAULT_UNITS = {'ssh': 'ssh.service', 'cloudflared': 'cloudflared-ssh.service', 'tailscaled': 'tailscaled.service'}
ACTIVE_STATES = {'active', 'inactive', 'failed', 'activating', 'deactivating', 'reloading'}
CONFIG = Path('/etc/ghostfleet/presence.json')
MANIFEST = Path('/etc/ghostfleet/presence-install.json')
SCRIPT = Path('/usr/local/libexec/ghostfleet-heartbeat.py')
SERVICE_SNAPSHOT = Path('/run/ghostfleet-heartbeat-services.json')
SERVICE_SNAPSHOT_PROTOCOL = 'ghostfleet-service-observation/v1'
SERVICE = Path('/etc/systemd/system/ghostfleet-heartbeat.service')
TIMER = Path('/etc/systemd/system/ghostfleet-heartbeat.timer')
MARKER = '# GhostFleet presence v1'
SERVICE_TEXT = '''# GhostFleet presence v1
[Unit]
Description=GhostFleet one-shot presence report
After=network.target

[Service]
Type=oneshot
DynamicUser=yes
LoadCredential=presence.json:/etc/ghostfleet/presence.json
# systemd opens this root-owned snapshot before applying the service sandbox.
# The pre-probe writes only to this file; the DynamicUser reporter reads it.
# "-" keeps heartbeat reporting alive if the local read-only probe fails.
ExecStartPre=-!/usr/bin/python3 -I /usr/local/libexec/ghostfleet-heartbeat.py probe
ExecStart=/usr/bin/python3 -I /usr/local/libexec/ghostfleet-heartbeat.py report --service-state-file /run/ghostfleet-heartbeat-services.json
TimeoutStartSec=40
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
CapabilityBoundingSet=
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
ReadWritePaths=/run/ghostfleet-heartbeat-services.json
UMask=0077
StandardOutput=file:/run/ghostfleet-heartbeat-services.json
StandardError=journal
SyslogIdentifier=ghostfleet-heartbeat
'''
TIMER_TEXT = '''# GhostFleet presence v1
[Unit]
Description=GhostFleet presence timer

[Timer]
OnBootSec=30s
OnUnitInactiveSec=60s
RandomizedDelaySec=5s
AccuracySec=1s
Unit=ghostfleet-heartbeat.service

[Install]
WantedBy=timers.target
'''

class ClientError(Exception):
    """Messages are fixed diagnostic codes, never server bodies or credentials."""

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ClientError('REDIRECT_REFUSED')

def check_origin(value: str, allow_loopback: bool = False) -> str:
    try:
        u = urllib.parse.urlsplit(value)
        loopback = allow_loopback and u.scheme == 'http' and u.hostname in ('127.0.0.1', '::1')
        if (u.scheme != 'https' and not loopback) or not u.hostname or u.username or u.password or u.query or u.fragment or u.path:
            raise ValueError()
        _ = u.port
    except (ValueError, TypeError):
        raise ClientError('INVALID_ORIGIN') from None
    return value

def post_json(origin: str, path: str, body: dict, token: str | None = None,
              allow_loopback: bool = False) -> dict:
    check_origin(origin, allow_loopback)
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': USER_AGENT}
    if token:
        if not TOKEN.fullmatch(token): raise ClientError('INVALID_REPORTING_TOKEN')
        headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(origin + path, json.dumps(body, separators=(',', ':')).encode(), headers, method='POST')
    # Do not forward Authorization through any redirect or silently use a proxy
    # inherited from the calling shell. The deployed HTTPS origin is explicit.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(req, timeout=12) as response:
            if response.status != 200: raise ClientError('UNEXPECTED_HTTP_STATUS')
            if response.headers.get_content_type() != 'application/json': raise ClientError('INVALID_RESPONSE_TYPE')
            raw = response.read(4097)
        if len(raw) > 4096: raise ClientError('RESPONSE_TOO_LARGE')
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get('ok') is not True: raise ClientError('INVALID_RESPONSE')
        return data
    except urllib.error.HTTPError as error:
        raise ClientError('HTTP_REJECT_' + str(error.code)) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ClientError('NETWORK_OR_TLS_FAILURE') from None
    except (ValueError, UnicodeError):
        raise ClientError('INVALID_RESPONSE') from None

def validate_config(config: dict, allow_loopback: bool = False) -> dict:
    required = {'origin', 'node_uid', 'reporting_token', 'units'}
    if not isinstance(config, dict) or not required <= config.keys() <= required | {'restore_ticket_id'}:
        raise ClientError('INVALID_CONFIG')
    if 'restore_ticket_id' in config:
        ticket = config['restore_ticket_id']
        if not isinstance(ticket, str) or not TICKET.fullmatch(ticket):
            raise ClientError('INVALID_TICKET')
    check_origin(config['origin'], allow_loopback)
    if not isinstance(config['node_uid'], str) or not UID.fullmatch(config['node_uid']): raise ClientError('INVALID_NODE_UID')
    if not isinstance(config['reporting_token'], str) or not TOKEN.fullmatch(config['reporting_token']): raise ClientError('INVALID_REPORTING_TOKEN')
    units = config['units']
    if not isinstance(units, dict) or set(units) != set(DEFAULT_UNITS) or any(not isinstance(v, str) or not UNIT.fullmatch(v) for v in units.values()):
        raise ClientError('INVALID_UNIT_MAP')
    return config

def credential_mode_ok(info: os.stat_result) -> bool:
    # systemd 257 delivers LoadCredential files as 0440 under system-level
    # DynamicUser: allow group-read, still refuse group write/execute and any
    # access by others.
    return stat.S_ISREG(info.st_mode) and not info.st_mode & 0o037

def load_config(path: Path, allow_loopback: bool = False) -> dict:
    if path.is_symlink(): raise ClientError('CONFIG_SYMLINK_REFUSED')
    info = path.stat()
    if not credential_mode_ok(info) or info.st_size > 16384:
        raise ClientError('CONFIG_PERMISSIONS_OR_SIZE')
    try: return validate_config(json.loads(path.read_text()), allow_loopback)
    except (ValueError, UnicodeError): raise ClientError('INVALID_CONFIG') from None
