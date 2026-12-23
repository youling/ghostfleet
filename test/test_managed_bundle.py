"""Isolated directory tests. No host services or real enrollment."""
from hashlib import sha256
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

BASE = Path(__file__).resolve().parents[1] / 'linux'
sys.path.insert(0, str(BASE))
try:
    import archive
    import build
    import feed
    import guard
    import system
finally:
    sys.path.pop(0)


class Fake:
    config = 'identity-v1'
    fail = None
    live = None

    def __init__(self):
        self.activations = []

    def identity(self):
        return self.config

    def check_writer(self):
        pass

    def preflight(self, candidate, old):
        if self.fail == 'config':
            raise ValueError('BAD_CONFIG')

    def activate(self, pin):
        self.activations.append(pin)
        self.live = pin
        if self.fail == 'power':
            raise KeyboardInterrupt()
        if self.fail == 'config-race':
            self.config = 'changed'

    def healthy(self, pin):
        return self.live == pin and self.fail != 'report'

    restore = activate


class Bundle(unittest.TestCase):
    def test_profile_is_bound_and_only_replaces_service_map(self):
        import json
        units = dict(ssh='old.service', tailscaled='tailscaled.service', cloudflared='tunnel.service')
        cfg = dict(node_uid='fixture', units=units, reporting_token='preserved', origin='example.invalid')
        raw = json.dumps(cfg).encode()
        profile = self.root / 'profile'
        with patch.object(system, 'PROFILE', profile), patch.object(system, 'checked'):
            self.assertEqual(system.units_for(cfg), units)
            for data in [dict(node_uid='foreign', units=units), dict(node_uid='fixture', units={}),
                         dict(node_uid='fixture', units=dict(units, ssh='../ssh.service')),
                         dict(node_uid='fixture', units=units, origin='other')]:
                profile.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    system.units_for(cfg)
            wanted = dict(units, ssh='ssh.service')
            profile.write_text(json.dumps(dict(node_uid='fixture', units=wanted)))
            result = system.render(raw, system.units_for(cfg))
            self.assertEqual(json.loads(result), dict(cfg, units=wanted))
            self.assertEqual(system.render(result, wanted), result)

    def test_component_version_without_identity_or_network(self):
        raw = build.package('1.0.2')
        files = archive.decode(raw, sha256(raw).hexdigest())
        for name in ('VERSION', 'app.py', 'reporter.py'):
            (self.root / name).write_bytes(files[name])
        output = subprocess.check_output([sys.executable, '-IB', str(self.root / 'app.py'), 'version'],
                                         env={}, timeout=10, text=True)
        self.assertEqual(output.strip(), '{"bundle": "1.0.2", "reporter": "1.1.8"}')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.system = Fake()
        self.guard = guard.Guard(self.root, self.system)

    def test_legacy_pin_and_package(self):
        raw = build.package('1.0.0')
        self.assertEqual(build.assemble()[0], build.source(build.SCRIPTS / 'heartbeat.py'))
        self.assertEqual(build.package('1.0.0'), raw)
        files = archive.decode(raw, sha256(raw).hexdigest())
        self.assertNotIn('host.pyz', files)
        self.assertNotIn(b'def install(', files['reporter.py'])
        self.assertNotIn(b'def upgrade(', files['reporter.py'])
        self.assertNotIn(b'def check_update(', files['reporter.py'])
        with self.assertRaises(ValueError):
            archive.decode(raw, '0' * 64)
        buf = io.BytesIO(raw)
        with zipfile.ZipFile(buf, 'a') as z:
            z.writestr('../escape', 'data')
        with self.assertRaises(ValueError):
            archive.decode(buf.getvalue(), sha256(buf.getvalue()).hexdigest())
        for v in ('01.2.3', 'v1', 'latest', '0.9.1-dev'):
            with self.assertRaises(ValueError):
                build.package(v)

    def test_reporter_in_isolation(self):
        program = self.root / 'reporter.py'
        program.write_bytes(build.assemble()[1])
        result = subprocess.run([sys.executable, '-I', '-B', '-c',
            'import runpy,sys; m=runpy.run_path(sys.argv[1]); print(m["VERSION"],m["report"].__name__)',
            str(program)], capture_output=True, text=True, check=True)
        self.assertTrue(result.stdout.strip().endswith(' report'))

    def test_systemd_effective_state(self):
        pin = '2' * 64
        override = self.root / 'unit.conf'
        override.write_bytes(system.override(pin))
        service = dict(NeedDaemonReload='no', DropInPaths=str(override),
                       ExecStart=system.command(pin) + ' report', ExecMainExitTimestampMonotonic='5000000',
                       Result='success', ExecMainStatus='0')
        timer = dict(NeedDaemonReload='no', ActiveState='active', UnitFileState='enabled')
        adapter = system.System()
        adapter.before = 4
        with patch.object(system, 'OVERRIDE', override), patch.object(system.time, 'monotonic', return_value=6), \
                patch.object(system, 'state', side_effect=lambda name: timer if name == system.TIMER else service):
            self.assertTrue(adapter.healthy(pin))
            for target, field, value in [(service, 'NeedDaemonReload', 'yes'), (service, 'ExecStart', 'old'),
                                         (service, 'ExecMainExitTimestampMonotonic', '3000000'),
                                         (timer, 'UnitFileState', 'disabled'), (service, 'ExecMainStatus', '1')]:
                with patch.dict(target, {field: value}):
                    self.assertFalse(adapter.healthy(pin))

    def test_rate_limit_retry_only_on_recovery(self):
        error = subprocess.CalledProcessError(1, 'restart')
        adapter = system.System()
        with patch.object(system, 'ensure'), patch.object(system, 'write'), \
                patch.object(system, 'ctl') as ctl, patch.object(system, 'state') as state, \
                patch.object(adapter, 'healthy', return_value=True):
            state.return_value = dict(Result='start-limit-hit')
            ctl.side_effect = [None, error]
            with self.assertRaises(subprocess.CalledProcessError):
                adapter.activate('a'*64)
            self.assertEqual(ctl.call_count, 2)
            ctl.reset_mock()
            ctl.side_effect = [None, error, None, None]
            adapter.restore('b'*64)
            self.assertEqual([call.args[0] for call in ctl.call_args_list],
                             ['daemon-reload', 'restart', 'reset-failed', 'start'])
            ctl.reset_mock()
            state.return_value = dict(Result='exit-code')
            ctl.side_effect = [None, error]
            with self.assertRaises(subprocess.CalledProcessError):
                adapter.restore('b'*64)
            self.assertEqual(ctl.call_count, 2)


@unittest.skipUnless(sys.platform == 'linux', 'native flock, symlink and directory fsync')
class Switch(unittest.TestCase):
    setUp = Bundle.setUp

    def prepare(self, version='1.0.0', host=None):
        raw = build.package(version, host)
        pin = sha256(raw).hexdigest()
        with self.guard.exclusive():
            self.guard.prepare(raw, pin)
        return pin

    def install(self):
        pin = self.prepare()
        self.assertEqual(self.guard.run(), 'ACTIVATED')
        self.assertEqual(self.guard.active(), pin)
        return pin

    def test_repeat_and_real_drift(self):
        pin = self.install()
        self.prepare()
        self.assertEqual(self.guard.run(), 'UNCHANGED')
        self.assertEqual(self.system.activations, [pin])
        self.system.live = 'stale'
        self.prepare()
        self.assertEqual(self.guard.run(), 'ACTIVATED')
        self.assertEqual(self.system.activations, [pin, pin])
        next_pin = self.prepare('1.1.0')
        self.guard.run()
        self.assertEqual(self.guard.active(), next_pin)
        self.guard.inspect(pin)
        with self.assertRaisesRegex(ValueError, 'DOWNGRADE'):
            self.prepare()

    def test_passive_reconcile_and_recovery(self):
        old = self.install()
        raw = build.package('1.2.0')
        new = sha256(raw).hexdigest()
        trusted = (dict(origin='https://updates.example.invalid'), b'test')
        with self.guard.exclusive(), patch.object(feed, 'trust', return_value=trusted) as trust, \
                patch.object(feed, 'fetch') as fetch, patch.object(feed, 'download', return_value=raw) as get:
            fetch.return_value = ('1.0.0', old, 9999999999)
            self.assertEqual(feed.tick(self.guard), 'UNCHANGED')
            self.system.config = 'identity-v2'
            self.assertEqual(feed.tick(self.guard), 'ACTIVATED')
            get.assert_not_called()
            for version in ('0.1.0', '1.0.0'):
                fetch.return_value = (version, new, 9999999999)
                with self.assertRaisesRegex(ValueError, 'DOWNGRADE_OR_REPACK'):
                    feed.tick(self.guard)
            get.assert_not_called()
            fetch.return_value = ('1.2.0', new, 9999999999)
            trust.side_effect = [trusted, (trusted[0], b'rotated')]
            with self.assertRaisesRegex(ValueError, 'UPDATE_TRUST_CHANGED'):
                feed.tick(self.guard)
            trust.side_effect = None
            self.system.fail = 'report'
            with self.assertRaisesRegex(ValueError, 'ACTIVATION_FAILED_ROLLED_BACK'):
                feed.tick(self.guard)
            self.assertEqual(self.guard.active(), old)
            self.assertFalse(self.guard.pending.exists())
            self.system.fail = 'power'
            with self.assertRaises(KeyboardInterrupt):
                feed.tick(self.guard)
            self.system.fail = None
            fetch.reset_mock()
            self.assertEqual(feed.tick(self.guard), 'ROLLED_BACK')
            fetch.assert_not_called()
            self.assertEqual(self.guard.active(), old)
            self.assertEqual(feed.tick(self.guard), 'ACTIVATED')
            self.assertEqual(self.guard.active(), new)

    def test_identity_drift(self):
        old = self.install()
        self.prepare('1.1.0')
        self.system.config = 'other'
        with self.assertRaisesRegex(ValueError, 'CONFIG_CHANGED'):
            self.guard.run()
        self.assertEqual(self.guard.active(), old)
        self.assertEqual(self.system.activations, [old])

    def test_same_version_reloads_changed_configuration(self):
        old = self.install()
        self.system.config = 'new-settings'
        self.prepare()
        self.assertEqual(self.guard.run(), 'ACTIVATED')
        self.prepare()
        self.assertEqual(self.guard.run(), 'UNCHANGED')
        self.assertEqual(self.system.activations, [old, old])

    def test_enroll_stages_before_prompt_and_never_reclaims(self):
        raw = build.package('1.0.0')
        pin = sha256(raw).hexdigest()
        def read_code():
            self.guard.inspect(pin)
            self.assertIsNone(self.guard.active())
            return 'TEST'
        claim = Mock(side_effect=lambda domain, read, **kwargs: read())
        client = dict(first_use=Mock(return_value={}), origin_for=Mock(return_value='https://example.org'),
                      already_reporting=Mock(side_effect=[False, 'uid', 'uid', False]),
                      enroll=claim, pending_report=lambda: 3, EnrollmentError=RuntimeError)
        def pair():
            with self.guard.exclusive(), patch.object(guard.runpy, 'run_path', return_value=client):
                return self.guard.enroll(raw, pin, 'example.org', '0'*64, read_code)
        self.assertEqual(pair()(), 3)
        self.install()
        self.assertEqual(pair()(), 3)
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_IDENTITY_REQUIRED'):
            pair()
        claim.assert_called_once()
        self.assertTrue(claim.call_args.kwargs['panel_first'])

    def test_crash_before_confirmation(self):
        old = self.install()
        new = self.prepare('1.1.0')
        self.system.fail = 'power'
        with self.assertRaises(KeyboardInterrupt):
            self.guard.run()
        self.assertEqual(self.guard.active(), new)
        rebooted = guard.Guard(self.root, Fake())
        with rebooted.exclusive():
            self.assertEqual(rebooted.run(), 'ROLLED_BACK')
            self.assertEqual(rebooted.active(), old)
            self.assertEqual(rebooted.run(), 'IDLE')

    def test_failure_preserves_original(self):
        old = self.install()
        for failure in ('config', 'report', 'config-race'):
            self.prepare('1.1.0')
            self.system.fail = failure
            with self.assertRaises(ValueError):
                self.guard.run()
            self.assertEqual(self.guard.active(), old)
            self.assertEqual(self.system.live, old)
            self.assertFalse(self.guard.journal.exists())

    def test_first_failure_and_lock(self):
        with self.guard.exclusive(), self.assertRaises(BlockingIOError):
            self.prepare()
        self.prepare()
        self.system.fail = 'report'
        with self.assertRaises(ValueError):
            self.guard.run()
        self.assertIsNone(self.guard.active())

    def test_failed_restore_remains_pending(self):
        old = self.install()
        self.prepare('1.1.0')
        self.system.fail = 'report'
        with patch.object(self.system, 'restore', side_effect=ValueError('RESTORE_UNCONFIRMED')):
            with self.assertRaisesRegex(ValueError, 'RESTORE_UNCONFIRMED'):
                self.guard.run()
        self.assertTrue(self.guard.journal.exists())
        self.assertEqual(self.guard.run(), 'ROLLED_BACK')
        self.assertEqual(self.guard.active(), old)
        self.assertFalse(self.guard.journal.exists())

    def test_release_integrity(self):
        pin = self.install()
        with self.assertRaisesRegex(ValueError, 'PACKAGE_FLAVOR'):
            self.prepare('1.1.0', b'test')
        new = self.prepare('1.1.0')
        with self.assertRaisesRegex(ValueError, 'DIFFERENT_PENDING'):
            self.prepare('1.2.0')
        file = self.guard.tree(new) / 'app.py'
        file.unlink()
        file.symlink_to(self.guard.tree(pin) / 'app.py')
        with self.assertRaisesRegex(ValueError, 'UNSAFE'):
            self.guard.run()
        self.assertEqual(self.guard.active(), pin)
