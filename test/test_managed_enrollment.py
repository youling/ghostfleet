import hashlib
import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import patch


module_path = Path(__file__).resolve().parents[1] / 'scripts/enroll-managed.py'
spec = importlib.util.spec_from_file_location('enroll_managed', module_path)
wizard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wizard)


class EnrollmentTest(unittest.TestCase):
    panel = 'https://panel.example.invalid'
    node = 'https://node.example.invalid'
    trusted = {panel: node}
    script = b'#!/bin/sh\nexit 1\n'

    def opener(self, *, script_body=None, request_result=b'{"ok": true}', advertised_origin=None):
        pin = hashlib.sha256(self.script).hexdigest()
        url = self.node + '/bootstrap/' + pin + '.managed.sh'
        advertised_origin = advertised_origin or self.node
        response = {'ok': True, 'protocol': 'ghostfleet-managed-enrollment/v1', 'node_origin': advertised_origin,
                    'artifact': {'sha256': pin, 'url': advertised_origin + '/bootstrap/' + pin + '.managed.sh'}}
        files = {self.node + wizard.DISCOVERY: json.dumps(response).encode(),
                 url: self.script if script_body is None else script_body,
                 self.node + '/v1/managed-enrollment/requests': request_result}
        calls = []

        def open_url(request, timeout):
            self.assertEqual(request.get_header('User-agent'), 'GhostFleet-Enrollment/1.0')
            calls.append((request.full_url, request.data))
            body = io.BytesIO(files[request.full_url])
            body.status = 201 if request.data else 200
            body.geturl = lambda: request.full_url
            return body

        return SimpleNamespace(open=open_url), calls

    def test_panel_first_asks_once_without_pairing(self):
        opener, calls = self.opener()
        pin = hashlib.sha256(self.script).hexdigest()
        prompts = []
        def launch(argv, *, input, text, env):
            self.assertEqual(json.loads(input), {'short_code':'AB23-CD4567', 'bootstrap_sha256':pin})
            self.assertNotIn('CD4567', str(argv) + str(env))
            return SimpleNamespace(returncode=0)
        wizard.enroll(self.panel[8:], lambda: prompts.append(True) or 'ab23cd4567', self.fail,
            trusted=self.trusted, opener=opener, launch=launch, expected_pin=pin, panel_first=True)
        self.assertEqual(prompts, [True])
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(not body for url, body in calls))

    def test_domain_and_code_pair_then_launch_with_credentials_only_in_stdin(self):
        opener, calls = self.opener()
        shown = []

        def launch(argv, *, input, text, env):
            payload = json.loads(input)
            only_request = json.loads(calls[-1][1])
            self.assertEqual(payload['request_id'], only_request['request_id'])
            self.assertEqual(payload['request_id'], hashlib.sha256(payload['request_secret'].encode()).hexdigest())
            self.assertEqual(shown, [payload['request_id'][-12:]])
            self.assertEqual(payload['short_code'], 'AB2XY3')
            assert_value = ' '.join(argv + list(env.values()))
            self.assertNotIn(payload['request_secret'], assert_value)
            self.assertNotIn(payload['short_code'], assert_value)
            self.assertEqual(Path(argv[1]).read_bytes(), self.script)
            self.assertEqual(argv[2:], ['--origin', self.node])
            return SimpleNamespace(returncode=0)

        wizard.enroll('Panel.Example.Invalid', lambda: 'ab2xy3', shown.append, trusted=self.trusted, opener=opener, launch=launch)
        self.assertEqual(calls[0][0], self.node + wizard.DISCOVERY)

    def test_pinned_first_use_stops_when_discovery_rotates(self):
        opener, calls = self.opener()
        with self.assertRaisesRegex(wizard.EnrollmentError, 'MANAGED_BOOTSTRAP_CHANGED'):
            wizard.enroll('panel.example.invalid', lambda: self.fail(), trusted=self.trusted,
                          opener=opener, expected_pin='f' * 64)
        self.assertEqual(len(calls), 1)

    def test_first_use_cannot_override_delegated_trust(self):
        with patch.object(wizard, 'TRUST_FILE'), patch.object(wizard, 'trusted_origins', return_value=self.trusted):
            with self.assertRaisesRegex(wizard.EnrollmentError, 'UNTRUSTED_ENROLLMENT_DOMAIN'):
                wizard.first_use('panel.example.invalid', 'a' * 64)

    def test_first_use_with_no_policy_has_only_ephemeral_self_trust(self):
        with patch.object(wizard, 'TRUST_FILE') as trust, patch.object(wizard, 'Path') as paths, \
                patch.object(wizard.sys, 'platform', 'linux'), patch.object(wizard.os.path, 'lexists', return_value=False):
            trust.lstat.side_effect = FileNotFoundError
            paths.return_value.read_text.return_value = 'systemd'
            self.assertEqual(wizard.first_use('node.example.invalid', 'a' * 64), {self.node: self.node})
            trust.write_text.assert_not_called()

    def test_wrong_digest_stops_before_pairing_or_prompt(self):
        opener, calls = self.opener(script_body=b'wrong bytes')
        with self.assertRaisesRegex(wizard.EnrollmentError, 'MANAGED_BOOTSTRAP_DIGEST_MISMATCH'):
            wizard.enroll('panel.example.invalid', lambda: self.fail('prompt called'), trusted=self.trusted, opener=opener)
        self.assertEqual(len(calls), 2)

    def test_failed_registration_stops_before_prompt(self):
        opener, _ = self.opener(request_result=b'{"ok": false}')
        with self.assertRaisesRegex(wizard.EnrollmentError, 'ENROLLMENT_REQUEST_NOT_REGISTERED'):
            wizard.enroll('panel.example.invalid', lambda: self.fail('prompt called'), trusted=self.trusted, opener=opener)

    def test_trust_policy_stops_unapproved_domain_or_delegation_before_artifact(self):
        opener, calls = self.opener()
        with self.assertRaisesRegex(wizard.EnrollmentError, 'UNTRUSTED_ENROLLMENT_DOMAIN'):
            wizard.enroll('other.example.invalid', lambda: self.fail('prompt called'), trusted=self.trusted, opener=opener)
        self.assertEqual(calls, [])
        opener, calls = self.opener(advertised_origin='https://other.example.invalid')
        with self.assertRaisesRegex(wizard.EnrollmentError, 'UNTRUSTED_NODE_ORIGIN'):
            wizard.enroll('panel.example.invalid', lambda: self.fail('prompt called'),
                          trusted=self.trusted, opener=opener)
        self.assertEqual(len(calls), 1)

    def test_visible_terminal_input_and_stage_receipt(self):
        from contextlib import redirect_stdout
        transcript = io.StringIO()
        def simulate(domain, read_code, show, **kwargs):
            self.assertEqual(read_code(), 'AB2XY3')
        with patch.object(wizard.sys, 'argv', ['client.py']), patch.object(wizard.os, 'geteuid', return_value=0, create=True), \
                patch.object(wizard.sys.stdin, 'isatty', return_value=True), patch.object(wizard, 'trusted_origins', return_value=self.trusted), \
                patch.object(wizard, 'enroll', side_effect=simulate), patch('builtins.input', side_effect=['panel.example.invalid','AB2XY3']) as prompt, \
                redirect_stdout(transcript):
            self.assertEqual(wizard.main(), 0)
        self.assertIn('visible', prompt.call_args.args[0])
        self.assertIn('Reporter started', transcript.getvalue())
        self.assertNotIn('AB2XY3', transcript.getvalue())

    def test_repeat_on_registered_host_never_prompts_or_claims(self):
        from contextlib import redirect_stdout
        transcript = io.StringIO()
        with patch.object(wizard.sys, 'argv', ['client.py', '--panel-first', self.node[8:], 'a'*64]), \
                patch.object(wizard.os, 'geteuid', return_value=0, create=True), \
                patch.object(wizard.sys.stdin, 'isatty', return_value=True), \
                patch.object(wizard, 'first_use', return_value={self.node:self.node}), \
                patch.object(wizard, 'already_reporting', return_value='node-fixture') as checked, \
                patch.object(wizard, 'local_inventory', return_value={'presence_update':'ACTIVE'}), \
                patch.object(wizard, 'enroll', side_effect=AssertionError('claim')), \
                patch('builtins.input', side_effect=AssertionError('prompt')), redirect_stdout(transcript):
            self.assertEqual(wizard.main(), 3)
        checked.assert_called_once_with(self.node)
        self.assertIn('GF_ENROLL_PARTIAL', transcript.getvalue())
        self.assertIn('CHECK_ORIGINAL_ACCESS', transcript.getvalue())
        self.assertIn('REMOTE_PROOF_REQUIRED', transcript.getvalue())
        self.assertNotIn('GF_ENROLL_UNCHANGED', transcript.getvalue())
        self.assertNotIn('REPORTER_STARTED', transcript.getvalue())

    def test_missing_update_converges_once_without_pairing(self):
        from contextlib import redirect_stdout
        local = {'presence_update': 'MISSING'}
        def install(argv, **kw):
            self.assertEqual(argv[4:], ['--reconcile-uid','node-fixture'])
            self.assertEqual(kw['input'], '\n')
            local['presence_update'] = 'ACTIVE'
            return SimpleNamespace(returncode=0)
        with patch.object(wizard, 'local_inventory', return_value=local), \
             patch.object(wizard.os.path, 'lexists', return_value=True), \
             patch.object(wizard, 'already_reporting', return_value='node-fixture'), \
             patch.object(wizard, 'pinned_stage', return_value=(self.node, 'a'*64, self.script)) as stage, \
             patch.object(wizard.subprocess, 'run', side_effect=install) as run, redirect_stdout(io.StringIO()):
            for _ in range(2):
                self.assertEqual(wizard.reconcile_existing(self.node[8:], 'a'*64, {}, 'node-fixture'), 3)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(stage.call_count, 1)

    def test_unknown_paused_or_no_key_never_downloads(self):
        from contextlib import redirect_stdout
        for state in ('INACTIVE', 'UNKNOWN', 'MISSING', 'REVIEW', 'ACTIVE_NOT_ENABLED'):
            with patch.object(wizard, 'local_inventory', return_value={'presence_update':state}), \
                 patch.object(wizard.os.path, 'lexists', return_value=False), \
                 patch.object(wizard, 'pinned_stage', side_effect=AssertionError), redirect_stdout(io.StringIO()):
                self.assertEqual(wizard.reconcile_existing(self.node[8:], 'a'*64, {}, 'node-fixture'), 3)

    def test_nonprivileged_inspection_never_reads_registration_or_claims(self):
        from contextlib import redirect_stdout
        with patch.object(wizard.sys, 'platform', 'linux'), patch.object(wizard.sys, 'argv', ['app','--inspect']), \
             patch.object(wizard, 'installed_bytes', side_effect=AssertionError), \
             patch.object(wizard, 'enroll', side_effect=AssertionError), \
             patch.object(wizard, 'unit_properties', side_effect=OSError), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(wizard.main(), 3)
            self.assertIn('"presence_update": "UNKNOWN"', out.getvalue())

    def test_registered_units_and_independent_update_timers(self):
        def read(path, names):
            if path.name in ('custom.service','ghostfleet-linux-update.timer'):
                return dict(LoadState='loaded', ActiveState='active', UnitFileState='enabled', NeedDaemonReload='no')
            return dict(LoadState='not-found')
        with patch.object(wizard, 'unit_properties', side_effect=read):
            r = wizard.local_inventory(dict(ssh='ssh.service', tailscaled='tailscaled.service',
                                            cloudflared='custom.service'))
            self.assertEqual((r['cloudflare'], r['presence_update'], r['linux_update']),
                             ('ACTIVE', 'MISSING', 'ACTIVE'))

    def test_existing_state_requires_same_origin_intact_files_and_recent_success(self):
        cfg = {'origin':self.node, 'node_uid':'node-' + str(uuid.uuid4()),
               'reporting_token':'gf_hb_' + 'a'*43, 'units':{'ssh':'sshd.service',
               'tailscaled':'tailscaled.service', 'cloudflared':'cloudflared-ssh.service'}}
        files = {p:p.name.encode() for p in (wizard.PROGRAM, wizard.UNIT, wizard.TIMER)}
        manifest = {'protocol':'ghostfleet-presence-install/v1',
                    'files':{str(p):hashlib.sha256(data).hexdigest() for p, data in files.items()}}
        files[wizard.MANIFEST] = json.dumps(manifest).encode()
        files[wizard.CONFIG] = json.dumps(cfg).encode()
        timer = dict(ActiveState='active', UnitFileState='enabled', LoadState='loaded', NeedDaemonReload='no')
        unit = dict(ActiveState='inactive', LoadState='loaded', NeedDaemonReload='no',
                    Result='success', ExecMainStatus='0', ExecMainExitTimestampMonotonic='900000000')
        with patch.object(wizard.os.path, 'lexists', side_effect=lambda p:p in files), \
                patch.object(wizard, 'installed_bytes', side_effect=files.__getitem__), \
                patch.object(wizard.time, 'monotonic', return_value=1000), \
                patch.object(wizard, 'unit_properties', side_effect=lambda p,n:timer if p == wizard.TIMER else unit):
            self.assertTrue(wizard.already_reporting(self.node))
            with self.assertRaisesRegex(wizard.EnrollmentError, 'ORIGIN_MISMATCH'):
                wizard.already_reporting(self.panel)
            for item,change in [(unit,dict(Result='exit-code')), (unit,dict(ExecMainStatus='1')),
                                (timer,dict(UnitFileState='disabled')), (timer,dict(ActiveState='inactive')),
                                (unit,dict(NeedDaemonReload='yes')), (unit,dict(ExecMainExitTimestampMonotonic='1')),
                                (files,{wizard.CONFIG:b'{}'}), (files,{wizard.MANIFEST:b'invalid'}),
                                (files,{wizard.JOURNAL:b'pending'}), (files,{wizard.PROGRAM:b'drift'})]:
                with patch.dict(item, change), self.assertRaises(wizard.EnrollmentError):
                    wizard.already_reporting(self.node)
            del files[wizard.CONFIG]
            with self.assertRaises(wizard.EnrollmentError):
                wizard.already_reporting(self.node)
            files.clear()
            self.assertFalse(wizard.already_reporting(self.node))

    def test_domain_requires_bare_dns_name(self):
        for domain in ('https://panel.example.invalid', 'example.invalid/path', 'owner@example.invalid', 'localhost'):
            with self.subTest(domain=domain), self.assertRaisesRegex(wizard.EnrollmentError, 'INVALID_DOMAIN'):
                wizard.origin_for(domain)
