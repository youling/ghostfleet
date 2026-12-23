import datetime as dt
import json
from pathlib import Path
import subprocess
import sys
import time
import unittest
import uuid
from tempfile import TemporaryDirectory

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import managed_release as r
sys.path.pop(0)


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.now = int(time.time())
        self.boot = str(uuid.uuid4())
        self.uid = 'node-' + str(uuid.uuid4())
        self.before, self.after = [r.fingerprint([x]) for x in ('initial', 'selected')]
        self.plan = dict(schema='managed-release/v1', node_uid=self.uid, account_id=1000,
                         rejoin_id=str(uuid.uuid4()),
                         components={k: dict(protocol='example/v1', sha256='a'*64, max_runtime_seconds=30)
                                     for k in ('first', 'second')}, before=self.before, after=self.after)
        shared = dict(node_uid=self.uid, boot_id=self.boot, release=r.validate(self.plan), at=self.now)
        self.receipt = dict(**shared, account_id=1000,
                            components={k: dict(sha256='a'*64, service=True, timer=True)
                                        for k in self.plan['components']})
        self.probes = {k: dict(**shared, component=k, policy_digest=self.after,
                               outcome='SUCCEEDED', verified=True) for k in self.plan['components']}

    def test_explicit_uncapped_ordinary_runtime_only(self):
        value = dict(protocol='fleet-job/v1', sha256='a'*64, max_runtime_seconds=None)
        for key, protocol in [('jobs','fleet-job/v1'), ('sessions','fleet-session/v2')]:
            r.validate(dict(self.plan, components={key:dict(value, protocol=protocol)}))
        for key, duration in [('other', None), ('sessions', None), ('jobs', False), ('jobs', 0)]:
            with self.assertRaises(r.Gap):
                r.validate(dict(self.plan, components={key:dict(value, max_runtime_seconds=duration)}))

    def assess(self, policy=None):
        return r.assess(self.plan, self.receipt, boot_id=self.boot, policy_digest=policy or self.after,
                        probes=self.probes, now=self.now)

    def test_stage_policy_and_probe_are_independent(self):
        self.assertEqual(self.assess()['status'], 'VERIFIED')
        self.assertEqual(set(self.assess(self.before)['pending'].values()), {'CONTROL_SWITCH_REQUIRED'})
        self.receipt['components']['first']['timer'] = False
        self.receipt['components']['second']['sha256'] = 'b'*64
        self.assertEqual(self.assess()['pending'], {'first': 'MAINTENANCE_REQUIRED',
                                                    'second': 'ARTIFACT_REQUIRED'})

    def test_missing_or_copied_evidence(self):
        self.probes['second'] = self.probes.pop('first')
        self.assertEqual(len(self.assess()['pending']), 2)
        self.probes['second']['component'] = 'second'
        self.probes['second']['at'] -= 200
        self.assertEqual(len(self.assess()['pending']), 2)

    def test_foreign_boot_account_uid_or_drift(self):
        for k, v in [('account_id', 1001), ('node_uid', 'other'), ('at', self.now+1),
                     ('boot_id', str(uuid.uuid4())), ('release', 'changed'), ('components', {})]:
            old = self.receipt[k]
            self.receipt[k] = v
            with self.assertRaises(r.Gap):
                self.assess()
            self.receipt[k] = old
        with self.assertRaises(r.Gap):
            self.assess('different')

    def test_reinstall_rejects_an_older_claim_even_if_boot_matches(self):
        stamp = dt.datetime.fromtimestamp(self.now, dt.timezone.utc).isoformat()
        claim = self.plan['rejoin_id']
        row = dict(node_uid=self.uid, revoked_at=None, presence='ONLINE', last_seen_at=stamp,
                   rejoin=dict(id=claim, state='CHECK_ORIGINAL_ACCESS'),
                   report=dict(protocol='ghostfleet-heartbeat/v1', boot_id=self.boot))
        data = dict(directory=dict(ok=True, received_at=stamp, nodes=[row]),
                    probes=self.probes, receipt=self.receipt, policy_digest=self.after)
        with TemporaryDirectory() as tmp:
            path = Path(tmp, 'approval.json')
            path.write_text(json.dumps(dict(plan=self.plan, boot_id=self.boot)))
            def invoke():
                return subprocess.run([sys.executable, str(SCRIPTS/'verify_rejoin.py'), '--runtime', str(path)],
                                      input=json.dumps(data), text=True, capture_output=True)
            self.assertEqual(invoke().returncode, 0)
            row['rejoin']['id'] = str(uuid.uuid4())
            self.assertIn('WRONG_REJOIN', invoke().stdout)
