import base64
import copy
import datetime as dt
from pathlib import Path
import sys
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import verify_rejoin as r
sys.path.pop(0)

NOW = 1800000000


def at(seconds):
    return dt.datetime.fromtimestamp(NOW + seconds, dt.timezone.utc).isoformat()


def pin(byte):
    return 'SHA256:' + base64.b64encode(byte * 32).decode().rstrip('=')


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.uid = 'node-' + str(uuid.uuid4())
        self.boot, self.epoch = str(uuid.uuid4()), str(uuid.uuid4())
        self.row = dict(node_uid=self.uid, presence='ONLINE', revoked_at=None,
                        rejoin=dict(id=self.epoch, state='CHECK_ORIGINAL_ACCESS'),
                        registered_at=at(-90), last_seen_at=at(-5),
                        report=dict(protocol='ghostfleet-heartbeat/v1', boot_id=self.boot))
        self.listing = dict(ok=True, received_at=at(-1), nodes=[self.row])
        self.active = {lane: dict(username=lane, transport_mode='direct_tunnel',
                                  ssh_host_key_algorithm='ecdsa-sha2-nistp256',
                                  ssh_host_key_sha256=pin(b'a' if lane == 'privileged' else b'b'))
                       for lane in ('ordinary', 'privileged', 'owner_ssh', 'job', 'session')}
        self.plan = dict(node_uid=self.uid, boot_id=self.boot, rejoin_id=self.epoch,
                         providers=dict(tailscale='device-a', cloudflare='tunnel-a'),
                         original=copy.deepcopy(self.active), approved_at=at(-30), expires_at=at(30),
                         actors={k: 'reader-' + k for k in self.active},
                         approved_pins={k: pin(b'b') for k in self.active})
        self.writes = self.reads = 0
        self.providers = dict(self.plan['providers'])
        self.probes = []

    def write(self, plan, old, desired):
        self.writes += 1
        self.assertEqual(plan, self.plan)
        self.assertEqual(old, self.active)
        self.active = copy.deepcopy(desired)

    def receive(self, uid, lane):
        self.probes.append(lane)
        return dict(ok=True, node_uid=uid, lane=lane, actor_ref='reader-' + lane,
                    rejoin_id=self.epoch, boot_id=self.boot, binding=self.active[lane],
                    observed_at=at(0), effective_uid='0' if lane in ('owner_ssh', 'privileged') else '1000')

    def run_check(self, writer=True, probe=None):
        def read(uid):
            self.assertEqual(uid, self.uid)
            self.reads += 1
            return copy.deepcopy(self.active)
        return r.reconcile_access(self.plan, lambda: self.listing, lambda uid: self.providers,
                                  read, probe or self.receive,
                                  compare_and_set=self.write if writer is True else writer, clock=lambda: NOW)

    def test_repair_and_repeat_across_nodes(self):
        for _ in range(2):
            self.setUp()
            before = copy.deepcopy(self.active)
            self.assertEqual(self.run_check(), 'REGISTERED_ACCESS_VERIFIED')
            before['privileged']['ssh_host_key_sha256'] = pin(b'b')
            self.assertEqual(self.active, before)
            self.assertEqual(self.run_check(None), 'REGISTERED_ACCESS_VERIFIED')
            self.assertEqual(self.writes, 1)
            self.assertEqual(self.probes, list(self.active) * 2)

    def test_no_implicit_grants_or_cross_node_updates(self):
        for change in (lambda: self.row.update(revoked_at=at(-1)),
                       lambda: self.row.update(presence='OFFLINE'),
                       lambda: self.row.update(node_uid='node-' + str(uuid.uuid4())),
                       lambda: self.row['rejoin'].update(id=str(uuid.uuid4())),
                       lambda: self.row['report'].update(boot_id=str(uuid.uuid4())),
                       lambda: self.listing.update(received_at=at(-181)),
                       lambda: self.listing['nodes'].append(self.row),
                       lambda: self.plan.update(expires_at=at(0)),
                       lambda: self.plan.update(approved_at=at(-91)),
                       lambda: self.providers.update(tailscale='different-device'),
                       lambda: self.providers.update(cloudflare='different-tunnel'),
                       lambda: self.active.pop('owner_ssh'),
                       lambda: self.active['privileged'].update(username='changed'),
                       lambda: self.active['ordinary'].update(ssh_host_key_sha256=pin(b'c')),
                       lambda: self.plan['approved_pins'].update(privileged=pin(b'd')),
                       lambda: self.plan['approved_pins'].update(privileged='bad')):
            self.setUp()
            change()
            with self.assertRaises(r.Gap):
                self.run_check()
            self.assertEqual((self.writes, self.probes), (0, []))

    def test_unconfirmed_writer_and_lost_reply(self):
        def lost(*args):
            self.write(*args)
            raise TimeoutError()
        with self.assertRaisesRegex(r.Gap, 'UPDATE_REQUIRED'):
            self.run_check(None)
        with self.assertRaisesRegex(r.Gap, 'READBACK'):
            self.run_check(lambda *_: None)
        self.assertFalse(self.probes)
        self.assertEqual(self.run_check(lost), 'REGISTERED_ACCESS_VERIFIED')
        self.assertEqual(self.writes, 1)

    def test_failed_or_borrowed_evidence_cannot_pass(self):
        for bad in (dict(ok=False), dict(effective_uid='1000'), dict(actor_ref='other'),
                    dict(observed_at=at(-1)), dict(lane='privileged'), dict(node_uid='other'),
                    dict(rejoin_id='other'), dict(boot_id='other'), dict(binding={})):
            def probe(uid, lane):
                proof = self.receive(uid, lane)
                if lane == 'owner_ssh':
                    proof.update(bad)
                return proof
            with self.assertRaisesRegex(r.Gap, 'UNVERIFIED'):
                self.run_check(probe=probe)
        self.assertEqual(self.writes, 1)

    def test_revoked_mid_probe_stops_without_redispatch(self):
        def revoke(uid, lane):
            self.row['revoked_at'] = at(0)
            return self.receive(uid, lane)
        with self.assertRaisesRegex(r.Gap, 'FLEET_NOT_ONLINE'):
            self.run_check(probe=revoke)
        self.assertEqual(self.probes, ['ordinary'])

    def test_preflight_reports_only_lane_names_never_success(self):
        def check():
            return r.access_preflight(self.plan, dict(directory=self.listing, node_uid=self.uid,
                                                      providers=self.providers, bindings=self.active), lambda: NOW)
        self.assertEqual(check(), 'APPROVED_PIN_UPDATE_REQUIRED privileged')
        self.run_check()
        self.assertEqual(check(), 'LIVE_PROBES_REQUIRED')
