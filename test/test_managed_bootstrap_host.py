import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
try:
    spec = importlib.util.spec_from_file_location('managed_bootstrap_host', SCRIPTS / 'managed-bootstrap-host.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
finally:
    sys.path.pop(0)

heartbeat = host.heartbeat
ORIGIN = 'https://node.example.invalid'
UID = 'node-' + '11111111-1111-4111-8111-111111111111'
PROOF = {'request_id': '1' * 64, 'request_secret': '2' * 64, 'short_code': 'ab2xy3'}
RAW = json.dumps(PROOF).encode()
RECEIPT = {'ok': True, 'node_uid': UID, 'profile': host.MANAGED_PROFILE, 'reporting_token': 'gf_hb_' + 'a' * 43}


class ManagedHostStageTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == 'linux', 'real filesystem permissions and lock')
    def test_existing_node_upgrade_then_no_writes(self):
        root = self.config.parent
        for key in ('SCRIPT','SERVICE','TIMER','MANIFEST','UPDATE_TIMER','UPDATE_SERVICE'):
            self.mocked(heartbeat, key, new=root/getattr(heartbeat, key).name)
        src = (SCRIPTS / 'heartbeat.py').read_bytes()
        old = src.replace(heartbeat.VERSION.encode(), b'1.1.3')
        cfg = dict(origin=ORIGIN, node_uid=UID, reporting_token=RECEIPT['reporting_token'],
                   units=heartbeat.DEFAULT_UNITS)
        heartbeat.atomic_write(self.config,json.dumps(cfg).encode(),0o600)
        files = {heartbeat.SCRIPT:old,heartbeat.SERVICE:heartbeat.SERVICE_TEXT.encode(),
                 heartbeat.TIMER:heartbeat.TIMER_TEXT.encode()}
        for path, data in files.items():
            heartbeat.atomic_write(path,data,0o755)
        manifest = dict(protocol='ghostfleet-presence-install/v1',
                        files={str(p):hashlib.sha256(data).hexdigest() for p,data in files.items()})
        heartbeat.atomic_write(heartbeat.MANIFEST,json.dumps(manifest).encode(),0o600)
        self.mocked(heartbeat,'release_keyring')
        self.mocked(heartbeat,'verified_release',
                    return_value=(heartbeat.VERSION,hashlib.sha256(src).hexdigest()))
        self.mocked(host.subprocess,'check_output',return_value=b'not-found\n')
        system = self.mocked(heartbeat,'systemctl')
        host.reconcile_updates(ORIGIN,UID,src)
        self.assertEqual(heartbeat.SCRIPT.read_bytes(),src)
        self.assertTrue(heartbeat.UPDATE_TIMER.is_file())
        self.assertEqual(json.loads(self.config.read_bytes()),cfg)
        self.assertFalse(heartbeat.upgrade_journal().exists())
        system.reset_mock()
        def snapshot():
            return {p.name:(p.stat().st_ino,p.stat().st_mtime_ns,p.read_bytes())
                    for p in root.iterdir() if p.is_file()}
        after = snapshot()
        with self.assertRaisesRegex(heartbeat.ClientError,'TIMER_PRESENT_RECHECK'):
            host.reconcile_updates(ORIGIN,UID,src)
        self.assertEqual(snapshot(),after)
        system.assert_not_called()
        self.claim.assert_not_called()

    def test_signed_update_repair_preserves_claim_and_blocks_ambiguous_state(self):
        current = b"VERSION = '1.1.3'\n"
        source = f"VERSION = '{heartbeat.VERSION}'\n".encode()
        release = (heartbeat.VERSION, hashlib.sha256(source).hexdigest())
        self.mocked(heartbeat, 'load_config', return_value=dict(origin=ORIGIN,node_uid=UID))
        self.mocked(heartbeat, 'read_installed', return_value=current)
        self.mocked(heartbeat, 'checked_manifest', return_value={
            'files':{str(heartbeat.SCRIPT):hashlib.sha256(current).hexdigest()}})
        self.mocked(heartbeat, 'validate_units')
        self.mocked(heartbeat, 'systemctl')
        self.mocked(heartbeat, 'release_keyring')
        signed = self.mocked(heartbeat, 'verified_release', return_value=release)
        self.mocked(host.subprocess, 'check_output', return_value=b'not-found\n')
        upgrade = self.mocked(heartbeat, 'upgrade')
        enable = self.mocked(heartbeat, 'update_units')
        with patch.object(host.os.path,'lexists',return_value=False):
            with self.assertRaisesRegex(heartbeat.ClientError, 'IDENTITY_CONFLICT'):
                host.reconcile_updates(ORIGIN, 'other', source)
            signed.return_value = (heartbeat.VERSION, '0'*64)
            with self.assertRaisesRegex(heartbeat.ClientError, 'NOT_SIGNED'):
                host.reconcile_updates(ORIGIN, UID, source)
            upgrade.assert_not_called()
            enable.assert_not_called()
            signed.return_value = release
            host.reconcile_updates(ORIGIN, UID, source)
            self.assertEqual(upgrade.call_args.args[0].expected_node_uid,UID)
            self.assertEqual(upgrade.call_args.args[1],source)
        with patch.object(host.os.path,'lexists',return_value=True):
            with self.assertRaisesRegex(heartbeat.ClientError, 'TIMER_PRESENT'):
                host.reconcile_updates(ORIGIN, UID, source)
        enable.assert_called_once_with(True)
        upgrade.assert_called_once()
        self.claim.assert_not_called()

    def mocked(self, target, name, **options):
        patcher = patch.object(target, name, **options)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.config = Path(scratch.name) / 'presence.json'
        self.mocked(heartbeat, 'CONFIG', new=self.config)
        self.mocked(heartbeat, 'LOCK_DIR', new=Path(scratch.name) / 'run')
        if sys.platform != 'linux':
            self.mocked(heartbeat, 'maintenance_lock')
        self.preflight = self.mocked(host, 'check_local_host')
        self.paths = self.mocked(host, 'check_install_paths')
        self.claim = self.mocked(heartbeat, 'post_json', return_value=RECEIPT)
        self.activate = self.mocked(heartbeat, 'install_claimed_reporter')

    @unittest.skipUnless(sys.platform == 'linux', 'requires Linux flock')
    def test_pairing_never_races_maintenance_or_claims_with_pending_recovery(self):
        def verify_lock(*args):
            with self.assertRaisesRegex(heartbeat.ClientError, 'MAINTENANCE_IN_PROGRESS'):
                with heartbeat.maintenance_lock():
                    self.fail('maintenance lock was free')
            return RECEIPT
        self.claim.side_effect = self.activate.side_effect = verify_lock
        with heartbeat.maintenance_lock(), self.assertRaisesRegex(heartbeat.ClientError, 'MAINTENANCE_IN_PROGRESS'):
            host.install(ORIGIN, RAW, b'reporter')
        heartbeat.upgrade_journal().touch()
        with self.assertRaisesRegex(heartbeat.ClientError, 'RECOVERY_REQUIRED'):
            host.install(ORIGIN, RAW, b'reporter')
        self.claim.assert_not_called()
        heartbeat.upgrade_journal().unlink()
        host.install(ORIGIN, RAW, b'reporter')
        self.claim.assert_called_once()
        self.activate.assert_called_once()

    def test_host_warns_after_claim_without_reissuing(self):
        with patch.object(sys, 'argv', ['host', '--origin', ORIGIN]), \
                patch.object(sys, 'stdin', io.TextIOWrapper(io.BytesIO(RAW))), \
                patch.object(sys, 'stdout', io.StringIO()) as out, \
                patch.object(sys, 'stderr', io.StringIO()) as err, \
                patch.object(heartbeat, 'uplink_snapshot', return_value={'p1': 'ADMIN_DOWN'}):
            self.assertEqual(host.main(b'reporter'), 0)
            self.assertIn('REPORTER_STARTED', out.getvalue())
            self.assertIn('ADMIN_DOWN', err.getvalue())
            self.assertNotIn(RECEIPT['reporting_token'], err.getvalue())
            self.claim.assert_called_once()

    def test_maintenance_does_not_equate_profile_with_remote_access(self):
        with patch.object(host.subprocess,'run',return_value=host.subprocess.CompletedProcess([],0)) as check, \
                patch.object(heartbeat,'mutate',side_effect=heartbeat.ClientError('UPDATE_TRUST_NOT_PROVISIONED')) as action, \
                patch.object(sys,'stdout',io.StringIO()) as out, patch.object(sys,'stderr',io.StringIO()) as err:
            host.maintenance(b'fixture')
            self.assertEqual(check.call_args.kwargs['input'],b'fixture')
            self.assertEqual(action.call_args.args[0].action,'resume-updates')
            self.assertIn('PROFILE_OK OWNER_BINDING_AND_REMOTE_PROOF_PENDING',out.getvalue())
            self.assertIn('UPDATE_TRUST_NOT_PROVISIONED',err.getvalue())
            self.claim.assert_not_called()

    def test_short_entry_claim_never_replaces_installed_node(self):
        direct = {'short_code':'AB23-CD4567', 'bootstrap_sha256':'a'*64}
        raw = json.dumps(direct).encode()
        host.install(ORIGIN, raw, b'reporter')
        self.claim.assert_called_once_with(ORIGIN, '/v1/managed-enrollment/claim', direct)
        self.config.touch()
        self.mocked(heartbeat, 'load_config', return_value={'node_uid': UID, 'origin': ORIGIN})
        with self.assertRaisesRegex(heartbeat.ClientError, 'ALREADY_REGISTERED'):
            host.install(ORIGIN, raw, b'reporter')
        self.assertEqual(self.claim.call_count, 1)

    def test_preflight_failure_leaves_pairing_and_existing_reporter_intact(self):
        self.preflight.side_effect = heartbeat.ClientError('SYSTEMD_MANAGER_REQUIRED')
        with self.assertRaisesRegex(heartbeat.ClientError, 'SYSTEMD_MANAGER_REQUIRED'):
            host.install(ORIGIN, RAW, b'pinned reporter')
        self.claim.assert_not_called()
        self.paths.assert_not_called()
        self.activate.assert_not_called()

    def test_handoff_claims_once_and_installs_the_embedded_reporter(self):
        host.install(ORIGIN, RAW, b'pinned reporter')
        self.claim.assert_called_once_with(ORIGIN, '/v1/managed-enrollment/claim', {**PROOF, 'short_code': 'AB2XY3'})
        self.activate.assert_called_once_with({'origin': ORIGIN, 'node_uid': UID,
            'reporting_token': RECEIPT['reporting_token'], 'units': heartbeat.DEFAULT_UNITS}, b'pinned reporter', None)

    def test_existing_uid_is_checked_by_the_server_and_ambiguous_claim_is_never_retried(self):
        self.config.touch()
        config = {'origin': ORIGIN, 'node_uid': UID}
        self.claim.side_effect = heartbeat.ClientError('NETWORK_OR_TLS_FAILURE')
        with patch.object(heartbeat, 'load_config', return_value=config), \
                self.assertRaisesRegex(heartbeat.ClientError, 'MANAGED_CLAIM_NOT_RETRIED'):
            host.install(ORIGIN, RAW, b'pinned reporter')
        self.claim.assert_called_once_with(ORIGIN, '/v1/managed-enrollment/claim',
            {**PROOF, 'short_code': 'AB2XY3', 'expected_node_uid': UID})
        self.activate.assert_not_called()

    def test_existing_origin_must_match_before_network_claim(self):
        self.config.touch()
        with patch.object(heartbeat, 'load_config', return_value={'origin': 'https://other.example.invalid', 'node_uid': UID}), \
                self.assertRaisesRegex(heartbeat.ClientError, 'EXISTING_REPORTER_ORIGIN_MISMATCH'):
            host.install(ORIGIN, RAW, b'pinned reporter')
        self.claim.assert_not_called()

    def test_proof_rejects_extra_fields_and_receipt_rejects_privileged_fields(self):
        with self.assertRaisesRegex(heartbeat.ClientError, 'INVALID_MANAGED_PAIRING_PROOF'):
            host.install(ORIGIN, json.dumps({**PROOF, 'role': 'controller'}).encode(), b'pinned reporter')
        self.claim.assert_not_called()
        self.claim.return_value = {**RECEIPT, 'role': 'controller'}
        with self.assertRaisesRegex(heartbeat.ClientError, 'INVALID_MANAGED_REPORTER_RECEIPT'):
            host.install(ORIGIN, RAW, b'pinned reporter')
        self.activate.assert_not_called()
