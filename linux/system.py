"""systemd adapter. Only the owned heartbeat entry changes, never the providers."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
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


def ctl(*args):
    cmd = ['/usr/bin/systemctl', '--system', *args]
    return subprocess.run(cmd, capture_output=True, check=True, timeout=65,
                          text=True, env={'LC_ALL': 'C', 'PATH': '/usr/bin:/bin'}).stdout


def state(unit):
    fields = ('LoadState,ActiveState,UnitFileState,Result,ExecMainStatus,ExecMainExitTimestampMonotonic,'
              'NeedDaemonReload,FragmentPath,DropInPaths,ExecStart')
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


def override(pin):
    return (f'[Service]\nExecStartPre=\nExecStartPre=-!{command(pin)} probe\n'
            f'ExecStart=\nExecStart={command(pin)} report\n').encode()


class System:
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
        if os.path.lexists(OVERRIDE):
            checked(OVERRIDE.parent, directory=True)
            checked(OVERRIDE)
            require(old and OVERRIDE.read_bytes() == override(old), 'UNOWNED_OVERRIDE')
        reply = subprocess.run(['/usr/bin/python3', '-I', '-B', str(candidate / 'app.py'), 'check'],
                               timeout=10, check=True, capture_output=True, text=True)
        require(reply.stdout.strip() == 'GF_CONFIG_OK ' + candidate.name, 'BAD_CONFIG')
        self.before = 0

    def activate(self, pin, *, restoring=False):
        ensure(OVERRIDE.parent)
        if pin:
            write(OVERRIDE, override(pin), 0o644)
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
                        and OVERRIDE.read_bytes() == override(pin)
                        and command(pin) + ' report' in service['ExecStart'])
        return (selected and service['NeedDaemonReload'] == timer['NeedDaemonReload'] == 'no'
                and timer['ActiveState'] == 'active' and timer['UnitFileState'] == 'enabled'
                and service['Result'] == 'success' and service['ExecMainStatus'] == '0'
                and ended > self.before and 0 <= time.monotonic() - ended < 180)
