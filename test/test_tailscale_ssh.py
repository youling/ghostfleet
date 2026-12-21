import importlib.util
from pathlib import Path
import socket
import subprocess
import sys
from threading import Thread
import unittest
from unittest.mock import patch
from uuid import uuid4


SCRIPT = Path(__file__).parents[1] / 'scripts' / 'tailscale-ssh.py'
spec = importlib.util.spec_from_file_location('tailscale_ssh', SCRIPT)
proxy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proxy)


class TailscaleSSH(unittest.TestCase):
    def setUp(self):
        self.host = '.'.join(('target', 'fixture', 'ts', 'net'))
        self.binding = {'node_uid': f'node-{uuid4()}', 'node_id': 'fixture-device',
                        'host': self.host, 'port': 22, 'tag': 'tag:managed'}
        self.peer = {'ID': self.binding['node_id'], 'DNSName': self.host + '.', 'InNetworkMap': True,
                     'Tags': ['tag:managed'], 'TailscaleIPs': ['100.64.0.1']}
        self.status = {'BackendState': 'Running', 'Self': {'TailscaleIPs': ['100.64.0.3']},
                       'Peer': {'target-key': self.peer}}

    def resolver(self, *addresses):
        def resolve(name, family):
            self.assertEqual((name, family), (self.host + '.', 'A'))
            return addresses
        return resolve

    def select(self, *addresses):
        return proxy.select_address(self.binding, self.status, self.resolver(*addresses))

    def test_native_dns_independent_of_system_resolver(self):
        fqdn = self.host + '.'
        for family, address in [('A', '100.64.0.1'), ('AAAA', 'fd7a:115c:a1e0::2')]:
            self.peer['TailscaleIPs'] = [address]
            answer = dict(Name=fqdn, Class='ClassINET', Type='Type'+family, Body=address)
            reply = dict(Name=fqdn, QueryType=family, ResponseCode='RCodeSuccess', Answers=[answer])
            with patch.object(socket, 'getaddrinfo', side_effect=AssertionError), \
                 patch.object(proxy, 'tailscale_query', return_value=reply) as cli:
                self.assertEqual(proxy.select_address(self.binding, self.status), address)
                cli.assert_called_once_with('dns', 'query', '--json', fqdn, family)
                for bad in ([answer, answer], [dict(answer, Name='other.')], [], [dict(answer, Body='100.64.0.3')]):
                    reply['Answers'] = bad
                    with self.assertRaises(proxy.BindingError):
                        proxy.select_address(self.binding, self.status)

    def test_no_dhcp_fallback_on_query_failure(self):
        with patch.object(proxy, 'tailscale_query', side_effect=subprocess.TimeoutExpired('tailscale', 5)), \
             patch.object(socket, 'getaddrinfo') as system, self.assertRaises(subprocess.TimeoutExpired):
            proxy.select_address(self.binding, self.status)
        system.assert_not_called()

    def test_address_rotation_preserves_identity(self):
        self.assertEqual(self.select('100.64.0.1'), '100.64.0.1')
        self.peer['TailscaleIPs'] = ['100.64.0.2']
        self.assertEqual(self.select('100.64.0.2'), '100.64.0.2')
        self.status['Peer']['replacement-key'] = {'ID': 'another-device', 'TailscaleIPs': ['100.64.0.1']}
        with self.assertRaisesRegex(proxy.BindingError, 'TAILSCALE_DNS_IDENTITY_MISMATCH'):
            self.select('100.64.0.1', '100.64.0.2')
        self.status['Peer']['replacement-key']['TailscaleIPs'] = ['100.64.0.2']
        with self.assertRaisesRegex(proxy.BindingError, 'TAILSCALE_DNS_IDENTITY_MISMATCH'):
            self.select('100.64.0.2')

    def test_replacement_device_duplicate_name_and_inactive_peer_are_denied(self):
        for change in ({'ID': 'another-device'}, {'InNetworkMap': False}):
            with self.subTest(change=change):
                self.status['Peer']['target-key'] = {**self.peer, **change}
                with self.assertRaisesRegex(proxy.BindingError, 'TAILSCALE_IDENTITY_MISMATCH'):
                    self.select('100.64.0.1')
        self.status['Peer'] = {'target-key': self.peer, 'duplicate': {**self.peer, 'ID': 'another-device'}}
        with self.assertRaisesRegex(proxy.BindingError, 'TAILSCALE_NAME_UNVERIFIED'):
            self.select('100.64.0.1')

    def test_approved_role_and_untagged_user_remain_distinct(self):
        self.peer['Tags'] = ['tag:other']
        with self.assertRaisesRegex(proxy.BindingError, 'TAILSCALE_ROLE_MISMATCH'):
            self.select('100.64.0.1')
        self.binding.pop('tag')
        self.binding['user_id'] = '42'
        self.peer['UserID'] = 42
        with self.assertRaisesRegex(proxy.BindingError, 'TAILSCALE_ROLE_MISMATCH'):
            self.select('100.64.0.1')
        self.peer['Tags'] = []
        self.assertEqual(self.select('100.64.0.1'), '100.64.0.1')
        self.peer['UserID'] = 43
        with self.assertRaisesRegex(proxy.BindingError, 'TAILSCALE_ROLE_MISMATCH'):
            self.select('100.64.0.1')

    def test_short_name_and_ip_are_invalid_profiles(self):
        for name in ('target', '100.64.0.1'):
            with self.subTest(name=name), self.assertRaisesRegex(proxy.BindingError, 'INVALID_PROFILE'):
                proxy.validate({**self.binding, 'host': name})

    def test_byte_forwarding_over_local_socket(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            listener.settimeout(5)

            def echo():
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(5)
                    while data := conn.recv(4096):
                        conn.sendall(data)

            server = Thread(target=echo, daemon=True)
            server.start()
            child = ('import runpy, socket, sys; '
                     'runpy.run_path(sys.argv[1])["copy_ssh"](socket.create_connection(("127.0.0.1", int(sys.argv[2]))))')
            payload = bytes(range(256)) * 512
            result = subprocess.run([sys.executable, '-c', child, str(SCRIPT), str(listener.getsockname()[1])],
                                    input=payload, capture_output=True, timeout=10, check=True)
            server.join(timeout=5)
        self.assertFalse(server.is_alive())
        self.assertEqual(result.stdout, payload)
        self.assertEqual(result.stderr, b'')
