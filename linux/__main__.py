"""Run only AFTER independent verification of the complete archive."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from archive import SUPERVISOR, decode, require
import feed
from guard import Guard, checked, write
from system import ROOT, System, UNITS, UPGRADE, ctl, maintenance, state

POLL = 'ghostfleet-linux-update.service'
SCHEDULE = 'ghostfleet-linux-update.timer'


def install(guard, path, pin, pairing=None):
    raw = path.read_bytes()
    files = decode(raw, pin)
    units = [UNITS / name for name in (UPGRADE, POLL, SCHEDULE)]
    guardian = ROOT / 'guardian.zip'
    with guard.exclusive():
        # The original supervisor remains runnable independently of current.
        # A supervisor ABI change requires a separate migration.
        if os.path.lexists(guardian):
            checked(guardian)
            saved = guardian.read_bytes()
            previous = decode(saved, hashlib.sha256(saved).hexdigest())
            for name in SUPERVISOR:
                require(previous[name] == files[name], 'GUARD_MIGRATION_REQUIRED')
        for unit in units:
            if os.path.lexists(unit):
                checked(unit)
                require(unit.read_bytes() == files[unit.name], 'FOREIGN_UNIT')
            else:
                require(state(unit.name)['LoadState'] == 'not-found', 'FOREIGN_UNIT')
        if pairing:
            require(sys.stdin.isatty(), 'TRUSTED_ROOT_TERMINAL_REQUIRED')
            report = guard.enroll(raw, pin, *pairing,
                                  lambda: input('短码（输入可见） / Short code (visible): '))
        guard.system.check_writer()
        if not os.path.lexists(guardian):
            write(guardian, raw)
        for unit in units:
            if not os.path.lexists(unit):
                write(unit, files[unit.name], 0o644)
        ctl('daemon-reload')
        for unit in units:
            row = state(unit.name)
            require(row['LoadState'] == 'loaded' and row['FragmentPath'] == str(unit)
                    and row['DropInPaths'] == '' and row['NeedDaemonReload'] == 'no', 'UNIT_UNCONFIRMED')
        ctl('enable', UPGRADE)
        require(state(UPGRADE)['UnitFileState'] == 'enabled', 'GUARD_UNCONFIRMED')
        guard.prepare(raw, pin)
    # The manager owns the operation even when the caller disconnects.
    subprocess.run(['/usr/bin/systemctl', '--system', 'start', UPGRADE], timeout=420, check=True)
    with guard.exclusive():
        require(guard.active() == pin and not guard.pending.exists() and not guard.journal.exists(),
                'COMMIT_UNCONFIRMED')
        guard.inspect(pin)
        print('GF_PACKAGE_ACTIVE', pin)
        marker = ROOT / 'schedule-installed'
        if not os.path.lexists(marker):
            ctl('enable', '--now', SCHEDULE)
            write(marker, b'v1\n')
        checked(marker)
        timer = state(SCHEDULE)
        if timer['UnitFileState'] != 'enabled' or timer['ActiveState'] != 'active':
            print('GF_AUTOUPDATE_PAUSED')
        elif not feed.POLICY.exists() or not feed.RING.exists():
            print('GF_AUTOUPDATE_TRUST_PENDING')
        else:
            feed.trust()
            print('GF_AUTOUPDATE_SCHEDULED')
    if pairing:
        return report()


def main(action, *args):
    require(sys.platform == 'linux' and os.geteuid() == 0, 'LINUX_OWNER_REQUIRED')
    checked(ROOT.parent, directory=True)
    checked(UNITS, directory=True)
    guard = Guard(ROOT, System())
    if action == 'install' and len(args) == 1:
        return install(guard, Path(sys.argv[0]), args[0])
    if action == 'enroll' and len(args) == 3:
        return install(guard, Path(sys.argv[0]), args[0], args[1:])
    require(not args and action in ('run', 'recover', 'poll', 'status') and Path(sys.argv[0]) == ROOT / 'guardian.zip',
            'INVALID_INVOCATION')
    if action == 'status':
        with guard.exclusive():
            print(json.dumps(feed.status(guard, state(SCHEDULE)), sort_keys=True))
        return
    with guard.exclusive(), maintenance():
        if action == 'poll':
            print('GF_AUTOUPDATE', feed.tick(guard))
            return
        print('GF_UPGRADE', guard.run() if action == 'run' else guard.recover())


try:
    sys.exit(main(*sys.argv[1:]))
except ValueError as error:
    code = str(error)
    sys.exit(code if code.isascii() and code.replace('_', '').isalpha() and code.isupper()
             else 'GF_INVALID_INPUT')
except Exception:
    sys.exit('GF_UPGRADE_UNCONFIRMED')
