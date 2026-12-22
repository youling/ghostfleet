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

def service_state(unit: str, runner=subprocess.run) -> str:
    if not UNIT.fullmatch(unit): raise ClientError('INVALID_UNIT')
    try:
        p = runner(['/usr/bin/systemctl', '--system', 'show', '--property=LoadState', '--property=ActiveState', '--', unit],
                   capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired): return 'unknown'
    fields = dict(line.split('=', 1) for line in p.stdout.splitlines() if '=' in line)
    if fields.get('LoadState') == 'not-found':
        # Only fall back when the Debian unit is absent. Never mask an inactive or failed service.
        if unit == DEFAULT_UNITS['ssh']:
            return service_state('sshd.service', runner)
        return 'not_found'
    if p.returncode or fields.get('LoadState') != 'loaded': return 'unknown'
    active = fields.get('ActiveState')
    return active if active in ACTIVE_STATES else 'unknown'

def service_snapshot_file_ok(info: os.stat_result) -> bool:
    return (stat.S_ISREG(info.st_mode) and info.st_uid == 0 and
            stat.S_IMODE(info.st_mode) == 0o644 and info.st_size <= 4096)

def read_service_snapshot(path: Path, units: dict) -> dict:
    unknown = {role: 'unknown' for role in units}
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_CLOEXEC', 0))
        with os.fdopen(fd, 'rb') as stream:
            fd = None
            if not service_snapshot_file_ok(os.fstat(stream.fileno())):
                return unknown
            raw = stream.read(4097)
        if len(raw) > 4096:
            return unknown
        data = json.loads(raw)
        if not isinstance(data, dict) or set(data) != {'protocol', 'observed_at', 'services'} or data['protocol'] != SERVICE_SNAPSHOT_PROTOCOL:
            return unknown
        observed_at = data['observed_at']
        if (isinstance(observed_at, bool) or not isinstance(observed_at, (int, float)) or
                not 0 <= time.monotonic() - observed_at <= 30):
            return unknown
        services = data['services']
        if not isinstance(services, dict) or set(services) != set(units):
            return unknown
        if any(not isinstance(value, str) or value not in ACTIVE_STATES | {'not_found', 'unknown'}
               for value in services.values()):
            return unknown
        return dict(services)
    except (OSError, ValueError, TypeError, UnicodeError):
        return unknown
    finally:
        if fd is not None:
            os.close(fd)

def probe() -> None:
    # ExecStartPre=! runs this fixed, read-only probe with UID 0 so systemctl
    # uses systemd's private local API instead of the DynamicUser D-Bus identity
    # path. The process still has CapabilityBoundingSet= empty and the unit's
    # filesystem/network sandbox; it never accepts a command or unit from a peer.
    if os.geteuid() != 0:
        raise ClientError('SERVICE_PROBE_REQUIRES_ROOT')
    try:
        fd = sys.stdout.fileno()
        info = os.fstat(fd)
        path_info = SERVICE_SNAPSHOT.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or
                not stat.S_ISREG(path_info.st_mode) or path_info.st_uid != 0 or
                (info.st_dev, info.st_ino) != (path_info.st_dev, path_info.st_ino)):
            raise ClientError('SERVICE_PROBE_OUTPUT_UNSAFE')
        # systemd opens StandardOutput=file: as the manager (root) before the
        # service sandbox. Keep the file root-owned, but readable by DynamicUser.
        os.fchmod(fd, 0o644)
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
    except (OSError, ValueError):
        raise ClientError('SERVICE_PROBE_OUTPUT_UNAVAILABLE') from None
    config_path = Path(os.getenv('CREDENTIALS_DIRECTORY', str(CONFIG.parent))) / 'presence.json'
    config = load_config(config_path)
    services = {role: service_state(unit) for role, unit in config['units'].items()}
    payload = json.dumps({'protocol': SERVICE_SNAPSHOT_PROTOCOL, 'observed_at': time.monotonic(), 'services': services},
                         separators=(',', ':')).encode()
    try:
        offset = 0
        while offset < len(payload):
            offset += os.write(fd, payload[offset:])
        os.fsync(fd)
    except OSError:
        raise ClientError('SERVICE_PROBE_OUTPUT_WRITE_FAILED') from None

def collect(config: dict, service_states: dict | None = None) -> dict:
    try:
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        if not re.fullmatch(r'[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}', boot): boot = None
    except OSError: boot = None
    services = service_states if service_states is not None else {
        role: service_state(unit) for role, unit in config['units'].items()
    }
    return {'protocol': 'ghostfleet-heartbeat/v1', 'boot_id': boot, 'reporter_version': VERSION,
            'services': services}

def report(config: dict, allow_loopback: bool = False, service_state_file: Path | None = None) -> None:
    if service_state_file:
        # Replace fd 1 itself before reading the root-owned snapshot. CPython's
        # standard stream has closefd=False: closing its wrapper is not enough.
        # fd 2 is the unit's existing journal stream, not the snapshot file.
        try: os.dup2(2, 1)
        except OSError:
            raise ClientError('SERVICE_SNAPSHOT_STDOUT_REDIRECT_FAILED') from None
        service_states = read_service_snapshot(service_state_file, config['units'])
    else:
        service_states = None
    result = post_json(config['origin'], '/v1/nodes/' + config['node_uid'] + '/heartbeat',
                       collect(config, service_states), config['reporting_token'], allow_loopback)
    if result.get('node_uid') != config['node_uid'] or not isinstance(result.get('received_at'), str):
        raise ClientError('RESPONSE_IDENTITY_MISMATCH')
    print('GF_HEARTBEAT_OK', file=sys.stderr if service_state_file else sys.stdout, flush=True)

def atomic_write(path: Path, data: bytes, mode: int) -> None:
    if path.is_symlink(): raise ClientError('TARGET_SYMLINK_REFUSED')
    fd, tmp = tempfile.mkstemp(prefix='.gf-', dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(tmp, path)
        sync_directory(path.parent)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def sync_directory(path: Path) -> None:
    directory = os.open(path, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)

def safe_parent(path: Path, mode: int = 0o755) -> None:
    # Root effects use only fixed paths, never pathnames returned by the server.
    for parent in [path, *path.parents]:
        if parent.is_symlink(): raise ClientError('PARENT_SYMLINK_REFUSED')
    try:
        path.mkdir(parents=True, mode=mode)
    except FileExistsError:
        if not path.is_dir():
            raise ClientError('INSTALL_PARENT_NOT_DIRECTORY') from None
    else:
        # The bootstrap's restrictive umask must not hide a newly created
        # program directory from the systemd DynamicUser reporter.
        path.chmod(mode)
    if path.stat().st_uid != os.geteuid() or path.stat().st_mode & 0o022:
        raise ClientError('UNSAFE_PARENT_OWNER_OR_MODE')

def check_owned_files(root: Path = Path('/')) -> None:
    for p in [SCRIPT, SERVICE, TIMER]:
        target = root / p.relative_to('/')
        if target.exists() and (target.is_symlink() or MARKER.encode() not in target.read_bytes()[:160]):
            raise ClientError('UNOWNED_INSTALL_TARGET')

def install_files(config: dict, source: bytes, root: Path = Path('/')) -> None:
    check_owned_files(root)
    for p, mode in [(CONFIG.parent, 0o700), (SCRIPT.parent, 0o755), (SERVICE.parent, 0o755)]:
        safe_parent(root / p.relative_to('/'), mode)
    if MARKER.encode() not in source[:160]: raise ClientError('INVALID_INSTALLER_SOURCE')
    files = {str(SCRIPT): source, str(SERVICE): SERVICE_TEXT.encode(), str(TIMER): TIMER_TEXT.encode()}
    # Persist credential first. If a later local step fails, repair uses this same
    # identity/credential rather than consuming another ticket.
    atomic_write(root / CONFIG.relative_to('/'), json.dumps(config).encode(), 0o600)
    for p, data in files.items(): atomic_write(root / Path(p).relative_to('/'), data, 0o755 if p == str(SCRIPT) else 0o644)
    manifest = {'protocol': 'ghostfleet-presence-install/v1', 'files': {p: hashlib.sha256(data).hexdigest() for p, data in files.items()}}
    atomic_write(root / MANIFEST.relative_to('/'), json.dumps(manifest).encode(), 0o600)

def systemctl(*args: str) -> None:
    p = subprocess.run(['/usr/bin/systemctl', *args], timeout=50, capture_output=True, check=False)
    if p.returncode: raise ClientError('SYSTEMD_ACTION_FAILED_SEE_LOCAL_JOURNAL')

def install(args) -> None:
    if os.geteuid() != 0: raise ClientError('INSTALL_REQUIRES_OWNER_ROOT_CEREMONY')
    code_from_stdin = getattr(args, 'restore_code_stdin', False)
    if sys.platform != 'linux':
        raise ClientError('LINUX_REQUIRED')
    if code_from_stdin:
        if not args.restore_node or not args.ticket or args.replace:
            raise ClientError('RESTORE_CODE_REQUIRES_UID_AND_TICKET')
        if sys.stdin.isatty():
            raise ClientError('RESTORE_CODE_REQUIRES_PRIVATE_STDIN')
    elif not sys.stdin.isatty():
        raise ClientError('LINUX_INTERACTIVE_TERMINAL_REQUIRED')
    origin = check_origin(args.origin)
    check_owned_files()
    if CONFIG.is_symlink() or MANIFEST.is_symlink(): raise ClientError('TARGET_SYMLINK_REFUSED')
    existing = load_config(CONFIG) if CONFIG.exists() else None
    restore_uid = args.restore_node
    if restore_uid is not None:
        if not UID.fullmatch(restore_uid): raise ClientError('INVALID_NODE_UID')
        if existing and (existing['node_uid'] != restore_uid or existing['origin'] != origin):
            raise ClientError('NODE_IDENTITY_CONFLICT')
        if not args.ticket: raise ClientError('RESTORE_TICKET_REQUIRED')
    elif existing and not args.replace:
        raise ClientError('ALREADY_INSTALLED_USE_REPAIR_OR_EXPLICIT_REPLACE')
    defaults = existing['units'] if restore_uid and existing else DEFAULT_UNITS
    units = {role: getattr(args, role + '_unit') for role in defaults}
    units = {role: defaults[role] if unit is None else unit for role, unit in units.items()}
    if any(not UNIT.fullmatch(v) for v in units.values()): raise ClientError('INVALID_UNIT_MAP')
    ticket = args.ticket or input('Ticket ID: ').strip()
    if not TICKET.fullmatch(ticket): raise ClientError('INVALID_TICKET')
    if restore_uid and existing and existing.get('restore_ticket_id') == ticket:
        finish_restore({**existing, 'units': units})
        return
    if code_from_stdin:
        raw_code = sys.stdin.buffer.readline(10)
        if not re.fullmatch(rb'[0-9]{8}\n', raw_code):
            raise ClientError('INVALID_CODE')
        code = raw_code[:8].decode('ascii')
    else:
        code = input('一次性 8 位短码（输入可见） / One-time 8-digit code (visible): ').strip()
        if not re.fullmatch(r'\d{8}', code, flags=re.ASCII): raise ClientError('INVALID_CODE')
    for parent, mode in [(CONFIG.parent, 0o700), (SCRIPT.parent, 0o755), (SERVICE.parent, 0o755)]:
        safe_parent(parent, mode)
    claim = {'short_code': code}
    if restore_uid:
        claim.update(expected_node_uid=restore_uid, restore=True)
    elif existing:
        claim['expected_node_uid'] = existing['node_uid']
    try: received = post_json(origin, '/v1/enrollment-tickets/' + ticket + '/claim', claim)
    except ClientError as error:
        # Network outcome can be ambiguous. Never automatically claim again.
        raise ClientError(str(error) + '; CLAIM_NOT_RETRIED_REISSUE_SAME_NODE_IF_NEEDED') from None
    config = validate_config({'origin': origin, 'node_uid': received.get('node_uid'),
                              'reporting_token': received.get('reporting_token'), 'units': units})
    expected_uid = restore_uid or (existing and existing['node_uid'])
    if expected_uid and config['node_uid'] != expected_uid:
        raise ClientError('NODE_IDENTITY_CONFLICT')
    if restore_uid:
        config['restore_ticket_id'] = ticket
        finish_restore(config)
    else:
        install_claimed_reporter(config, Path(__file__).read_bytes(), existing)
        print('GF_INSTALLED; SSH_AND_PROVIDER_CONFIG_UNCHANGED')


def install_claimed_reporter(config: dict, source: bytes, existing: dict | None = None) -> None:
    """Install the already-claimed reporter from the managed bootstrap."""
    if existing and existing['node_uid'] != config['node_uid']:
        raise ClientError('NODE_IDENTITY_CONFLICT')
    if existing:
        systemctl('stop', TIMER.name, SERVICE.name)
    install_files(config, source)
    activate_reporter('start')


def activate_reporter(action: str) -> None:
    systemctl('daemon-reload')
    systemctl('enable', '--now', TIMER.name)
    systemctl(action, SERVICE.name)


def finish_restore(config: dict) -> None:
    install_files(config, Path(__file__).read_bytes())
    activate_reporter('restart')
    print('GF_ORIGINAL_NODE_HEARTBEAT_OK ' + config['node_uid'])

def repair() -> None:
    if os.geteuid() != 0: raise ClientError('REPAIR_REQUIRES_ROOT')
    config = load_config(CONFIG)
    install_files(config, Path(__file__).read_bytes())
    systemctl('daemon-reload'); systemctl('enable', '--now', TIMER.name); systemctl('start', SERVICE.name)
    print('GF_REPAIRED; NO_NEW_TICKET_OR_NODE')

def upgrade_journal() -> Path:
    return CONFIG.with_name('presence-upgrade.json')


def read_installed(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ClientError('UPGRADE_INSTALLATION_INCOMPLETE')
    info = path.stat()
    if info.st_uid != os.geteuid() or info.st_mode & 0o022 or info.st_size > limit:
        raise ClientError('UNSAFE_INSTALLED_FILE')
    return path.read_bytes()


def checked_manifest(raw: bytes) -> dict:
    data = json.loads(raw)
    if (not isinstance(data, dict) or data.get('protocol') != 'ghostfleet-presence-install/v1'
        or not isinstance(data.get('files'), dict) or set(data['files']) != {str(SCRIPT), str(SERVICE), str(TIMER)}
        or any(not isinstance(v, str) or not re.fullmatch(r'[a-f0-9]{64}', v) for v in data['files'].values())):
        raise ClientError('INVALID_INSTALL_MANIFEST')
    return data


def validate_units(manifest: dict) -> None:
    for unit in (SERVICE, TIMER):
        if hashlib.sha256(read_installed(unit, 16384)).hexdigest() != manifest['files'][str(unit)]:
            raise ClientError('LOCAL_UNIT_DRIFT')


def clear_upgrade_journal() -> None:
    journal = upgrade_journal()
    journal.unlink()
    sync_directory(journal.parent)


def rollback_upgrade(config: dict) -> None:
    journal = json.loads(read_installed(upgrade_journal(), 512 * 1024))
    if journal.get('node_uid') != config['node_uid'] or journal.get('origin') != config['origin']:
        raise ClientError('UPGRADE_JOURNAL_IDENTITY_MISMATCH')
    manifest_bytes = base64.b64decode(journal['manifest'], validate=True)
    manifest = checked_manifest(manifest_bytes)
    old_script = base64.b64decode(journal['reporter'], validate=True)
    if hashlib.sha256(old_script).hexdigest() != manifest['files'][str(SCRIPT)]:
        raise ClientError('UPGRADE_JOURNAL_DIGEST_MISMATCH')
    validate_units(manifest)
    atomic_write(SCRIPT, old_script, 0o755)
    atomic_write(MANIFEST, manifest_bytes, 0o600)
    systemctl('restart', SERVICE.name)
    clear_upgrade_journal()


def upgrade(args, source=None) -> None:
    """Upgrade an existing reporter without touching its credentials or units."""
    if source is None:
        source = Path(__file__).read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    if args.sha256 != digest or MARKER.encode() not in source[:160]:
        raise ClientError('UPGRADE_ARTIFACT_DIGEST_MISMATCH')
    check_origin(args.origin)
    for parent in (CONFIG.parent, SCRIPT.parent, SERVICE.parent):
        if not parent.is_dir():
            raise ClientError('UPGRADE_INSTALLATION_INCOMPLETE')
        safe_parent(parent)
    config = load_config(CONFIG)
    if config['node_uid'] != args.expected_node_uid or config['origin'] != args.origin:
        raise ClientError('NODE_IDENTITY_CONFLICT')
    journal = upgrade_journal()
    if journal.is_symlink() or journal.exists():
        rollback_upgrade(config)
    old_script = read_installed(SCRIPT, 262144)
    old_manifest = read_installed(MANIFEST, 16384)
    manifest = checked_manifest(old_manifest)
    validate_units(manifest)
    if hashlib.sha256(old_script).hexdigest() != manifest['files'][str(SCRIPT)]:
        raise ClientError('LOCAL_REPORTER_DRIFT')
    systemctl('is-enabled', '--quiet', TIMER.name)
    systemctl('is-active', '--quiet', TIMER.name)
    if source == old_script:
        systemctl('restart', SERVICE.name)
        print('GF_UPGRADE_UNCHANGED ' + VERSION)
        return

    saved = {'node_uid': config['node_uid'], 'origin': config['origin'],
             'reporter': base64.b64encode(old_script).decode(),
             'manifest': base64.b64encode(old_manifest).decode()}
    atomic_write(journal, json.dumps(saved).encode(), 0o600)
    try:
        manifest['files'][str(SCRIPT)] = digest
        atomic_write(SCRIPT, source, 0o755)
        atomic_write(MANIFEST, json.dumps(manifest).encode(), 0o600)
        systemctl('restart', SERVICE.name)
    except (ClientError, OSError, subprocess.TimeoutExpired, KeyboardInterrupt):
        rollback_upgrade(config)
        raise ClientError('GF_UPGRADE_FAILED_ROLLED_BACK') from None
    clear_upgrade_journal()
    print('GF_UPGRADE_OK ' + getattr(args, 'release_version', VERSION))


UPDATE_SERVICE = SERVICE.with_name('ghostfleet-presence-update.service')
UPDATE_TIMER = TIMER.with_name('ghostfleet-presence-update.timer')
UPDATE_UNIT = b"""[Unit]
Description=Check signed GhostFleet presence releases
After=network-online.target

[Service]
Type=oneshot
ExecCondition=/usr/bin/python3 -I /etc/ghostfleet/presence-recovery.py recover-interrupted
ExecStart=/usr/bin/python3 -I /usr/local/libexec/ghostfleet-heartbeat.py check-update
TimeoutStartSec=240
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=/etc/ghostfleet /usr/local/libexec
RuntimeDirectory=ghostfleet-presence
RuntimeDirectoryMode=0700
RuntimeDirectoryPreserve=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
"""
UPDATE_SCHEDULE = b"""[Unit]
Description=Retry GhostFleet presence updates after boot and network outages

[Timer]
OnBootSec=2min
OnUnitInactiveSec=15min
RandomizedDelaySec=2min

[Install]
WantedBy=timers.target
"""


def release_verifier():
    # Select by installed binary only. Never retry a rejected signature.
    for executable in ('/usr/bin/gpgv', '/usr/bin/sqv'):
        if Path(executable).is_file():
            if not os.access(executable, os.X_OK):
                break
            return executable
    raise ClientError('UPDATE_VERIFIER_MISSING')


def release_keyring():
    key = CONFIG.with_name('presence-release.gpg')
    if not key.exists() and not key.is_symlink():
        raise ClientError('UPDATE_TRUST_NOT_PROVISIONED')
    if not read_installed(key, 65536):
        raise ClientError('UPDATE_VERIFIER_MISSING')
    release_verifier()
    return key


def update_units(enable):
    units = [(UPDATE_SERVICE, UPDATE_UNIT), (UPDATE_TIMER, UPDATE_SCHEDULE)]
    rescue = CONFIG.with_name('presence-recovery.py')
    saved = None
    if rescue.is_symlink() or rescue.exists():
        saved = read_installed(rescue, 262144)
        if MARKER.encode() not in saved[:160] or b"commands.add_parser('recover-interrupted')" not in saved:
            raise ClientError('UPDATE_RECOVERY_DRIFT')
    existing = []
    for path, expected in units:
        if path.exists() or path.is_symlink():
            if read_installed(path, 4096) != expected:
                raise ClientError('UPDATE_UNIT_DRIFT')
            existing.append(path)
    if enable:
        safe_parent(CONFIG.parent, 0o700)
        safe_parent(SERVICE.parent)
        release_keyring()
        load_config(CONFIG)
        manifest = checked_manifest(read_installed(MANIFEST, 16384))
        validate_units(manifest)
        current = read_installed(SCRIPT, 262144)
        if (hashlib.sha256(current).hexdigest() != manifest['files'][str(SCRIPT)] or
                ("VERSION = '" + VERSION + "'").encode() not in current.splitlines() or
                b"commands.add_parser('check-update')" not in current):
            raise ClientError('UPDATE_BOOTSTRAP_REQUIRED')
        # Keep a verified, independent copy. Automatic upgrades never change it.
        if b"commands.add_parser('recover-interrupted')" not in current:
            raise ClientError('UPDATE_BOOTSTRAP_REQUIRED')
        if saved != current:
            atomic_write(rescue, current, 0o600)
        for path, expected in units:
            if path not in existing:
                atomic_write(path, expected, 0o644)
        systemctl('daemon-reload')
        systemctl('enable', '--now', UPDATE_TIMER.name)
        systemctl('is-active', '--quiet', UPDATE_TIMER.name)
        print('GF_UPDATE_TIMER_ACTIVE')
    elif existing or rescue.exists():
        if UPDATE_TIMER in existing:
            systemctl('disable', '--now', UPDATE_TIMER.name)
        for path in existing:
            path.unlink()
        rescue.unlink(missing_ok=True)
        systemctl('daemon-reload')


def resume_updates():
    # A paired node may be offline or awaiting its release trust anchor.
    # Never spend a second ticket or undo a working reporting identity.
    try:
        if UPDATE_TIMER.exists() or UPDATE_TIMER.is_symlink():
            # An existing timer may have been stopped for rollback. Only an
            # explicit enable-updates may override that operational decision.
            systemctl('is-enabled', '--quiet', UPDATE_TIMER.name)
            systemctl('is-active', '--quiet', UPDATE_TIMER.name)
        update_units(True)
    except ClientError as error:
        print('GF_UPDATE_PENDING', str(error), file=sys.stderr)
    except (OSError, subprocess.TimeoutExpired):
        print('GF_UPDATE_PENDING LOCAL_CHECK_FAILED', file=sys.stderr)


def release_bytes(origin, name, limit):
    url = check_origin(origin) + '/bootstrap/' + name
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
        with opener.open(request, timeout=12) as response:
            if response.status != 200 or response.geturl() != url:
                raise ClientError('UPDATE_RESPONSE_INVALID')
            raw = response.read(limit + 1)
    except urllib.error.HTTPError as error:
        error.close()
        if error.code in (403, 404):
            part = {'stable.txt': 'INDEX', 'stable.txt.sig': 'SIGNATURE'}.get(name, 'ARTIFACT')
            raise ClientError(f'UPDATE_{part}_HTTP_{error.code}') from None
        raise ClientError('UPDATE_UNAVAILABLE_RETRY_NEXT_INTERVAL') from None
    except OSError:
        raise ClientError('UPDATE_UNAVAILABLE_RETRY_NEXT_INTERVAL') from None
    if not raw or len(raw) > limit:
        raise ClientError('UPDATE_SIZE_INVALID')
    return raw


def verified_release(origin, key):
    raw = release_bytes(origin, 'stable.txt', 512)
    sig = release_bytes(origin, 'stable.txt.sig', 8192)
    with tempfile.TemporaryDirectory() as work:
        doc, proof = Path(work)/'index', Path(work)/'index.sig'
        doc.write_bytes(raw)
        proof.write_bytes(sig)
        verifier = release_verifier()
        if verifier == '/usr/bin/gpgv':
            args = ['--homedir', work, '--keyring', str(key), str(proof), str(doc)]
        else:
            args = ['--keyring', str(key), '--signature-file', str(proof), str(doc)]
        result = subprocess.run([verifier, *args], timeout=10, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'HOME': work})
        if result.returncode:
            raise ClientError('UPDATE_SIGNATURE_INVALID')
    match = re.fullmatch(rb'ghostfleet-presence/v1 stable ([0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}) ([a-f0-9]{64}) ([0-9]{10}) ([0-9]{10})\n', raw)
    if not match:
        raise ClientError('UPDATE_INDEX_INVALID')
    version, digest, start, end = (s.decode('ascii') for s in match.groups())
    if not (int(start) <= time.time() < int(end) <= int(start) + 86400):
        raise ClientError('UPDATE_INDEX_EXPIRED_OR_FUTURE')
    return version, digest


def check_update():
    # Called under the same maintenance lock as manual upgrade and removal.
    for directory in (CONFIG.parent, SCRIPT.parent, SERVICE.parent):
        safe_parent(directory)
    config = load_config(CONFIG)
    if upgrade_journal().exists() or upgrade_journal().is_symlink():
        rollback_upgrade(config)
        print('GF_UPGRADE_RECOVERED')
        return
    manifest = checked_manifest(read_installed(MANIFEST, 16384))
    validate_units(manifest)
    current = read_installed(SCRIPT, 262144)
    old_digest = hashlib.sha256(current).hexdigest()
    if manifest['files'][str(SCRIPT)] != old_digest:
        raise ClientError('LOCAL_REPORTER_DRIFT')
    origin = config['origin']
    version, digest = verified_release(origin, release_keyring())
    def number(value):
        return tuple(map(int, value.split('.')))
    def matches_version(source, value):
        return source.splitlines().count(("VERSION = '" + value + "'").encode()) == 1
    if not matches_version(current, VERSION):
        raise ClientError('UPDATE_RUNNING_VERSION_CHANGED')
    if number(version) <= number(VERSION):
        if version == VERSION and digest == old_digest:
            print('GF_UPGRADE_UNCHANGED ' + VERSION)
            return
        raise ClientError('UPDATE_DOWNGRADE_OR_REPACK')
    source = release_bytes(origin, digest + '.py', 262144)
    if hashlib.sha256(source).hexdigest() != digest or not matches_version(source, version):
        raise ClientError('UPDATE_ARTIFACT_MISMATCH')
    upgrade(argparse.Namespace(sha256=digest, expected_node_uid=config['node_uid'],
                               origin=origin, release_version=version), source)

def remove() -> None:
    if os.geteuid() != 0: raise ClientError('REMOVE_REQUIRES_ROOT')
    check_owned_files()
    if not MANIFEST.is_file() or MANIFEST.is_symlink(): raise ClientError('INSTALL_MANIFEST_REQUIRED')
    data = json.loads(MANIFEST.read_text())
    if data.get('protocol') != 'ghostfleet-presence-install/v1' or set(data.get('files', {})) != {str(SCRIPT), str(SERVICE), str(TIMER)}:
        raise ClientError('INVALID_INSTALL_MANIFEST')
    for p in [SCRIPT, SERVICE, TIMER]:
        if p.exists() and hashlib.sha256(p.read_bytes()).hexdigest() != data['files'][str(p)]:
            raise ClientError('LOCAL_DRIFT_REVIEW_BEFORE_REMOVE')
    update_units(False)
    systemctl('disable', '--now', TIMER.name); systemctl('stop', SERVICE.name)
    for p in [SCRIPT, SERVICE, TIMER, CONFIG, MANIFEST]:
        if p.is_symlink(): raise ClientError('TARGET_SYMLINK_REFUSED')
        p.unlink(missing_ok=True)
    systemctl('daemon-reload')
    print('GF_REMOVED; REVOKE_REPORTING_IN_PANEL_SEPARATELY; SSH_UNCHANGED')

@contextmanager
def maintenance_lock():
    import fcntl

    lock_dir = LOCK_DIR
    safe_parent(lock_dir, 0o700)
    fd = os.open(lock_dir / 'maintenance.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'rb') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ClientError('LOCAL_MAINTENANCE_IN_PROGRESS') from None
        yield


def require_clean_upgrade():
    journal = upgrade_journal()
    if journal.exists() or journal.is_symlink():
        raise ClientError('UPGRADE_RECOVERY_REQUIRED_RERUN_PINNED_UPGRADE')


def recover_interrupted() -> int:
    journal = upgrade_journal()
    if journal.exists() or journal.is_symlink():
        rollback_upgrade(load_config(CONFIG))
        print('GF_UPGRADE_RECOVERED')
        return 1  # ExecCondition skips the network check for this cycle.
    return 0


def mutate(args) -> int | None:
    if sys.platform != 'linux' or os.geteuid() != 0:
        raise ClientError('LINUX_ROOT_REQUIRED')
    with maintenance_lock():
        if args.action == 'recover-interrupted':
            return recover_interrupted()
        if args.action == 'check-update':
            check_update()
            return
        if args.action == 'upgrade':
            upgrade(args)
            resume_updates()
            return
        require_clean_upgrade()
        if args.action == 'enable-updates':
            update_units(True)
            return
        if args.action == 'resume-updates':
            resume_updates()
            return
        if args.action == 'install': install(args)
        elif args.action == 'repair': repair()
        elif args.action == 'remove':
            remove()
            return
        else:
            raise ClientError('UNKNOWN_MAINTENANCE_ACTION')
        resume_updates()


def uplink_snapshot(expected=(), sys_net=Path('/sys/class/net')):
    """Read-only local hints. No network packets, identity claims or route changes."""
    def ip(*args):
        raw = subprocess.run(['/usr/sbin/ip', '-j', *args], check=True,
                             capture_output=True, timeout=2).stdout
        rows = json.loads(raw)
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError
        return rows

    def inventory():
        return {path.name for path in sys_net.iterdir() if (path / 'device').exists()}

    def links():
        # ip -d also reports changing counters and timers. Compare only
        # link identity, state and the bonding fields used by uplink_state.
        result = {}
        for row in ip('-d', 'link', 'show'):
            link = {k: row.get(k) for k in ('ifindex', 'master', 'flags')}
            info = row.get('linkinfo') or {}
            if info.get('info_kind') == 'bond':
                data = info.get('info_data', {})
                link['linkinfo'] = {'info_kind': 'bond', 'info_data': {
                    k: data.get(k) for k in ('mode', 'active_slave')}}
            result[row['ifname']] = link
        return result

    def defaults():
        # Ignore the ticking lifetime of IPv6 router advertisements.
        return {family: [{k: v for k, v in row.items() if k != 'expires'}
                         for row in ip(flag, 'route', 'show', 'default')]
                for family, flag in [('inet', '-4'), ('inet6', '-6')]}

    def address_sample(owners):
        # A lease countdown and row ordering are not address transitions.
        result = {}
        for row in ip('address', 'show'):
            name = row['ifname']
            if name not in owners:
                continue
            if name in result:
                raise ValueError
            fields = ('family', 'local', 'prefixlen', 'scope', 'tentative', 'dadfailed', 'deprecated')
            items = [{k: a.get(k) for k in fields} for a in row['addr_info'] if a.get('scope') == 'global']
            result[name] = dict(ifindex=row['ifindex'], addr_info=sorted(items, key=json.dumps))
        return result

    try:
        hardware, devices, routes = inventory(), links(), defaults()
        owners = {devices[name].get('master') or name for name in hardware}
        addresses = address_sample(owners)
        # Check again across the sample. A cable move must not splice two paths.
        if hardware != inventory() or devices != links() or routes != defaults() or addresses != address_sample(owners):
            return {}
        ports = hardware | set(expected)
        return {name: uplink_state(name, devices, addresses, routes) if name in hardware else 'MISSING'
                for name in sorted(ports)}
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.SubprocessError):
        return {}


def uplink_state(name, devices, addresses, routes):
    link = devices[name]
    if 'UP' not in link['flags']:
        return 'ADMIN_DOWN'
    if 'LOWER_UP' not in link['flags']:
        return 'NO_CARRIER'
    target = link.get('master') or name
    owner = devices[target]
    if target != name:
        info = owner.get('linkinfo') or {}
        data = info.get('info_data', {})
        if info.get('info_kind') != 'bond' or data.get('mode') != 'active-backup':
            return 'UNKNOWN'
        active = data.get('active_slave')
        if not active or devices[active].get('master') != target or owner.get('master'):
            return 'UNKNOWN'
        if active != name:
            return 'STANDBY'
    if not {'UP', 'LOWER_UP'} <= set(owner['flags']):
        return 'UNKNOWN'
    row = addresses[target]
    if row['ifindex'] != owner['ifindex']:
        return 'UNKNOWN'
    families = {a['family'] for a in row['addr_info'] if a.get('scope') == 'global'
                and a.get('local') and not any(a.get(k) for k in ('tentative', 'dadfailed', 'deprecated'))}
    if not families:
        return 'NO_ADDRESS'
    for family in families:
        for route in routes[family]:
            if (route.get('dev') == target and route.get('type', 'unicast') == 'unicast'
                    and route.get('dst') == 'default'
                    and not {'linkdown', 'dead'} & set(route.get('flags', []))):
                return 'ROUTE_CANDIDATE'
    return 'NO_DEFAULT'


def uplink_notice(expected=(), stream=None):
    ports = uplink_snapshot(expected)
    state = 'LOCAL_ONLY'
    if not ports or any(v == 'UNKNOWN' for v in ports.values()):
        state = 'UNKNOWN'
    elif any(v not in ('ROUTE_CANDIDATE', 'STANDBY') for v in ports.values()) or \
            'ROUTE_CANDIDATE' not in ports.values():
        state = 'GAP'
    print('GF_UPLINKS ' + json.dumps({'local': state, 'ports': ports,
          'tailscale': 'UNVERIFIED', 'cloudflare': 'UNVERIFIED'}, sort_keys=True), file=stream)
    return {'LOCAL_ONLY': 0, 'UNKNOWN': 2, 'GAP': 3}[state]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    p = commands.add_parser('report')
    p.add_argument('--config', type=Path, default=Path(os.getenv('CREDENTIALS_DIRECTORY', str(CONFIG.parent))) / 'presence.json')
    p.add_argument('--service-state-file', type=Path)
    p.add_argument('--allow-loopback-http', action='store_true', help='isolated local tests only; never permits public HTTP')
    commands.add_parser('probe')
    p = commands.add_parser('uplinks', help='Local inspection only, not transport acceptance')
    p.add_argument('--expect', action='append', default=[], metavar='INTERFACE')
    p = commands.add_parser('install')
    p.add_argument('--origin', required=True); p.add_argument('--ticket')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--replace', action='store_true')
    mode.add_argument('--restore-node', metavar='NODE_UID')
    p.add_argument('--restore-code-stdin', action='store_true',
                   help='root-only recovery: read the eight-digit short code and LF from private stdin')
    for role in DEFAULT_UNITS: p.add_argument('--' + role + '-unit')
    p = commands.add_parser('upgrade')
    p.add_argument('--origin', required=True)
    p.add_argument('--expected-node-uid', required=True)
    p.add_argument('--sha256', required=True)
    commands.add_parser('repair'); commands.add_parser('remove')
    commands.add_parser('check-update'); commands.add_parser('enable-updates')
    commands.add_parser('recover-interrupted')
    args = parser.parse_args()
    try:
        if args.action == 'report':
            report(load_config(args.config, args.allow_loopback_http), args.allow_loopback_http, args.service_state_file)
        elif args.action == 'probe': probe()
        elif args.action == 'uplinks': return uplink_notice(args.expect)
        else:
            result = mutate(args)
            if args.action == 'recover-interrupted':
                return result
            if args.action not in ('remove', 'check-update', 'enable-updates'):
                uplink_notice(stream=sys.stderr)
        return 0
    except ClientError as error:
        print('GF_ERROR ' + str(error), file=sys.stderr)
        return 255 if args.action == 'recover-interrupted' else 1
    except (OSError, ValueError, subprocess.TimeoutExpired):
        print('GF_ERROR LOCAL_OPERATION_FAILED; CHECK_CONFIG_THEN_REPAIR_OR_REISSUE_SAME_NODE', file=sys.stderr)
        return 255 if args.action == 'recover-interrupted' else 1
    except KeyboardInterrupt:
        print('GF_ERROR INTERRUPTED; DO_NOT_BLINDLY_REPEAT_CLAIM', file=sys.stderr); return 130

if __name__ == '__main__':
    sys.exit(main())
