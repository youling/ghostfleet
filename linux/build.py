"""Deterministic Linux distribution. Inputs are source-controlled files only."""
import argparse
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / 'scripts'
PARTS = ('common', 'report', 'install', 'transaction', 'update', 'lifecycle', 'uplinks', 'cli')


def source(path):
    return path.read_bytes().replace(b'\r\n', b'\n')


def assemble():
    # Keep the pinned single-file presence channel reproducible, byte for byte.
    parts = {name: source(HERE / 'presence' / (name + '.py')) for name in PARTS}
    legacy = b''.join(parts[name] + b'\n' * count
                      for name, count in zip(PARTS, (1, 1, 1, 2, 1, 2, 2, 0), strict=True))
    return legacy, parts['common'] + b'\n' + parts['report']


def package(version, host=None):
    from archive import encode, version_tuple
    version_tuple(version)
    legacy, reporter = assemble()
    if source(SCRIPTS / 'heartbeat.py') != legacy:
        raise ValueError('REGENERATE_COMPATIBILITY_CLIENT')
    files = {k: source(HERE / k) for k in ('app.py', 'archive.py', 'guard.py', 'system.py',
                                           'ghostfleet-upgrade.service', '__main__.py')}
    files.update({k: source(SCRIPTS / k) for k in ('enroll-managed.py', 'verify_rejoin.py',
                                                     'managed_release.py', 'verify_uplinks.py')})
    files.update({'VERSION': version.encode(), 'reporter.py': reporter})
    if host is not None:
        # A private operator build can attach its own already approved application.
        files['host.pyz'] = host
    for name, data in files.items():
        if name.endswith('.py'):
            compile(data, name, 'exec')
    return encode(files)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--regenerate', action='store_true')
    parser.add_argument('--host', type=Path)
    parser.add_argument('output', type=Path, nargs='?')
    args = parser.parse_args()
    if args.regenerate:
        (SCRIPTS / 'heartbeat.py').write_bytes(assemble()[0])
    if args.output:
        data = package(source(HERE / 'VERSION').decode().strip(),
                       args.host.read_bytes() if args.host else None)
        with args.output.open('xb') as f:
            f.write(data)
        print(sha256(data).hexdigest(), ' ', args.output.name, sep='')
    elif not args.regenerate:
        parser.error('missing output')
