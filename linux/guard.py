"""One writer, one pending upgrade. Crash recovery uses the previous verified tree."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import stat
import tempfile
import time

from archive import MAX_BYTES, check_names, decode, encode, require, version_tuple


def sync(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path, data, mode=0o600):
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(data)
            out.flush()
            os.fchmod(fd, mode)
            os.fsync(fd)
        os.replace(name, path)
        sync(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def checked(path, directory=False):
    st = path.lstat()
    require(st.st_uid == os.geteuid() and not st.st_mode & 0o022 and
            (stat.S_ISDIR(st.st_mode) if directory else
             stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size <= MAX_BYTES),
            'UNSAFE_DIRECTORY' if directory else 'UNSAFE_INSTALLATION')


def ensure(path):
    if not os.path.lexists(path):
        path.mkdir()
        path.chmod(0o755)
        sync(path.parent)
    checked(path, directory=True)


class Guard:
    def __init__(self, root, system):
        self.root, self.system = root, system
        self.current = root / 'current'
        self.releases = root / 'releases'
        self.pending = root / 'pending.json'
        self.journal = root / 'switch.json'
        self.probe = root / 'last-report.json'

    @contextmanager
    def exclusive(self):
        import fcntl
        ensure(self.root)
        fd = os.open(self.root / 'upgrade.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'rb') as lock:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            ensure(self.releases)
            yield

    def tree(self, pin):
        require(re.fullmatch('[0-9a-f]{64}', pin), 'INVALID_RELEASE')
        return self.releases / pin

    def inspect(self, pin):
        directory = self.tree(pin)
        checked(directory, directory=True)
        entries = list(directory.iterdir())
        check_names(p.name for p in entries)
        for p in entries:
            checked(p)
        require(sum(p.stat().st_size for p in entries) <= MAX_BYTES, 'OVERSIZE')
        files = {p.name: p.read_bytes() for p in entries}
        require(sha256(encode(files)).hexdigest() == pin, 'RELEASE_DRIFT')
        return version_tuple(files['VERSION'].decode()), 'host.pyz' in files

    def active(self):
        if not os.path.lexists(self.current):
            return None
        target = os.readlink(self.current)
        pin = Path(target).name
        require(target == str(self.tree(pin)), 'FOREIGN_POINTER')
        return pin

    def select(self, pin):
        if pin is None:
            self.current.unlink(missing_ok=True)
        else:
            self.inspect(pin)
            link = self.root / '.next'
            if link.is_symlink():
                link.unlink()
            link.symlink_to(self.tree(pin))
            os.replace(link, self.current)
        sync(self.root)

    def stage(self, raw, pin):
        files = decode(raw, pin)
        path = self.tree(pin)
        if not os.path.lexists(path):
            with tempfile.TemporaryDirectory(dir=self.releases) as tmp:
                candidate = Path(tmp) / 'release'
                candidate.mkdir()
                for name, content in files.items():
                    write(candidate / name, content, 0o644)
                candidate.chmod(0o755)
                sync(candidate)
                candidate.rename(path)
                sync(self.releases)
        return self.inspect(pin)

    def candidate(self, raw, pin):
        require(not os.path.lexists(self.journal), 'RECOVERY_REQUIRED')
        old = self.active()
        version, host = self.stage(raw, pin)
        if old and old != pin:
            previous, was_private = self.inspect(old)
            require(host == was_private, 'PACKAGE_FLAVOR_CHANGED')
            require(version > previous, 'DOWNGRADE_OR_REPACK')
        return old

    def enroll(self, raw, pin, domain, bootstrap, read_code):
        """Caller holds upgrade.lock. No short code is read until the release is on disk."""
        require(not os.path.lexists(self.pending), 'UPGRADE_PENDING')
        old = self.candidate(raw, pin)
        self.system.check_writer()
        client = runpy.run_path(str(self.tree(pin) / 'enroll-managed.py'))
        try:
            trusted = client['first_use'](domain, bootstrap)
            origin = client['origin_for'](domain)
            uid = client['already_reporting'](origin)
            if not uid:
                require(old is None, 'ORIGINAL_IDENTITY_REQUIRED')
                client['enroll'](domain, read_code, trusted=trusted, expected_pin=bootstrap,
                                 panel_first=True)
                require(client['already_reporting'](origin), 'CLAIM_READBACK_REQUIRED')
            # Rechecking an enrolled node must not bootstrap a competing timer.
            return client['pending_report']
        except client['EnrollmentError'] as error:
            raise ValueError(str(error)) from None

    def prepare(self, raw, pin):
        old = self.candidate(raw, pin)
        request = json.dumps(dict(before=old, after=pin, config=self.system.identity()),
                             sort_keys=True).encode()
        if os.path.lexists(self.pending):
            checked(self.pending)
            require(self.pending.read_bytes() == request, 'DIFFERENT_PENDING_REQUEST')
        else:
            write(self.pending, request)

    def read(self, path):
        checked(path)
        task = json.loads(path.read_bytes())
        keys = {'before', 'after', 'config'}
        require(set(task) == keys or (path == self.journal and set(task) == keys | {'profile'}), 'INVALID_JOURNAL')
        require(self.active() in (task['before'], task['after']), 'CONCURRENT_CHANGE')
        return task

    def recover(self):
        if not os.path.lexists(self.journal):
            return 'IDLE'
        task = self.read(self.journal)
        # Loss of power between durable journal creation and pending unlink.
        if os.path.lexists(self.pending):
            require(self.read(self.pending) == {k: task[k] for k in ('before', 'after', 'config')},
                    'DIFFERENT_PENDING_REQUEST')
            self.pending.unlink()
            sync(self.root)
        self.probe.unlink(missing_ok=True)
        if 'profile' in task:
            self.system.configure(task, restoring=True)
        self.select(task['before'])
        self.system.restore(task['before'])
        self.journal.unlink()
        sync(self.root)
        return 'ROLLED_BACK'

    def run(self, *, approved=None, deadline=None):
        if os.path.lexists(self.journal):
            return self.recover()
        if approved is None and not os.path.lexists(self.pending):
            return 'IDLE'
        if approved is not None:
            require(not os.path.lexists(self.pending), 'UPGRADE_PENDING')
        task = self.read(self.pending) if approved is None else approved
        old, pin = task['before'], task['after']
        try:
            require(self.active() == old, 'CONCURRENT_CHANGE')
            self.inspect(pin)
            if old:
                self.inspect(old)
            require(self.system.identity() == task['config'], 'CONFIG_CHANGED')
            profile = self.system.preflight(self.tree(pin), old)
            expected = task['config']
            if profile:
                task['profile'] = profile
                expected = profile['digest']
            proof = json.dumps(dict(pin=pin, config=expected), sort_keys=True).encode()
            if old == pin and expected == task['config'] and os.path.lexists(self.probe):
                checked(self.probe)
                if self.probe.read_bytes() == proof and self.system.healthy(pin):
                    return 'UNCHANGED'
            if approved is None:
                if profile:
                    write(self.journal, json.dumps(task).encode())
                else:
                    os.replace(self.pending, self.journal)
                    sync(self.root)
            else:
                require(time.time() < deadline, 'INDEX_EXPIRED')
                write(self.journal, json.dumps(task).encode())
        finally:
            if approved is None:
                self.pending.unlink(missing_ok=True)
        try:
            if profile:
                self.system.configure(task)
            self.select(pin)
            self.system.activate(pin)
            require(self.active() == pin and self.system.identity() == expected
                    and self.system.healthy(pin), 'ACTIVATION_UNCONFIRMED')
            self.inspect(pin)
            write(self.probe, proof)
        except Exception:
            self.recover()
            raise ValueError('ACTIVATION_FAILED_ROLLED_BACK') from None
        self.journal.unlink()
        sync(self.root)
        return 'ACTIVATED'
