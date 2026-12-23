"""Controller-side release accounting. No remote execution or grant creation."""
import argparse
import hashlib
import json
import re
import time
import uuid
from pathlib import Path


class Gap(ValueError):
    pass


def require(condition, code):
    if not condition:
        raise Gap(code)


def fingerprint(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return 'sha256:' + hashlib.sha256(data.encode()).hexdigest()


def valid_id(value):
    try:
        return str(uuid.UUID(value)) == value and uuid.UUID(value).int != 0
    except (ValueError, AttributeError, TypeError):
        return False


def validate(plan):
    require(set(plan) == {'schema', 'node_uid', 'account_id', 'components', 'before', 'after', 'rejoin_id'}
            and plan['schema'] == 'managed-release/v1', 'INVALID_PLAN')
    require(re.fullmatch(r'node-[a-f0-9-]{36}', plan['node_uid']) and
            valid_id(plan['node_uid'][5:]), 'INVALID_IDENTITY')
    require(type(plan['account_id']) is int and plan['account_id'] > 0, 'INVALID_ACCOUNT')
    require(plan['rejoin_id'] is None or valid_id(plan['rejoin_id']), 'INVALID_CLAIM')
    for k in ('before', 'after'):
        require(re.fullmatch(r'sha256:[0-9a-f]{64}', plan[k]), 'INVALID_PROJECTION')
    require(isinstance(plan['components'], dict) and plan['components'], 'EMPTY_SELECTION')
    for k, v in plan['components'].items():
        require(re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', k)
                and set(v) == {'sha256', 'protocol', 'max_runtime_seconds'}
                and re.fullmatch(r'[0-9a-f]{64}', v['sha256'])
                and re.fullmatch(r'[a-z][a-z0-9._/-]{1,63}', v['protocol'])
                and ((type(v['max_runtime_seconds']) is int and v['max_runtime_seconds'] > 0)
                     or (v['max_runtime_seconds'] is None and (k, v['protocol']) in
                         {('jobs', 'fleet-job/v1'), ('sessions', 'fleet-session/v2')})),
                'INVALID_COMPONENT')
    return fingerprint(plan)


def assess(plan, receipt, *, boot_id, policy_digest, probes, now=None):
    """Trusted controller supplies current boot, effective policy and typed probes.

    Never take a grant or machine identity from a host-provided receipt.
    Each probe is a normalized result from a separate authenticated adapter.
    """
    revision = validate(plan)
    now = time.time() if now is None else now
    def bound(item):
        return (item.get('node_uid') == plan['node_uid'] and item.get('boot_id') == boot_id
                and item.get('release') == revision and type(item.get('at')) is int
                and 0 <= now - item['at'] <= 180)

    require(valid_id(boot_id) and bound(receipt) and type(receipt.get('account_id')) is int
            and receipt['account_id'] == plan['account_id'], 'STALE_OR_FOREIGN_RECEIPT')
    require(policy_digest in (plan['before'], plan['after']), 'POLICY_DRIFT')
    expected = set(plan['components'])
    require(set(receipt['components']) == expected and set(probes) <= expected, 'SELECTION_DRIFT')
    pending = {}
    for name, desired in plan['components'].items():
        found = receipt['components'][name]
        probe = probes.get(name, {})
        if found.get('sha256') != desired['sha256']:
            pending[name] = 'ARTIFACT_REQUIRED'
        elif found.get('service') is not True or found.get('timer') is not True:
            pending[name] = 'MAINTENANCE_REQUIRED'
        elif policy_digest != plan['after']:
            pending[name] = 'CONTROL_SWITCH_REQUIRED'
        elif not (bound(probe) and probe['at'] >= receipt['at']
                  and probe.get('policy_digest') == policy_digest
                  and probe.get('component') == name and probe.get('outcome') == 'SUCCEEDED'
                  and probe.get('verified') is True):
            pending[name] = 'INDEPENDENT_PROBE_REQUIRED'
    return {'status': 'PARTIAL' if pending else 'VERIFIED', 'release': revision, 'pending': pending}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('plan', 'receipt', 'controller'):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    try:
        plan, receipt, controller = (json.loads(p.read_bytes()) for p in
                                     (args.plan, args.receipt, args.controller))
        result = assess(plan, receipt, boot_id=controller['boot_id'],
                        policy_digest=controller['policy_digest'], probes=controller['probes'])
    except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError) as error:
        print(json.dumps({'status': 'BLOCKED', 'reason': str(error) if isinstance(error, Gap)
                          else 'INVALID_EVIDENCE'}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 3 if result['pending'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
