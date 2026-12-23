"""Fresh GitHub-hosted VM only. Synthetic identity and in-process fake heartbeat reply."""
from hashlib import sha256
import json
import os
import pty
from pathlib import Path
import subprocess
import sys
import tempfile

# CI creates and disposes the entire VM. Refuse any pre-existing enrollment.
if __name__ != '__main__' or os.geteuid() != 0 or sys.argv[1:] != ['--fresh-hosted-runner']:
    sys.exit('FRESH_VM_REQUIRED')

base = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(base / 'linux'))
import build
import archive
import guard
import system

# Hosted tool caches can have a shared /opt parent. Keep the real guard checks
# and use a private system directory on the disposable VM.
system.ROOT = Path('/var/lib/gf-bundle-fixture')
root = system.ROOT
conf = system.CONFIG.parent
unit = system.UNITS / system.SERVICE
timer = system.UNITS / system.TIMER
legacy = Path('/usr/local/libexec/ghostfleet-heartbeat.py')
snapshot = Path('/run/ghostfleet-heartbeat-services.json')
for path in (root, conf, unit, timer, legacy, snapshot, system.OVERRIDE.parent,
             system.UNITS / system.UPGRADE, system.UNITS / 'ghostfleet-linux-update.service',
             system.UNITS / 'ghostfleet-linux-update.timer', Path('/run/ghostfleet-presence')):
    if os.path.lexists(path):
        sys.exit('NOT_A_FRESH_VM')

# No connection to an enrollment origin. Exercise the real service credentials,
# probe, reporter, manager, package installation, failure and rollback.
legacy_source, _ = build.assemble()
namespace = {'__name__': 'fixture'}
exec(compile(legacy_source, 'heartbeat.py', 'exec'), namespace)
conf.mkdir(mode=0o700)
legacy.parent.mkdir(exist_ok=True)
legacy.write_bytes(b'pass\n')
unit.write_text(namespace['SERVICE_TEXT'])
timer.write_text(namespace['TIMER_TEXT'])
snapshot.touch(mode=0o644)
config = dict(origin='https://node.example.invalid', node_uid='node-' + '1'*8 + '-2222-4333-8444-' + '5'*12,
              reporting_token='gf_hb_' + 'a'*43, units=namespace['DEFAULT_UNITS'])
system.CONFIG.write_text(json.dumps(config))
system.CONFIG.chmod(0o600)
manifest = dict(protocol='ghostfleet-presence-install/v1',
                files={str(p): sha256(p.read_bytes()).hexdigest() for p in (legacy, unit, timer)})
(conf / 'presence-install.json').write_text(json.dumps(manifest))
identity = system.CONFIG.read_bytes()
system.ctl('daemon-reload')
system.ctl('enable', '--now', timer.name)


def install(version, fail=False, recheck=False):
    raw = build.package(version)
    files = archive.decode(raw, sha256(raw).hexdigest())
    for filename in ('system.py', system.UPGRADE, 'ghostfleet-linux-update.service'):
        files[filename] = files[filename].replace(b'/opt/ghostfleet', str(root).encode())
    stub = 'raise ClientError("FIXTURE_FAILURE")' if fail else (
        'return dict(node_uid=path.split("/")[3], received_at="test")')
    files['reporter.py'] += ('\n\ndef post_json(origin, path, *args):\n    ' + stub + '\n').encode()
    if version == '1.0.1':
        # Require the actual report invocation to receive the changed unit map,
        # not just the guard's preflight read of the root-owned file.
        files['reporter.py'] += b"""
original_report = report
def report(config, **kwargs):
    if config['units']['ssh'] != 'fixture-reloaded.service':
        raise ClientError('STALE_CONFIG')
    return original_report(config, **kwargs)
"""
    data = archive.encode(files)
    pin = sha256(data).hexdigest()
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'fixture.zip'
        path.write_bytes(data)
        cmd = ['/usr/bin/python3', '-I', '-B', str(path)]
        if recheck:
            master, slave = pty.openpty()
            try:
                result = subprocess.run(cmd + ['enroll', pin, 'node.example.invalid', 'a'*64],
                                        stdin=slave, timeout=30)
                assert result.returncode == 3
            finally:
                os.close(master)
                os.close(slave)
        else:
            result = subprocess.run(cmd + ['install', pin])
            assert bool(result.returncode) == fail
    return pin


try:
    first = install('1.0.0')
    assert system.state('ghostfleet-linux-update.timer')['ActiveState'] == 'active'
    assert (root / 'current').resolve().name == first
    started = system.state(unit.name)['ExecMainExitTimestampMonotonic']
    assert install('1.0.0', recheck=True) == first
    assert system.state(unit.name)['ExecMainExitTimestampMonotonic'] == started
    assert system.CONFIG.read_bytes() == identity
    config['units'] = dict(config['units'], ssh='fixture-reloaded.service')
    guard.write(system.CONFIG, json.dumps(config).encode())
    identity = system.CONFIG.read_bytes()
    second = install('1.0.1')
    assert (root / 'current').resolve().name == second
    install('1.0.2', fail=True)
    assert (root / 'current').resolve().name == second
    assert not (root / 'switch.json').exists()
    assert system.CONFIG.read_bytes() == identity
    assert system.state(unit.name)['Result'] == 'success'
    assert system.command(second) + ' report' in system.state(unit.name)['ExecStart']
    # Simulate loss of the writer after the atomic switch and before commit.
    # Only the boot-enabled unit may resolve this transaction.
    previous = guard.Guard(root, system.System())
    with previous.exclusive():
        guard.write(previous.journal, json.dumps(dict(before=second, after=first,
                    config=previous.system.identity())).encode())
        previous.select(first)
    system.ctl('reset-failed', system.UPGRADE)
    system.ctl('start', system.UPGRADE)
    assert previous.active() == second and not previous.journal.exists()
    assert system.state(unit.name)['Result'] == 'success'
    assert system.command(second) + ' report' in system.state(unit.name)['ExecStart']
    assert system.CONFIG.read_bytes() == identity
    print('REAL_SYSTEMD_BUNDLE_OK FIRST REPEAT SWITCH RELOAD ROLLBACK IDENTITY INTERRUPTED ENROLL_RECHECK')
finally:
    if (system.UNITS / 'ghostfleet-linux-update.timer').exists():
        system.ctl('disable', '--now', 'ghostfleet-linux-update.timer')
    subprocess.run(['/usr/bin/journalctl', '-b', '--no-pager', '-n', '55',
                    '-u', system.UPGRADE, '-u', unit.name])
    system.ctl('disable', '--now', timer.name)
    if (system.UNITS / system.UPGRADE).exists():
        system.ctl('disable', '--now', system.UPGRADE)
