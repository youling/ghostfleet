"""Read-only uplink inventory, without requiring network privileges."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import heartbeat as hb


class Uplinks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.net = Path(tmp.name)
        for name in ['p0', 'p1']:
            (self.net / name / 'device').mkdir(parents=True)
        (self.net / 'overlay0').mkdir()
        self.links = [dict(ifname=n, ifindex=i, flags=['UP', 'LOWER_UP'])
                      for i, n in enumerate(['p0', 'p1', 'overlay0'], 1)]
        self.addr = [dict(**row, addr_info=[dict(family='inet', scope='global', local='example')])
                     for row in self.links]
        self.routes = [dict(dst='default', dev='p0')]

    def sample(self, expected=(), after_links=None, between_addresses=None):
        first = True
        def run(cmd, **options):
            self.assertEqual(cmd[:2], ['/usr/sbin/ip', '-j'])
            self.assertEqual(cmd[3:], {'-4': ['route', 'show', 'default'],
                                       '-6': ['route', 'show', 'default'],
                                       '-d': ['link', 'show'], 'address': ['show']}[cmd[2]])
            nonlocal first
            if cmd[2] == 'address':
                callback = after_links if first else between_addresses
                first = False
                if callback:
                    callback()
            return subprocess.CompletedProcess(cmd, 0, json.dumps({
                '-4': self.routes, '-6': [], '-d': self.links, 'address': self.addr
            }[cmd[2]]))
        with patch.object(subprocess, 'run', run):
            return hb.uplink_snapshot(expected, self.net)

    def test_disabled_second_port_and_virtual_exclusion(self):
        self.links[1]['flags'] = []
        self.assertEqual(self.sample(), {'p0': 'ROUTE_CANDIDATE', 'p1': 'ADMIN_DOWN'})
        self.links[1]['flags'] = ['UP']
        self.assertEqual(self.sample()['p1'], 'NO_CARRIER')

    def test_route_must_have_local_address_in_same_family(self):
        self.assertEqual(self.sample()['p1'], 'NO_DEFAULT')
        a = self.addr[0]['addr_info'][0]
        a['family'] = 'inet6'
        self.assertEqual(self.sample()['p0'], 'NO_DEFAULT')
        a['tentative'] = True
        self.assertEqual(self.sample()['p0'], 'NO_ADDRESS')
        a.update(family='inet', tentative=False)
        self.routes[0]['flags'] = ['linkdown']
        self.assertEqual(self.sample()['p0'], 'NO_DEFAULT')

    def test_bond_switch_never_certifies_standby(self):
        bond = dict(ifname='bond0', ifindex=4, flags=['UP', 'LOWER_UP'])
        self.addr.append(dict(**bond, addr_info=self.addr[0]['addr_info']))
        data = dict(mode='active-backup', active_slave='p0')
        self.links.append(dict(**bond, linkinfo=dict(info_kind='bond', info_data=data)))
        for port in self.links[:2]:
            port['master'] = 'bond0'
        self.routes[0]['dev'] = 'bond0'
        self.assertEqual(self.sample(), {'p0': 'ROUTE_CANDIDATE', 'p1': 'STANDBY'})
        data['active_slave'] = 'p1'
        self.assertEqual(self.sample(), {'p1': 'ROUTE_CANDIDATE', 'p0': 'STANDBY'})
        data['mode'] = 'other'
        self.assertEqual(set(self.sample().values()), {'UNKNOWN'})

    def test_unrelated_bridge_timer_does_not_invalidate_physical_ports(self):
        data = {'hello_timer': 20}
        self.links[2]['linkinfo'] = dict(info_kind='bridge', info_data=data)
        ports = self.sample(after_links=lambda: data.update(hello_timer=19))
        self.assertEqual(ports, {'p0': 'ROUTE_CANDIDATE', 'p1': 'NO_DEFAULT'})

    def test_racing_address_or_eligibility_change_invalidates_sample(self):
        entry = self.addr[0]['addr_info'][0]
        original = entry.copy()
        for field, value in [('local', 'changed'), ('prefixlen', 24), ('tentative', True),
                             ('deprecated', True), ('dadfailed', True), ('scope', 'link')]:
            with self.subTest(field=field):
                entry.clear()
                entry.update(original)
                self.assertEqual(self.sample(between_addresses=lambda: entry.update({field: value})), {})

    def test_countdowns_reordering_and_overlay_churn_are_ignored(self):
        items = self.addr[0]['addr_info']
        items.append(dict(family='inet6', scope='global', local='other', valid_life_time=100))
        def refresh():
            items[1].update(valid_life_time=99, preferred_life_time=50)
            items.reverse()
            self.addr[2]['addr_info'].clear()
        self.assertEqual(self.sample(between_addresses=refresh)['p0'], 'ROUTE_CANDIDATE')

    def test_racing_carrier_and_bond_changes_still_invalidate_sample(self):
        self.assertEqual(self.sample(after_links=lambda: self.links[0].update(flags=['UP'])), {})
        self.links[0]['flags'] = ['UP', 'LOWER_UP']
        data = dict(mode='active-backup', active_slave='p0')
        bond = dict(ifname='bond0', ifindex=4, flags=['UP', 'LOWER_UP'])
        self.addr.append(dict(**bond, addr_info=self.addr[0]['addr_info']))
        self.links.append(dict(**bond, linkinfo=dict(info_kind='bond', info_data=data)))
        for port in self.links[:2]:
            port['master'] = 'bond0'
        self.routes[0]['dev'] = 'bond0'
        self.assertEqual(self.sample(after_links=lambda: data.update(active_slave='p1')), {})
        self.assertEqual(self.sample(after_links=lambda: data.update(mode='other')), {})

    def test_missing_hardware_and_race(self):
        self.assertEqual(self.sample(['p2'])['p2'], 'MISSING')
        self.addr[0]['ifindex'] = 8
        self.assertEqual(self.sample()['p0'], 'UNKNOWN')
        with patch.object(subprocess, 'run', side_effect=FileNotFoundError()):
            self.assertEqual(hb.uplink_snapshot(sys_net=self.net), {})

    def test_exit_status_never_implies_provider_success(self):
        for ports, code in [({}, 2), ({'port': 'UNKNOWN'}, 2), ({'port': 'ADMIN_DOWN'}, 3),
                            ({'port': 'ROUTE_CANDIDATE'}, 0)]:
            out = io.StringIO()
            with patch.object(hb, 'uplink_snapshot', return_value=ports):
                self.assertEqual(hb.uplink_notice(stream=out), code)
            receipt = json.loads(out.getvalue().split(' ', 1)[1])
            for key in ('tailscale', 'cloudflare'):
                self.assertEqual(receipt[key], 'UNVERIFIED')
