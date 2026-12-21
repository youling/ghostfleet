"""Read-only Linux Fleet / Kubernetes rejoin check. No identities or tokens in output."""
import datetime as dt
import json
import re
import subprocess
import sys
import time
import uuid


class Gap(Exception):
    """Only constant status codes can reach the terminal."""


def require(condition, code):
    if not condition:
        raise Gap(code)


def identifier(value):
    return isinstance(value, str) and bool(re.fullmatch(
        r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', value)) and uuid.UUID(value).int != 0


def timestamp(value):
    when = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(when.tzinfo is not None, 'MISSING_TIMEZONE')
    return when.timestamp()


def get_resource(context, path):
    # Only the trusted operator's plan selects the existing local context.
    # Never accept kubeconfig, shell flags or a server URL from a heartbeat.
    response = subprocess.run(['kubectl', '--context=' + context, '--request-timeout=8s',
                               'get', '--raw=' + path], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=12)
    require(response.returncode == 0, 'API_READ_UNCONFIRMED')
    require(len(response.stdout) <= 2**20, 'RESOURCE_TOO_LARGE')
    return json.loads(response.stdout)


def metadata(obj, kind, name):
    meta = obj['metadata']
    require(obj['kind'] == kind and meta['name'] == name and identifier(meta['uid']),
            'RESOURCE_MISMATCH')
    require(not meta.get('deletionTimestamp'), 'RESOURCE_TERMINATING')
    return meta


def verify(plan, listing, read=get_resource, clock=time.time, wait=time.sleep):
    """Use a fresh publicNode listing and live GETs. Never authorizes a mutation."""
    uid, cluster, name = plan['node_uid'], plan['cluster_uid'], plan['node_name']
    boot, role, context = plan['boot_id'], plan['role'], plan['context']
    require(uid.startswith('node-') and identifier(uid[5:]) and identifier(cluster)
            and identifier(boot) and role in ('server', 'agent')
            and re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?', name)
            and isinstance(context, str) and context.strip(), 'BAD_PLAN')
    require(listing['ok'] is True, 'PRESENCE_READ_UNCONFIRMED')
    received = timestamp(listing['received_at'])
    require(0 <= clock()-received <= 180, 'STALE_DIRECTORY')
    rows = [n for n in listing['nodes'] if n['node_uid'] == uid]
    require(len(rows) == 1, 'FLEET_IDENTITY_MISSING_OR_DUPLICATE')
    row = rows[0]
    require(row['presence'] == 'ONLINE' and row['revoked_at'] is None, 'FLEET_NOT_ONLINE')
    seen = timestamp(row['last_seen_at'])
    require(seen <= received and 0 <= clock()-seen <= 180, 'STALE_HEARTBEAT')
    report = row['report']
    require(report['protocol'] == 'ghostfleet-heartbeat/v1' and report['boot_id'] == boot,
            'FLEET_BOOT_MISMATCH')

    def fetch(path, kind, obj_name):
        obj = read(context, path)
        return obj, metadata(obj, kind, obj_name)

    def check_cluster():
        _, meta = fetch('/api/v1/namespaces/kube-system', 'Namespace', 'kube-system')
        require(meta['uid'] == cluster, 'WRONG_CLUSTER')

    def check_node():
        node, meta = fetch('/api/v1/nodes/' + name, 'Node', name)
        status = node['status']
        require(status['nodeInfo'].get('bootID') == boot, 'KUBE_BOOT_MISMATCH')
        labels = meta.get('labels', {})
        server = any('node-role.kubernetes.io/' + k in labels for k in ('control-plane', 'master'))
        require(server == (role == 'server'), 'ROLE_MISMATCH')
        ready = [item.get('status') for item in status['conditions'] if item.get('type') == 'Ready']
        require(ready == ['True'], 'NODE_NOT_READY')
        return meta['uid']

    check_cluster()
    incarnation = check_node()
    def read_lease():
        lease, meta = fetch('/apis/coordination.k8s.io/v1/namespaces/kube-node-lease/leases/' + name,
                            'Lease', name)
        refs = [ref for ref in meta['ownerReferences'] if ref.get('kind') == 'Node']
        require(meta['namespace'] == 'kube-node-lease' and len(refs) == 1 and
                refs[0]['name'] == name and refs[0]['uid'] == incarnation and
                lease['spec']['holderIdentity'] == name, 'LEASE_OWNER_MISMATCH')
        renewed = timestamp(lease['spec']['renewTime'])
        duration = lease['spec']['leaseDurationSeconds']
        require(type(duration) is int and duration > 0, 'INVALID_LEASE_DURATION')
        require(0 <= clock()-renewed < min(duration, 180), 'STALE_OR_FUTURE_LEASE')
        return meta['uid'], renewed, duration

    # Node UID may survive a reboot. Require a new renewal observed after boot verification.
    lease_uid, first, _ = read_lease()
    for _ in range(3):
        wait(5)
        latest_uid, renewed, duration = read_lease()
        require(latest_uid == lease_uid and renewed >= first, 'LEASE_CHANGED_DURING_READ')
        if renewed > first:
            break
    else:
        raise Gap('LEASE_NOT_ADVANCING')
    require(check_node() == incarnation, 'NODE_CHANGED_DURING_READ')
    check_cluster()
    now = clock()
    require(0 <= now-seen <= 180, 'STALE_HEARTBEAT')
    require(0 <= now-renewed < min(duration, 180), 'STALE_OR_FUTURE_LEASE')
    return 'CURRENT_BOOT_READY'


def main():
    try:
        if len(sys.argv) != 2:
            raise Gap('EXPECTED_PRIVATE_PLAN_AND_LIST_ON_STDIN')
        with open(sys.argv[1], 'rb') as stream:
            raw = stream.read(16385)
        require(len(raw) <= 16384, 'BAD_PLAN')
        listing = sys.stdin.buffer.read(2**22 + 1)
        require(len(listing) <= 2**22, 'LIST_TOO_LARGE')
        state = verify(json.loads(raw), json.loads(listing))
    except Gap as error:
        print('GF_REJOIN_UNVERIFIED', str(error))
        return 3
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError, OSError,
            RecursionError, subprocess.SubprocessError):
        print('GF_REJOIN_UNKNOWN CHECK_INPUT_OR_API')
        return 2
    print('GF_REJOIN', state, 'VOTING_AND_WORKLOAD_ACCESS_UNVERIFIED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
