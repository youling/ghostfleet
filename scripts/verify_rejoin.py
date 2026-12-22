"""Fleet access and Kubernetes rejoin checks. The CLI is read-only."""
import base64
import copy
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


def current_boot(plan, listing, clock):
    uid, boot = plan['node_uid'], plan['boot_id']
    require(uid.startswith('node-') and identifier(uid[5:]) and identifier(boot), 'BAD_PLAN')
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
    return row, seen


def check_rejoin(plan, listing, clock):
    row, _ = current_boot(plan, listing, clock)
    require(identifier(plan['rejoin_id']) and row.get('rejoin') == {
        'id': plan['rejoin_id'], 'state': 'CHECK_ORIGINAL_ACCESS'}, 'WRONG_REJOIN')
    require(timestamp(row['registered_at']) <= timestamp(plan['approved_at']) <= clock()
            < timestamp(plan['expires_at']), 'APPROVAL_NOT_CURRENT')


def desired_bindings(plan, actual):
    """Inputs are private controller records, never facts supplied by a reporter."""
    original = plan['original']
    require(isinstance(original, dict) and 'ordinary' in original and
            original.keys() == actual.keys() == plan['approved_pins'].keys()
            == plan['actors'].keys() and all(isinstance(a, str) and a.strip() for a in plan['actors'].values())
            and original.keys() <= {'ordinary', 'privileged', 'owner_ssh', 'job', 'session'},
            'ACCESS_SET_CHANGED')
    desired, endpoints = {}, {}
    for lane, before in original.items():
        require(set(before) == {'username', 'transport_mode', 'ssh_host_key_algorithm',
                                'ssh_host_key_sha256'} and
                all(isinstance(v, str) and v.strip() for v in before.values()), 'BAD_BINDING')
        pin = plan['approved_pins'][lane]
        require(isinstance(pin, str) and re.fullmatch(r'SHA256:[A-Za-z0-9+/]{43}', pin)
                and base64.b64encode(base64.b64decode(pin[7:] + '=')).decode() == pin[7:] + '=',
                'INVALID_APPROVED_PIN')
        algorithm = before['ssh_host_key_algorithm']
        require(endpoints.setdefault(algorithm, pin) == pin, 'HOST_IDENTITY_CONFLICT')
        desired[lane] = dict(before, ssh_host_key_sha256=pin)
    require(actual == original or actual == desired, 'BINDINGS_CHANGED_OR_PARTIAL')
    return desired


def check_providers(plan, actual):
    expected = plan['providers']
    require(isinstance(expected, dict) and 'tailscale' in expected and
            expected.keys() <= {'tailscale', 'cloudflare'} and
            all(isinstance(v, str) and v.strip() for v in expected.values())
            and actual == expected, 'PROVIDER_IDENTITY_UNCONFIRMED')
    if any(b['transport_mode'] == 'direct_tunnel' for b in plan['original'].values()):
        require('cloudflare' in expected, 'TUNNEL_IDENTITY_REQUIRED')


def reconcile_access(plan, directory, providers, bindings, probe, *, compare_and_set=None, clock=time.time):
    """Only a trusted controller can supply an atomic writer and independent probes.

    The writer must check the live authorization, epoch, boot and entire old map
    together. No second write on a lost reply. The CLI never supplies a writer.
    """
    plan = copy.deepcopy(plan)
    uid = plan['node_uid']
    def guard():
        check_rejoin(plan, directory(), clock)
        check_providers(plan, providers(uid))

    guard()
    actual = bindings(uid)
    expected = desired_bindings(plan, actual)
    if expected != actual:
        require(compare_and_set is not None, 'APPROVED_PIN_UPDATE_REQUIRED')
        guard()
        try:
            compare_and_set(copy.deepcopy(plan), copy.deepcopy(actual), copy.deepcopy(expected))
        except OSError:
            pass  # A timeout may follow a commit. Only independent readback can tell.
    guard()
    require(bindings(uid) == expected, 'BINDING_READBACK_UNCONFIRMED')
    for lane, target in expected.items():
        guard()
        started = clock()
        proof = probe(uid, lane)
        require(proof.get('ok') is True and proof.get('node_uid') == uid
                and proof.get('actor_ref') == plan['actors'][lane]
                and proof.get('lane') == lane and proof.get('boot_id') == plan['boot_id']
                and proof.get('rejoin_id') == plan['rejoin_id']
                and proof.get('binding') == target
                and started <= timestamp(proof['observed_at']) <= clock(), 'ACCESS_UNVERIFIED')
        if lane in ('owner_ssh', 'privileged'):
            require(proof.get('effective_uid') == '0', 'ADMIN_UNVERIFIED')
    guard()
    require(bindings(uid) == expected, 'BINDINGS_CHANGED_DURING_PROBE')
    return 'REGISTERED_ACCESS_VERIFIED'


def access_preflight(plan, snapshot, clock=time.time):
    """Read-only CLI mode. No offline file can establish live execution."""
    check_rejoin(plan, snapshot['directory'], clock)
    require(snapshot['node_uid'] == plan['node_uid'], 'WRONG_BINDING_NODE')
    check_providers(plan, snapshot['providers'])
    actual = snapshot['bindings']
    expected = desired_bindings(plan, actual)
    if expected != actual:
        return 'APPROVED_PIN_UPDATE_REQUIRED ' + ','.join(
            sorted(k for k in expected if expected[k] != actual[k]))
    return 'LIVE_PROBES_REQUIRED'


def verify(plan, listing, read=get_resource, clock=time.time, wait=time.sleep):
    """Use a fresh publicNode listing and live GETs. Never authorizes a mutation."""
    cluster, name = plan['cluster_uid'], plan['node_name']
    boot, role, context = plan['boot_id'], plan['role'], plan['context']
    require(identifier(cluster) and role in ('server', 'agent')
            and re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?', name)
            and isinstance(context, str) and context.strip(), 'BAD_PLAN')
    _, seen = current_boot(plan, listing, clock)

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
        runtime = len(sys.argv) == 3 and sys.argv[1] == '--runtime'
        access = len(sys.argv) == 3 and sys.argv[1] == '--access'
        if not (access or runtime) and len(sys.argv) != 2:
            raise Gap('EXPECTED_PRIVATE_PLAN_AND_LIST_ON_STDIN')
        with open(sys.argv[-1], 'rb') as stream:
            raw = stream.read(16385)
        require(len(raw) <= 16384, 'BAD_PLAN')
        listing = sys.stdin.buffer.read(2**22 + 1)
        require(len(listing) <= 2**22, 'LIST_TOO_LARGE')
        if runtime:
            import managed_release
            controller, evidence = json.loads(raw), json.loads(listing)
            plan, boot = controller['plan'], controller['boot_id']
            identity = {'node_uid': plan['node_uid'], 'boot_id': boot}
            row, _ = current_boot(identity, evidence['directory'], time.time)
            require(plan['rejoin_id'] == (row.get('rejoin') or {}).get('id'),
                    'WRONG_REJOIN')
            if row.get('rejoin'):
                require(row['rejoin']['state'] == 'CHECK_ORIGINAL_ACCESS'
                        and identifier(plan['rejoin_id']), 'WRONG_REJOIN')
            result = managed_release.assess(plan, evidence['receipt'], boot_id=boot,
                policy_digest=evidence['policy_digest'], probes=evidence['probes'])
            print('GF_RUNTIME', json.dumps(result, sort_keys=True))
            return 3 if result['pending'] else 0
        if access:
            print('GF_REJOIN_PENDING', access_preflight(json.loads(raw), json.loads(listing)))
            return 3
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
