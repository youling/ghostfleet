import datetime as dt
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import verify_rejoin as r
sys.path.pop(0)


def fresh_id():
    return str(uuid.uuid4())


NOW = 1800000000


def at(seconds):
    return dt.datetime.fromtimestamp(NOW + seconds, dt.timezone.utc).isoformat()


class RejoinTests(unittest.TestCase):
    def setUp(self):
        self.plan = dict(node_uid='node-' + fresh_id(), node_name='host-a', context='fixture',
                         cluster_uid=fresh_id(), boot_id=fresh_id(), role='server')
        self.row = dict(node_uid=self.plan['node_uid'], presence='ONLINE', revoked_at=None,
                        last_seen_at=at(-25), report=dict(protocol='ghostfleet-heartbeat/v1',
                                                        boot_id=self.plan['boot_id']))
        self.listing = dict(ok=True,received_at=at(-1),nodes=[self.row])
        self.ns = dict(kind='Namespace', metadata=dict(name='kube-system', uid=self.plan['cluster_uid']))
        self.node = dict(kind='Node', metadata=dict(name='host-a', uid=fresh_id(),
                         labels={'node-role.kubernetes.io/control-plane':'true'}),
                         status=dict(conditions=[dict(type='Ready', status='True')],
                                     nodeInfo=dict(bootID=self.plan['boot_id'])))
        self.lease = dict(kind='Lease', metadata=dict(name='host-a', uid=fresh_id(),
                          namespace='kube-node-lease', ownerReferences=[dict(kind='Node',
                          uid=self.node['metadata']['uid'],name='host-a')]),
                          spec=dict(renewTime=at(-5), leaseDurationSeconds=40, holderIdentity='host-a'))
        self.paths=[]

    def read(self, context, path):
        self.assertEqual(context,'fixture')
        self.paths.append(path)
        return {'/api/v1/namespaces/kube-system':self.ns,
                '/api/v1/nodes/host-a':self.node,
                '/apis/coordination.k8s.io/v1/namespaces/kube-node-lease/leases/host-a':self.lease}[path]

    def verify(self, read=None, wait=None):
        def advance(seconds):
            self.assertEqual(seconds, 5)
            self.lease['spec']['renewTime'] = at(-1)
        return r.verify(self.plan, self.listing, read or self.read, lambda: NOW, wait or advance)

    def test_fresh_preboot_lease_cannot_prove_renewal(self):
        with self.assertRaisesRegex(r.Gap, 'LEASE_NOT_ADVANCING'):
            self.verify(wait=lambda _: None)
        def replace(_):
            self.lease['metadata']['uid'] = fresh_id()
            self.lease['spec']['renewTime'] = at(-1)
        with self.assertRaisesRegex(r.Gap, 'LEASE_CHANGED_DURING_READ'):
            self.verify(wait=replace)

    def test_ready_requires_both_current_observations(self):
        self.assertEqual(self.verify(), 'CURRENT_BOOT_READY')
        self.assertEqual(len(self.paths), 6)
        self.plan['role']='agent'
        with self.assertRaisesRegex(r.Gap, 'ROLE_MISMATCH'):
            self.verify()
        self.node['metadata']['labels']={}
        self.lease['spec']['renewTime'] = at(-5)
        self.assertEqual(self.verify(), 'CURRENT_BOOT_READY')

    def test_old_node_after_reinstall_and_other_cluster(self):
        self.ns['metadata']['uid']=fresh_id()
        with self.assertRaisesRegex(r.Gap,'WRONG_CLUSTER'):
            self.verify()
        self.assertEqual(len(self.paths),1)
        self.ns['metadata']['uid']=self.plan['cluster_uid']
        self.node['status']['nodeInfo']['bootID']=fresh_id()
        with self.assertRaisesRegex(r.Gap,'KUBE_BOOT_MISMATCH'):
            self.verify()

    def test_heartbeat_is_not_a_lease(self):
        for offset in (-40, -3600, 1):
            with self.subTest(offset=offset), self.assertRaisesRegex(r.Gap,'STALE_OR_FUTURE_LEASE'):
                self.lease['spec']['renewTime']=at(offset)
                self.verify()
        self.lease['spec']['renewTime']=at(-3)
        self.lease['metadata']['ownerReferences'][0]['uid']=fresh_id()
        with self.assertRaisesRegex(r.Gap,'LEASE_OWNER_MISMATCH'):
            self.verify()

    def test_stale_or_unrelated_heartbeat_does_not_contact_cluster(self):
        with patch.dict(self.listing,received_at=at(-190)), self.assertRaisesRegex(r.Gap,'STALE_DIRECTORY'):
            self.verify()
        for change in [dict(last_seen_at=at(-181)), dict(last_seen_at=at(1)), dict(revoked_at=at(-1)),
                       dict(node_uid='node-'+fresh_id()),dict(report=dict(self.row['report'],boot_id=fresh_id()))]:
            with self.subTest(field=next(iter(change))), self.assertRaises(r.Gap):
                self.listing['nodes']=[dict(self.row,**change)]
                self.verify()
        self.assertEqual(self.paths,[])

    def test_disappearing_readiness_or_replacement(self):
        def replace(ctx,path):
            if len(self.paths)==3:
                self.node['metadata']['uid']=fresh_id()
            return self.read(ctx,path)
        with self.assertRaisesRegex(r.Gap,'NODE_CHANGED_DURING_READ'):
            self.verify(replace)
        self.node['status']['conditions'][0]['status']='Unknown'
        with self.assertRaisesRegex(r.Gap,'NODE_NOT_READY'):
            self.verify()

    def test_read_failure_is_bounded_and_never_uses_default_context(self):
        with patch.object(subprocess,'run',return_value=SimpleNamespace(returncode=1,stderr=b'private')) as run:
            with self.assertRaisesRegex(r.Gap,'^API_READ_UNCONFIRMED$'):
                self.verify(r.get_resource)
            self.assertEqual(run.call_args.args[0],['kubectl','--context=fixture','--request-timeout=8s',
                                                    'get','--raw=/api/v1/namespaces/kube-system'])
        self.plan['node_name']='../different'
        with self.assertRaisesRegex(r.Gap,'BAD_PLAN'):
            self.verify()
