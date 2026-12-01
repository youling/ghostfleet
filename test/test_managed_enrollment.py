import hashlib
import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock


module_path = Path(__file__).resolve().parents[1] / 'scripts/enroll-managed.py'
spec = importlib.util.spec_from_file_location('enroll_managed', module_path)
wizard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wizard)


class EnrollmentTest(unittest.TestCase):
    panel = 'https://panel.example.invalid'
    node = 'https://node.example.invalid'
    trusted = {panel: node}
    script = b'#!/bin/sh\nexit 1\n'

    def opener(self, *, script_body=None, request_result=b'{"ok": true}', advertised_origin=None, panel_first=False):
        pin = hashlib.sha256(self.script).hexdigest()
        url = self.node + '/bootstrap/' + pin + '.managed.sh'
        advertised_origin = advertised_origin or self.node
        response = {'ok': True, 'protocol': 'ghostfleet-managed-enrollment/v1', 'node_origin': advertised_origin,
                    'artifact': {'sha256': pin, 'url': advertised_origin + '/bootstrap/' + pin + '.managed.sh'}}
        if panel_first:
            response['panel_first'] = True
        files = {self.node + wizard.DISCOVERY: json.dumps(response).encode(),
                 url: self.script if script_body is None else script_body,
                 self.node + '/v1/managed-enrollment/requests': request_result,
                 self.node + '/v1/managed-enrollment/connect': b'{"ok": true, "state":"AWAITING_CONFIRMATION"}',
                 self.node + '/v1/managed-enrollment/status': b'{"ok": true, "state":"BOUND"}'}
        calls = []

        def open_url(request, timeout):
            calls.append((request.full_url, request.data))
            body = io.BytesIO(files[request.full_url])
            body.status = 201 if request.data else 200
            body.geturl = lambda: request.full_url
            return body

        return SimpleNamespace(open=open_url), calls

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

    def test_panel_first_enters_code_before_pairing_and_waits_for_verified_binding(self):
        opener, calls = self.opener(panel_first=True)
        shown = []

        def enter():
            self.assertEqual(len(calls), 2)
            return 'ab2xy3cd45'

        def launch(argv, *, input, text, env):
            paths = [url.rsplit('/', 1)[-1] for url, _ in calls]
            self.assertEqual(paths[-2:], ['connect', 'status'])
            proof = json.loads(input)
            self.assertEqual(proof, json.loads(calls[-1][1]))
            self.assertEqual(proof['short_code'], 'AB2XY3CD45')
            self.assertEqual(shown, [proof['request_id'][-12:]])
            self.assertNotIn(proof['short_code'], ' '.join(argv))
            return SimpleNamespace(returncode=0)

        with mock.patch.object(wizard.time, 'sleep'):
            wizard.enroll('panel.example.invalid', enter, shown.append,
                          trusted=self.trusted, opener=opener, launch=launch)

    def test_enabled_deployment_can_keep_the_existing_device_first_workflow(self):
        opener, calls = self.opener(panel_first=True)
        wizard.enroll('panel.example.invalid', lambda: 'AB2XY3', lambda _: None,
                      trusted=self.trusted, opener=opener, legacy=True,
                      launch=lambda *args, **kwargs: SimpleNamespace(returncode=0))
        self.assertTrue(calls[-1][0].endswith('/requests'))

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

    def test_domain_requires_bare_dns_name(self):
        for domain in ('https://panel.example.invalid', 'example.invalid/path', 'owner@example.invalid', 'localhost'):
            with self.subTest(domain=domain), self.assertRaisesRegex(wizard.EnrollmentError, 'INVALID_DOMAIN'):
                wizard.origin_for(domain)
