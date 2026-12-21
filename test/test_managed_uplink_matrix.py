"""Synthetic controller evidence. No endpoint or credential is used."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from verify_uplinks import verify


def fixture():
    plan = dict(ports=['a', 'b'], providers=dict(tailscale='device', cloudflare='tunnel'),
                node_uid='node', host_key='pin', run='trial')
    samples = []
    for index, (phase, port, boot) in enumerate([
        ('cold', 'a', 'first'), ('cold', 'b', 'second'),
        ('switch', 'a', 'second'), ('switch', 'b', 'second')
    ]):
        probes = {name: dict(provider_id=value, ok=True, node_uid='node', host_key='pin',
                             receipt=f'{name}-{index}', transport=name, egress=port,
                             run='trial', boot=boot)
                  for name, value in plan['providers'].items()}
        ports = dict(a='NO_CARRIER', b='NO_CARRIER')
        ports[port] = 'ROUTE_CANDIDATE'
        samples.append(dict(port=port, phase=phase, boot=boot, ports=ports, probes=probes))
    return plan, samples


class Matrix(unittest.TestCase):
    def test_switch_out_and_back_require_one_boot_after_all_cold_starts(self):
        plan, samples = fixture()
        a, b, switch_a, switch_b = samples
        switch_b['boot'] = 'first'
        for result in switch_b['probes'].values():
            result['boot'] = 'first'
        with self.assertRaises(ValueError):
            verify(plan, [a, switch_b, b, switch_a])

    def test_dual_and_missing_rows(self):
        plan, samples = fixture()
        self.assertEqual(verify(plan, samples), 8)
        for i in range(4):
            with self.assertRaises(ValueError):
                verify(plan, samples[:i] + samples[i+1:])
        samples[2]['ports']['b'] = 'ROUTE_CANDIDATE'
        with self.assertRaises(ValueError):
            verify(plan, samples)

    def test_pin_egress_identity_and_replay(self):
        for field, value in dict(provider_id='changed', ok=False, transport='tailscale',
                                 node_uid='other', host_key='new', receipt='cloudflare-0',
                                 egress='b', boot='first', run='old').items():
            with self.subTest(field=field), self.assertRaises(ValueError):
                plan, samples = fixture()
                samples[2]['probes']['cloudflare'][field] = value
                verify(plan, samples)

    def test_exception_only_for_cloudflare(self):
        plan, samples = fixture()
        del plan['providers']['cloudflare']
        for row in samples:
            del row['probes']['cloudflare']
        with self.assertRaises(ValueError):
            verify(plan, samples)
        plan['cf_exception'] = 'approved constrained profile'
        self.assertEqual(verify(plan, samples), 4)
        del plan['providers']['tailscale']
        with self.assertRaises(ValueError):
            verify(plan, samples)
