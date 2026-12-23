"""A small fixed file set, no extractall, paths, links or executable hooks from input."""
from hashlib import sha256
import io
import re
import zipfile

SUPERVISOR = ('__main__.py', 'archive.py', 'guard.py', 'system.py', 'feed.py',
              'ghostfleet-upgrade.service', 'ghostfleet-linux-update.service', 'ghostfleet-linux-update.timer')
REQUIRED = frozenset((*SUPERVISOR, 'app.py',
                      'reporter.py', 'VERSION', 'enroll-managed.py',
                      'verify_rejoin.py', 'managed_release.py', 'verify_uplinks.py'))
MAX_BYTES = 4 * 1024 * 1024


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def version_tuple(version):
    require(re.fullmatch(r'(?:0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2}', version, re.ASCII),
            'INVALID_VERSION')
    return tuple(map(int, version.split('.')))


def check_names(names):
    require(set(names) in (REQUIRED, REQUIRED | {'host.pyz'}), 'WRONG_CONTENTS')


def encode(files):
    check_names(files)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    require(stream.tell() <= MAX_BYTES, 'OVERSIZE')
    return stream.getvalue()


def decode(raw, pin):
    require(len(raw) <= MAX_BYTES and sha256(raw).hexdigest() == pin, 'UNAPPROVED_PACKAGE')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        check_names(names)
        require(len(set(names)) == len(names) and
                all(entry.compress_type == zipfile.ZIP_STORED for entry in archive.infolist())
                and sum(entry.file_size for entry in archive.infolist()) <= MAX_BYTES, 'INVALID_ARCHIVE')
        files = {name: archive.read(name) for name in names}
    require(encode(files) == raw, 'NON_CANONICAL_ARCHIVE')
    version_tuple(files['VERSION'].decode('ascii'))
    return files
