"""Run only AFTER independent verification of the complete archive."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys

from archive import decode, require
from guard import Guard, checked, write
from system import ROOT, System, UNITS, UPGRADE, ctl, maintenance, state


def install(guard, path, pin, pairing=None):
    raw = path.read_bytes()
    files = decode(raw, pin)
    unit = UNITS / UPGRADE
    guardian = ROOT / 'guardian.zip'
    with guard.exclusive():
        # The original supervisor remains runnable independently of current.
        # A supervisor ABI change requires a separate migration.
        if os.path.lexists(guardian):
            checked(guardian)
            saved = guardian.read_bytes()
            previous = decode(saved, hashlib.sha256(saved).hexdigest())
            for name in ('__main__.py', 'guard.py', 'system.py', 'archive.py', unit.name):
                require(previous[name] == files[name], 'GUARD_MIGRATION_REQUIRED')
        if os.path.lexists(unit):
            checked(unit)
            require(unit.read_bytes() == files[unit.name], 'FOREIGN_UNIT')
        if pairing:
            require(sys.stdin.isatty(), 'TRUSTED_ROOT_TERMINAL_REQUIRED')
            report = guard.enroll(raw, pin, *pairing,
                                  lambda: input('短码（输入可见） / Short code (visible): '))
        guard.system.check_writer()
        if not os.path.lexists(guardian):
            write(guardian, raw)
        if not os.path.lexists(unit):
            write(unit, files[unit.name], 0o644)
        ctl('daemon-reload')
        ctl('enable', UPGRADE)
        loaded = state(UPGRADE)
        require(loaded['FragmentPath'] == str(unit) and loaded['DropInPaths'] == ''
                and loaded['UnitFileState'] == 'enabled', 'GUARD_UNCONFIRMED')
        guard.prepare(raw, pin)
    # The manager owns the operation even when the caller disconnects.
    subprocess.run(['/usr/bin/systemctl', '--system', 'start', UPGRADE], timeout=420, check=True)
    with guard.exclusive():
        require(guard.active() == pin and not guard.pending.exists() and not guard.journal.exists(),
                'COMMIT_UNCONFIRMED')
        guard.inspect(pin)
        print('GF_PACKAGE_ACTIVE', pin)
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
    require(not args and action in ('run', 'recover') and Path(sys.argv[0]) == ROOT / 'guardian.zip',
            'INVALID_INVOCATION')
    with guard.exclusive(), maintenance():
        print('GF_UPGRADE', guard.run() if action == 'run' else guard.recover())


try:
    sys.exit(main(*sys.argv[1:]))
except ValueError as error:
    code = str(error)
    sys.exit(code if code.isascii() and code.replace('_', '').isalpha() and code.isupper()
             else 'GF_INVALID_INPUT')
except Exception:
    sys.exit('GF_UPGRADE_UNCONFIRMED')
