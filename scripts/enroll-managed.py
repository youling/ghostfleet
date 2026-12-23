#!/usr/bin/env python3
"""Trusted target-side entry point for domain and short-code enrollment."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request


DOMAIN = re.compile(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')
DIGEST = re.compile(r'[0-9a-f]{64}')
CODE = re.compile(r'[0-9A-HJKMNP-TV-Z]{6}', re.ASCII | re.IGNORECASE)
DISCOVERY = '/.well-known/ghostfleet-enrollment'
MAX_BOOTSTRAP_BYTES = 262144
TRUST_FILE = Path('/etc/ghostfleet/enrollment-trust.json')


class EnrollmentError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def origin_for(domain):
    try:
        ascii_domain = domain.strip().encode('idna').decode('ascii').lower()
    except UnicodeError:
        raise EnrollmentError('INVALID_DOMAIN') from None
    if len(ascii_domain) > 253 or not DOMAIN.fullmatch(ascii_domain):
        raise EnrollmentError('INVALID_DOMAIN')
    return 'https://' + ascii_domain


def trusted_origins():
    try:
        fd = os.open(TRUST_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_size > 4096:
                raise ValueError()
            pairs = json.loads(stream.read(4097))
        return {origin_for(panel): origin_for(node) for panel, node in pairs.items()}
    except (OSError, AttributeError, TypeError, ValueError, EnrollmentError):
        raise EnrollmentError('ENROLLMENT_TRUST_NOT_CONFIGURED') from None


def download(opener, url, limit, document=None):
    headers = {'User-Agent': 'GhostFleet-Enrollment/1.0',
               'Accept': 'application/json' if document is not None else '*/*'}
    request = urllib.request.Request(url, headers=headers,
        data=None if document is None else json.dumps(document).encode('ascii'))
    if document is not None:
        request.add_header('Content-Type', 'application/json')
    try:
        with opener.open(request, timeout=20) as response:
            if response.status not in ({200} if document is None else {200, 201}) or response.geturl() != url:
                raise EnrollmentError('UNEXPECTED_RESPONSE')
            body = response.read(limit + 1)
    except urllib.error.HTTPError as error:
        with error:
            if document is not None and error.code == 409:
                raise EnrollmentError('PAIRING_CONFLICT_REFRESH_GUIDE') from None
            raise EnrollmentError('ENROLLMENT_ENDPOINT_UNAVAILABLE') from None
    except OSError:
        raise EnrollmentError('ENROLLMENT_ENDPOINT_UNAVAILABLE') from None
    if len(body) > limit:
        raise EnrollmentError('RESPONSE_TOO_LARGE')
    return body


def metadata(raw):
    try:
        document = json.loads(raw)
        if document['ok'] is not True or document['protocol'] != 'ghostfleet-managed-enrollment/v1':
            raise ValueError()
        node_origin = document['node_origin']
        if not isinstance(node_origin, str) or not node_origin.startswith('https://') or origin_for(node_origin[8:]) != node_origin:
            raise ValueError()
        artifact = document['artifact']
        pin = artifact['sha256']
        if not DIGEST.fullmatch(pin) or artifact['url'] != node_origin + '/bootstrap/' + pin + '.managed.sh':
            raise ValueError()
    except (KeyError, TypeError, ValueError, EnrollmentError):
        raise EnrollmentError('INVALID_ENROLLMENT_METADATA') from None
    return node_origin, pin, artifact['url']


def pinned_stage(domain, trusted, opener, expected_pin):
    enrollment_origin = origin_for(domain)
    expected_node_origin = trusted.get(enrollment_origin)
    if expected_node_origin is None:
        raise EnrollmentError('UNTRUSTED_ENROLLMENT_DOMAIN')
    node_origin, pin, url = metadata(download(opener, expected_node_origin + DISCOVERY, 4096))
    if node_origin != expected_node_origin:
        raise EnrollmentError('UNTRUSTED_NODE_ORIGIN')
    if expected_pin is not None and not hmac.compare_digest(expected_pin, pin):
        raise EnrollmentError('MANAGED_BOOTSTRAP_CHANGED')
    script = download(opener, url, MAX_BOOTSTRAP_BYTES)
    if not hmac.compare_digest(hashlib.sha256(script).hexdigest(), pin):
        raise EnrollmentError('MANAGED_BOOTSTRAP_DIGEST_MISMATCH')
    return node_origin, pin, script


def enroll(domain, read_code, show_request=print, *, trusted, opener=None, launch=subprocess.run, expected_pin=None, panel_first=False):
    if opener is None:
        opener = urllib.request.build_opener(NoRedirect())
    node_origin, pin, script = pinned_stage(domain, trusted, opener, expected_pin)
    if panel_first:
        code = read_code().strip().upper()
        if not re.fullmatch(r'[0-9A-HJKMNP-TV-Z]{4}-?[0-9A-HJKMNP-TV-Z]{6}', code, re.ASCII):
            raise EnrollmentError('INVALID_SHORT_CODE')
        payload = {'short_code': code[:4] + '-' + code[-6:], 'bootstrap_sha256': pin}
    else:
        payload = register_pair(opener, node_origin, expected_pin, read_code, show_request)
    launch_host(script, node_origin, payload, launch)


def register_pair(opener, node_origin, expected_pin, read_code, show_request):
    secret = secrets.token_hex(32)
    request_id = hashlib.sha256(secret.encode('ascii')).hexdigest()
    registration = {'request_id': request_id}
    if expected_pin is not None:
        registration['bootstrap_sha256'] = expected_pin
    registered = download(opener, node_origin + '/v1/managed-enrollment/requests', 4096, registration)
    try:
        if json.loads(registered)['ok'] is not True:
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise EnrollmentError('ENROLLMENT_REQUEST_NOT_REGISTERED') from None
    show_request(request_id[-12:])
    code = read_code().strip()
    if not CODE.fullmatch(code):
        raise EnrollmentError('INVALID_SHORT_CODE')
    return {'request_id': request_id, 'request_secret': secret, 'short_code': code.upper()}


def launch_host(script, node_origin, proof, launch, *, reconcile_uid=None):
    with tempfile.TemporaryDirectory(prefix='ghostfleet-enroll-') as temporary:
        path = Path(temporary) / 'managed-bootstrap.sh'
        path.write_bytes(script)
        path.chmod(0o600)
        # No credential in environment, argv, or a persistent file.
        argv = ['/bin/sh', str(path), '--origin', node_origin]
        if reconcile_uid is not None:
            argv += ['--reconcile-uid', reconcile_uid]
        payload = '' if reconcile_uid is not None else json.dumps(proof)
        result = launch(argv, input=payload + '\n', text=True,
            env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8'})
        if result.returncode:
            raise EnrollmentError('MANAGED_BOOTSTRAP_FAILED')


def first_use(domain, pin):
    origin = origin_for(domain)
    if not DIGEST.fullmatch(pin):
        raise EnrollmentError('INVALID_BOOTSTRAP_PIN')
    # A pasted first-use command must never override existing trust policy.
    try:
        TRUST_FILE.lstat()
    except FileNotFoundError:
        pass
    except OSError:
        raise EnrollmentError('ENROLLMENT_TRUST_NOT_CONFIGURED') from None
    else:
        if trusted_origins().get(origin) != origin:
            raise EnrollmentError('UNTRUSTED_ENROLLMENT_DOMAIN')
    if sys.platform != 'linux' or sys.version_info < (3, 10):
        raise EnrollmentError('LINUX_PYTHON_3_10_REQUIRED')
    if not Path('/run/systemd/system').is_dir() or Path('/proc/1/comm').read_text().strip() != 'systemd':
        raise EnrollmentError('SYSTEMD_MANAGER_REQUIRED')
    if os.path.lexists('/etc/openmediavault'):
        raise EnrollmentError('OMV_PROFILE_REQUIRES_OWNER_PREFLIGHT')
    return {origin: origin}


CONFIG = Path('/etc/ghostfleet/presence.json')
MANIFEST = CONFIG.with_name('presence-install.json')
PROGRAM = Path('/usr/local/libexec/ghostfleet-heartbeat.py')
UNIT = Path('/etc/systemd/system/ghostfleet-heartbeat.service')
TIMER = UNIT.with_suffix('.timer')
JOURNAL = CONFIG.with_name('presence-upgrade.json')


def installed_bytes(path):
    for parent in path.parents:
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise EnrollmentError('UNSAFE_REPORTER_INSTALL_PATH')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        forbidden = 0o077 if path == CONFIG else 0o022
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & forbidden:
            raise EnrollmentError('UNSAFE_REPORTER_INSTALL_PATH')
        data = stream.read(MAX_BOOTSTRAP_BYTES + 1)
    if not data or len(data) > MAX_BOOTSTRAP_BYTES:
        raise EnrollmentError('INCOMPLETE_REPORTER_INSTALL')
    return data


def unit_properties(unit, names):
    response = subprocess.run(['/usr/bin/systemctl', '--system', 'show', '--property=' + ','.join(names),
                               '--', unit.name], capture_output=True, text=True, timeout=5, check=True,
                              env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'})
    return dict(line.split('=', 1) for line in response.stdout.splitlines() if '=' in line)


def local_inventory(units=None):
    """Fixed non-secret observations. No panel credentials or user-selected units."""
    groups = {
        'reporter': (TIMER.name,), 'ssh': ('sshd.service', 'ssh.service'),
        'tailscale': ('tailscaled.service',),
        'cloudflare': ('cloudflared.service', 'cloudflared-ssh.service'),
        'k3s_agent': ('k3s-agent.service',), 'k3s_server': ('k3s.service',),
        'presence_update': ('ghostfleet-presence-update.timer',),
        'linux_update': ('ghostfleet-linux-update.timer',),
    }
    if units is not None:
        for role, key in [('ssh', 'ssh'), ('tailscale', 'tailscaled'), ('cloudflare', 'cloudflared')]:
            name = units[key]
            if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.@:-]{0,120}\.service', name):
                raise EnrollmentError('INVALID_REPORTER_CONFIG')
            groups[role] = (name,)

    def check(name):
        try:
            row = unit_properties(Path(name), ['LoadState', 'ActiveState', 'UnitFileState',
                                               'NeedDaemonReload'])
        except (OSError, subprocess.SubprocessError, ValueError):
            return 'UNKNOWN'
        if row.get('LoadState') == 'not-found':
            return 'MISSING'
        if row.get('LoadState') != 'loaded' or row.get('NeedDaemonReload') != 'no':
            return 'REVIEW'
        if row.get('ActiveState') != 'active':
            return 'INACTIVE'
        return 'ACTIVE' if row.get('UnitFileState') == 'enabled' else 'ACTIVE_NOT_ENABLED'

    def group(units):
        states = {check(name) for name in units}
        return next(item for item in ('ACTIVE', 'ACTIVE_NOT_ENABLED', 'UNKNOWN', 'REVIEW',
                                      'INACTIVE', 'MISSING') if item in states)

    return {key: group(units) for key, units in groups.items()}


def pending_report(units=None):
    print('GF_ENROLL_PARTIAL ' + json.dumps(dict(
        local=local_inventory(units) if units is not None else local_inventory(), admin='REMOTE_PROOF_REQUIRED',
        access='CHECK_ORIGINAL_ACCESS',
        components='CONTROLLER_READBACK_REQUIRED',
        runtime='VERIFY_SELECTED_RELEASE_ON_CONTROLLER'), sort_keys=True))
    print('上报器状态不代表远程管理已验收。请沿原节点补齐所选能力，不要重领短码。')
    print('Remote acceptance pending. Reconcile the original node without a new code.')
    return 3


def reconcile_existing(domain, pin, trusted, uid):
    # Only bootstrap a missing, signed presence updater. Never reactivate a
    # paused timer or use a repeat invocation as a provider or SSH grant.
    origin = origin_for(domain)
    print('GF_REPORTER_RECENT_SUCCESS')
    print('GF_ADMIN_TASK_REQUIRED OWNER_BINDING_AND_REMOTE_PROOF_PENDING')
    try:
        inventory = local_inventory()
        if inventory.get('linux_update', 'MISSING') != 'MISSING':
            print('GF_LINUX_UPDATE_STATUS', inventory['linux_update'])
        elif inventory['presence_update'] == 'MISSING':
            key = CONFIG.with_name('presence-release.gpg')
            if not os.path.lexists(key):
                print('GF_UPDATE_PENDING UPDATE_TRUST_NOT_PROVISIONED')
            else:
                _, _, stage = pinned_stage(domain, trusted, urllib.request.build_opener(NoRedirect()), pin)
                launch_host(stage, origin, None, subprocess.run, reconcile_uid=uid)
                if already_reporting(origin) != uid:
                    raise EnrollmentError('REPORTER_RECHECK_FAILED')
        else:
            print('GF_UPDATE_STATUS_UNVERIFIED CHECK_SIGNED_UPDATE_TIMER')
    except (EnrollmentError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print('GF_RECONCILE_PENDING', str(error) if isinstance(error, EnrollmentError)
              else 'LOCAL_CHECK_FAILED', file=sys.stderr)
    return pending_report()


def already_reporting(origin):
    # Never execute a local reporter or send its credentials to check a repeat invocation.
    if not any(os.path.lexists(p) for p in (CONFIG, MANIFEST, PROGRAM, UNIT, TIMER, JOURNAL)):
        return False
    if os.path.lexists(JOURNAL):
        raise EnrollmentError('REPORTER_UPGRADE_IN_PROGRESS')
    try:
        cfg = json.loads(installed_bytes(CONFIG))
        if cfg['origin'] != origin:
            raise EnrollmentError('EXISTING_REPORTER_ORIGIN_MISMATCH')
        if (not re.fullmatch(r'node-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}', cfg['node_uid'])
                or not re.fullmatch(r'gf_hb_[A-Za-z0-9_-]{43}', cfg['reporting_token'])
                or set(cfg['units']) != {'ssh', 'cloudflared', 'tailscaled'}
                or any(not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.@:-]{0,120}\.service', u)
                       for u in cfg['units'].values())):
            raise EnrollmentError('INVALID_REPORTER_CONFIG')
        manifest = json.loads(installed_bytes(MANIFEST))
        actual = {str(p): hashlib.sha256(installed_bytes(p)).hexdigest() for p in (PROGRAM, UNIT, TIMER)}
        if manifest['protocol'] != 'ghostfleet-presence-install/v1' or manifest['files'] != actual:
            raise EnrollmentError('REPORTER_INSTALL_DRIFT')
        common = ['LoadState', 'NeedDaemonReload', 'ActiveState']
        timer = unit_properties(TIMER, common + ['UnitFileState'])
        service = unit_properties(UNIT, common + ['Result', 'ExecMainStatus', 'ExecMainExitTimestampMonotonic'])
        if any(u['LoadState'] != 'loaded' or u['NeedDaemonReload'] != 'no' for u in (timer, service)):
            raise EnrollmentError('REPORTER_UNIT_NOT_READY')
        if timer['ActiveState'] != 'active' or timer['UnitFileState'] != 'enabled':
            raise EnrollmentError('REPORTER_TIMER_NOT_READY')
        ended = int(service['ExecMainExitTimestampMonotonic'])
        # One-shot is normally inactive. Avoid declaring success during a failed or stale run.
        if (service['Result'] != 'success' or service['ExecMainStatus'] != '0' or
                service['ActiveState'] not in ('inactive', 'activating') or ended <= 0 or
                not 0 <= time.monotonic() - ended / 1_000_000 <= 180):
            raise EnrollmentError('REPORTER_RECENT_SUCCESS_UNCONFIRMED')
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError, RecursionError):
        raise EnrollmentError('REPORTER_CHECK_FAILED') from None
    return cfg['node_uid']


def main():
    try:
        if sys.argv[1:] == ['--inspect']:
            if sys.platform != 'linux':
                raise EnrollmentError('LINUX_REQUIRED')
            return pending_report()
        if not hasattr(os, 'geteuid') or os.geteuid() != 0 or not sys.stdin.isatty():
            raise EnrollmentError('TRUSTED_ROOT_TERMINAL_REQUIRED')
        pin = None
        panel_first = len(sys.argv) == 4 and sys.argv[1] == '--panel-first'
        if panel_first or (len(sys.argv) == 4 and sys.argv[1] == '--first-use'):
            domain, pin = sys.argv[2:]
            trusted = first_use(domain, pin)
            if panel_first:
                uid = already_reporting(origin_for(domain))
                if uid:
                    return reconcile_existing(domain, pin, trusted, uid)
        elif len(sys.argv) == 1:
            trusted = trusted_origins()
            domain = input('纳管域名 / Enrollment domain: ')
        else:
            raise EnrollmentError('INVALID_ARGUMENTS')
        enroll(domain, lambda: input('短码（输入可见） / Short code (visible): '),
            lambda identifier: print('请在面板选择此配对请求 / Select this pairing request in the Panel: ' + identifier),
            trusted=trusted, expected_pin=pin, panel_first=panel_first)
        print('设备已配对，心跳上报器已启动。请在面板核对首报与组件状态。')
        print('请逐口复验 TS 和 CF。Verify both transports on every approved uplink.')
        print('本步骤未安装 Tailscale、Cloudflare 或 K3s，也未授予远程控制权限。')
        print('Paired. Reporter started. Check first heartbeat and components in the Console.')
        print('This step does not install Tailscale, Cloudflare or K3s or grant remote control.')
        if panel_first:
            return pending_report()
    except (EnrollmentError, EOFError, KeyboardInterrupt) as error:
        print('GF_ENROLL_ERROR ' + (str(error) if isinstance(error, EnrollmentError) else 'CANCELLED'), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
