"""Fresh GitHub-hosted VM only. Synthetic identity and in-process fake heartbeat reply."""
from hashlib import sha256
import json
import os
import pty
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from functools import partial
import ssl
import threading

# CI creates and disposes the entire VM. Refuse any pre-existing enrollment.
if __name__ != '__main__' or os.geteuid() != 0 or sys.argv[1:] != ['--fresh-hosted-runner']:
    sys.exit('FRESH_VM_REQUIRED')

base = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(base / 'linux'))
import build
import archive
import guard
import system
import publish
import feed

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


# Only this fixture redirects the distribution URL to our loopback TLS server.
web = root.parent / 'gf-bundle-test-web'
web.mkdir(mode=0o700)
assets = web / 'bootstrap' / 'linux'
assets.parent.mkdir()
ca = conf / 'fixture.crt'
subprocess.run(['/usr/bin/openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                '-keyout', str(conf / 'fixture.key'), '-out', str(ca), '-days', '1',
                '-subj', '/CN=fixture', '-addext', 'subjectAltName=IP:127.0.0.1'],
               check=True, capture_output=True)
server = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(web)))
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
tls.load_cert_chain(ca, conf / 'fixture.key')
server.socket = tls.wrap_socket(server.socket, server_side=True)
threading.Thread(target=server.serve_forever, daemon=True).start()


def fixture(version, fail=False):
    raw = build.package(version)
    files = archive.decode(raw, sha256(raw).hexdigest())
    for filename in ('system.py', system.UPGRADE, 'ghostfleet-linux-update.service'):
        files[filename] = files[filename].replace(b'/opt/ghostfleet', str(root).encode())
    files['feed.py'] = files['feed.py'].replace(b'url = origin +',
        b'url = "https://127.0.0.1:' + str(server.server_port).encode() + b'" +')
    files['ghostfleet-linux-update.service'] += b'\nEnvironment=SSL_CERT_FILE=' + str(ca).encode() + b'\n'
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
    return archive.encode(files)


def install(version, fail=False, recheck=False):
    data = fixture(version, fail)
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


def wait_for(check):
    stop = time.monotonic() + 35
    while time.monotonic() < stop:
        if check():
            return
        time.sleep(0.3)
    raise AssertionError('TIMER_DEADLINE')


def periodic(old):
    with tempfile.TemporaryDirectory() as temp:
        os.environ['GNUPGHOME'] = temp
        def gpg(*args):
            return subprocess.run(['/usr/bin/gpg', '--batch', *args], check=True,
                                  capture_output=True, timeout=20).stdout
        try:
            gpg('--pinentry-mode', 'loopback', '--passphrase', '', '--quick-gen-key',
                'Fixture <release@example.invalid>', 'ed25519', 'sign', '1d')
            signer = next(l.split(':')[9] for l in gpg('--with-colons', '--list-keys').decode().splitlines()
                          if l.startswith('fpr:'))
            ring = gpg('--export')
            guard.write(feed.RING, ring)
            guard.write(feed.POLICY, json.dumps(dict(origin='https://updates.example.invalid',
                channel='canary', signer=signer, keyring_sha256=sha256(ring).hexdigest())).encode())
            payload = fixture('1.0.3')
            pin = sha256(payload).hexdigest()
            source = root / 'test-package.zip'
            source.write_bytes(payload)
            stage = web / 'staged'
            publish.release('sign', source, '1.0.3', pin, 'public', feed.POLICY, feed.RING, stage)
        finally:
            subprocess.run(['/usr/bin/gpgconf', '--kill', 'gpg-agent'], check=True)
            del os.environ['GNUPGHOME']
    schedule = 'ghostfleet-linux-update.timer'
    poll = 'ghostfleet-linux-update.service'
    # Accelerate only the timer on the disposable test host.
    system.ctl('stop', schedule)
    drop = system.UNITS / (schedule + '.d')
    drop.mkdir()
    (drop / 'fixture.conf').write_text('[Timer]\nOnActiveSec=\nOnActiveSec=1s\n'
        'OnUnitInactiveSec=3s\nAccuracySec=100ms\nRandomizedDelaySec=0\n')
    system.ctl('daemon-reload')
    system.ctl('start', schedule)
    wait_for(lambda: system.state(poll)['ActiveState'] == 'failed')
    assert (root / 'current').resolve().name == old
    assert json.loads((root / 'last-check.json').read_bytes())['result'] == 'UPDATE_HTTP_ERROR'
    # No start or install call. Restore the missing feed and let the next tick retry.
    stage.rename(assets)
    wait_for(lambda: (root / 'current').resolve().name == pin and not (root / 'switch.json').exists()
             and system.state(poll)['ActiveState'] == 'inactive' and system.state(poll)['Result'] == 'success')
    started = system.state(unit.name)['ExecMainExitTimestampMonotonic']
    tick = system.state(poll)['ExecMainExitTimestampMonotonic']
    wait_for(lambda: system.state(poll)['ExecMainExitTimestampMonotonic'] != tick
             and system.state(poll)['ActiveState'] == 'inactive')
    assert system.state(poll)['Result'] == 'success'
    assert system.state(unit.name)['ExecMainExitTimestampMonotonic'] == started
    record = json.loads(subprocess.check_output(['/usr/bin/python3', '-I', '-B', str(root / 'guardian.zip'), 'status']))
    assert record['sha256'] == pin and record['version'] == '1.0.3' and record['channel'] == 'canary'
    assert record['last_check']['result'] == 'UNCHANGED' and record['timer'] == 'active'
    assert system.CONFIG.read_bytes() == identity
    print('REAL_TIMER_OK TLS SIGNED_FEED MISSING RETRY SWITCH UNCHANGED IDENTITY')


try:
    first = install('1.0.0')
    assert system.state('ghostfleet-linux-update.timer')['ActiveState'] == 'active'
    assert (root / 'current').resolve().name == first
    started = system.state(unit.name)['ExecMainExitTimestampMonotonic']
    assert install('1.0.0', recheck=True) == first
    assert system.state(unit.name)['ExecMainExitTimestampMonotonic'] == started
    assert system.CONFIG.read_bytes() == identity
    assert system.state(unit.name)['TimeoutStartUSec'] == '45s'
    profile = dict(node_uid=config['node_uid'], units=dict(config['units'], ssh='fixture-reloaded.service'))
    guard.write(system.PROFILE, json.dumps(profile).encode())
    second = install('1.0.1')
    identity = system.CONFIG.read_bytes()
    assert json.loads(identity) == dict(config, units=profile['units'])
    assert (root / 'current').resolve().name == second
    guard.write(system.PROFILE, json.dumps(dict(profile, units=config['units'])).encode())
    install('1.0.2', fail=True)
    guard.write(system.PROFILE, json.dumps(profile).encode())
    assert (root / 'current').resolve().name == second
    assert not (root / 'switch.json').exists()
    assert system.CONFIG.read_bytes() == identity
    assert system.state(unit.name)['Result'] == 'success'
    assert system.command(second) + ' report' in system.state(unit.name)['ExecStart']
    # Simulate loss of the writer after the atomic switch and before commit.
    # Only the boot-enabled unit may resolve this transaction.
    previous = guard.Guard(root, system.System())
    with previous.exclusive():
        plan = previous.system.preflight(previous.tree(first), second)
        guard.write(previous.journal, json.dumps(dict(before=second, after=first,
                    config=previous.system.identity(), profile=plan)).encode())
        previous.select(first)
    system.ctl('reset-failed', system.UPGRADE)
    system.ctl('start', system.UPGRADE)
    assert previous.active() == second and not previous.journal.exists()
    assert system.state(unit.name)['Result'] == 'success'
    assert system.command(second) + ' report' in system.state(unit.name)['ExecStart']
    assert system.CONFIG.read_bytes() == identity
    print('REAL_SYSTEMD_BUNDLE_OK FIRST REPEAT SWITCH RELOAD ROLLBACK IDENTITY INTERRUPTED ENROLL_RECHECK')
    periodic(second)
finally:
    server.shutdown()
    server.server_close()
    if (system.UNITS / 'ghostfleet-linux-update.timer').exists():
        system.ctl('disable', '--now', 'ghostfleet-linux-update.timer')
    subprocess.run(['/usr/bin/journalctl', '-b', '--no-pager', '-n', '55',
                    '-u', system.UPGRADE, '-u', unit.name, '-u', 'ghostfleet-linux-update.service'])
    system.ctl('disable', '--now', timer.name)
    if (system.UNITS / system.UPGRADE).exists():
        system.ctl('disable', '--now', system.UPGRADE)
