"""systemd adapter. Only the owned heartbeat entry changes, never the providers."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import subprocess
import time

from archive import require
from guard import checked, ensure, sync, write

ROOT = Path('/opt/ghostfleet')
UNITS = Path('/etc/systemd/system')
CONFIG = Path('/etc/ghostfleet/presence.json')
SERVICE = 'ghostfleet-heartbeat.service'
TIMER = 'ghostfleet-heartbeat.timer'
OVERRIDE = UNITS / (SERVICE + '.d') / '50-ghostfleet-bundle.conf'
UPGRADE = 'ghostfleet-upgrade.service'
PROFILE = CONFIG.with_name('linux-profile.json')


def ctl(*args):
    cmd = ['/usr/bin/systemctl', '--system', *args]
    return subprocess.run(cmd, capture_output=True, check=True, timeout=65,
                          text=True, env={'LC_ALL': 'C', 'PATH': '/usr/bin:/bin'}).stdout


def state(unit):
    fields = ('LoadState,ActiveState,UnitFileState,Result,ExecMainStatus,ExecMainExitTimestampMonotonic,'
              'NeedDaemonReload,FragmentPath,DropInPaths,ExecStart,ExecStartPre,TimeoutStartUSec,Environment')
    data = ctl('show', '--all', '--property=' + fields, '--', unit)
    return dict(line.split('=', 1) for line in data.splitlines() if '=' in line)


@contextmanager
def maintenance():
    import fcntl
    parent = Path('/run/ghostfleet-presence')
    if not os.path.lexists(parent):
        parent.mkdir(mode=0o700)
    checked(parent, directory=True)
    fd = os.open(parent / 'maintenance.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'rb') as lock:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def command(pin):
    return f'/usr/bin/python3 -I -B {ROOT}/releases/{pin}/app.py'


def override(pin, policy=None):
    extra = ''
    if policy:
        extra = (f"TimeoutStartSec={policy['timeout_seconds']}s\n"
                 f"Environment=GF_HEARTBEAT_REVISION={policy['revision']}\n")
    return (f'[Service]\nExecStartPre=\nExecStartPre=-!{command(pin)} probe\n'
            f'ExecStart=\nExecStart={command(pin)} report\n{extra}').encode()


def valid_policy(value):
    require(isinstance(value, dict) and set(value) == {'revision', 'timeout_seconds'}
            and all(type(v) is int for v in value.values()) and 1 <= value['revision'] <= 999999
            and 30 <= value['timeout_seconds'] <= 59, 'INVALID_HEARTBEAT_POLICY')
    return value


def units_for(config):
    if not os.path.lexists(PROFILE):
        return config['units']
    checked(PROFILE)
    def unique(pairs):
        require(len(dict(pairs)) == len(pairs), 'DUPLICATE_PROFILE_SETTING')
        return dict(pairs)
    data = json.loads(PROFILE.read_bytes(), object_pairs_hook=unique)
    require(isinstance(data, dict) and set(data) == {'node_uid', 'units'}
            and data['node_uid'] == config['node_uid'], 'PROFILE_IDENTITY_MISMATCH')
    units = data['units']
    require(isinstance(units, dict) and set(units) == {'ssh','cloudflared','tailscaled'}
            and all(isinstance(u, str) and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.@:-]{0,120}\.service', u)
                    for u in units.values()), 'INVALID_PROFILE_UNITS')
    return units


def render(raw, units):
    data = json.loads(raw)
    if data['units'] == units:
        return raw
    data['units'] = units
    return json.dumps(data, sort_keys=True, separators=(',', ':')).encode()


def existing_policy(old):
    if not os.path.lexists(OVERRIDE):
        return None
    checked(OVERRIDE.parent, directory=True)
    checked(OVERRIDE)
    content = OVERRIDE.read_bytes()
    require(old and content.startswith(override(old)), 'UNOWNED_OVERRIDE')
    if content == override(old):
        return None
    m = re.fullmatch(rb'TimeoutStartSec=(\d{2})s\nEnvironment=GF_HEARTBEAT_REVISION=(\d{1,6})\n',
                     content[len(override(old)):])
    require(m, 'UNOWNED_OVERRIDE')
    return valid_policy(dict(timeout_seconds=int(m[1]), revision=int(m[2])))


class System:
    policy = None

    def configure(self, task, restoring=False):
        self.restoring = restoring
        plan = task['profile']
        self.policy = plan['previous' if restoring else 'desired']
        if self.policy:
            valid_policy(self.policy)
        current = self.identity()
        allowed = (task['config'], plan['digest']) if restoring else (task['config'],)
        require(current in allowed or (restoring and current == plan.get('restored_digest')), 'CONFIG_CHANGED')
        raw = CONFIG.read_bytes()
        require(sha256(raw).hexdigest() == current, 'CONFIG_CHANGED')
        if not restoring:
            require(units_for(json.loads(raw)) == plan['units'], 'PROFILE_CHANGED')
        updated = render(raw, plan['prior_units' if restoring else 'units'])
        if updated != raw:
            require(self.identity() == current, 'CONFIG_CHANGED')
            write(CONFIG, updated)

    def identity(self):
        checked(CONFIG.parent, directory=True)
        checked(CONFIG)
        return sha256(CONFIG.read_bytes()).hexdigest()

    def check_writer(self):
        # Single writer: require an explicit migration of any prior update channel.
        require(not os.path.lexists(CONFIG.with_name('presence-upgrade.json')), 'LEGACY_RECOVERY_REQUIRED')
        for suffix in ('timer', 'service'):
            unit = 'ghostfleet-presence-update.' + suffix
            require(not os.path.lexists(UNITS / unit) and state(unit)['LoadState'] == 'not-found',
                    'LEGACY_UPDATER_PRESENT')

    def preflight(self, candidate, old):
        self.check_writer()
        manifest = CONFIG.with_name('presence-install.json')
        checked(manifest)
        data = json.loads(manifest.read_bytes())
        require(data['protocol'] == 'ghostfleet-presence-install/v1', 'UNKNOWN_INSTALL')
        for name in (SERVICE, TIMER):
            path = UNITS / name
            checked(path)
            row = state(name)
            require(row['LoadState'] == 'loaded' and row['FragmentPath'] == str(path)
                    and sha256(path.read_bytes()).hexdigest() == data['files'][str(path)]
                    and row['DropInPaths'] in (('', str(OVERRIDE)) if name == SERVICE else ('',)),
                    'UNIT_OWNERSHIP_REQUIRED')
        legacy = Path('/usr/local/libexec/ghostfleet-heartbeat.py')
        checked(legacy)
        require(sha256(legacy.read_bytes()).hexdigest() == data['files'][str(legacy)], 'LEGACY_DRIFT')
        previous = existing_policy(old)
        reply = subprocess.run(['/usr/bin/python3', '-I', '-B', str(candidate / 'app.py'), 'check'],
                               timeout=10, check=True, capture_output=True, text=True)
        require(reply.stdout.strip() == 'GF_CONFIG_OK ' + candidate.name, 'BAD_CONFIG')
        policy = subprocess.run(['/usr/bin/python3', '-I', '-B', str(candidate / 'app.py'), 'policy'],
                                timeout=10, check=True, capture_output=True)
        self.policy = valid_policy(json.loads(policy.stdout))
        raw = CONFIG.read_bytes()
        config = json.loads(raw)
        units = units_for(config)
        self.before = 0
        updated = render(raw, units)
        return dict(previous=previous, desired=self.policy, prior_units=config['units'], units=units,
                    digest=sha256(updated).hexdigest(),
                    restored_digest=sha256(render(updated, config['units'])).hexdigest())

    def activate(self, pin, *, restoring=False):
        ensure(OVERRIDE.parent)
        if pin:
            write(OVERRIDE, override(pin, self.policy), 0o644)
        else:
            OVERRIDE.unlink(missing_ok=True)
            sync(OVERRIDE.parent)
        ctl('daemon-reload')
        self.before = time.monotonic()
        try:
            ctl('restart', SERVICE)
        except subprocess.CalledProcessError:
            # A quick switch, failed probe and rollback can consume the burst
            # budget. Permit exactly one recovery start for the original unit.
            if not restoring or state(SERVICE)['Result'] != 'start-limit-hit':
                raise
            ctl('reset-failed', SERVICE)
            ctl('start', SERVICE)

    def restore(self, pin):
        self.activate(pin, restoring=True)
        require(self.healthy(pin), 'RESTORE_UNCONFIRMED')

    def healthy(self, pin):
        service, timer = state(SERVICE), state(TIMER)
        ended = int(service['ExecMainExitTimestampMonotonic']) / 1_000_000
        if pin is None:
            selected = service['DropInPaths'] == '' and not os.path.lexists(OVERRIDE)
        else:
            selected = (service['DropInPaths'] == str(OVERRIDE)
                        and OVERRIDE.read_bytes() == override(pin, self.policy)
                        and command(pin) + ' report' in service['ExecStart'])
            if self.policy:
                selected = (selected and command(pin) + ' probe' in service['ExecStartPre']
                            and service['TimeoutStartUSec'] == str(self.policy['timeout_seconds']) + 's'
                            and 'GF_HEARTBEAT_REVISION=' + str(self.policy['revision']) in service['Environment'].split()
                            and (getattr(self, 'restoring', False) or
                                 json.loads(CONFIG.read_bytes())['units'] == units_for(json.loads(CONFIG.read_bytes()))))
        return (selected and service['NeedDaemonReload'] == timer['NeedDaemonReload'] == 'no'
                and timer['ActiveState'] == 'active' and timer['UnitFileState'] == 'enabled'
                and service['Result'] == 'success' and service['ExecMainStatus'] == '0'
                and ended > self.before and 0 <= time.monotonic() - ended < 180)
