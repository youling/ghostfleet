"""Offline completeness check on trusted controller observations, not an attestation."""
import json
import sys


def require(value):
    if not value:
        raise ValueError('unverified')


def verify(plan, samples):
    """Plan and independent probe receipts must come from the operator, never a node."""
    ports = plan['ports']
    require(isinstance(ports, list) and ports and all(isinstance(p, str) and p.strip() for p in ports))
    require(len(set(ports)) == len(ports))
    required = {'tailscale', 'cloudflare'}
    if 'cf_exception' in plan:
        require(isinstance(plan['cf_exception'], str) and plan['cf_exception'].strip())
        required.remove('cloudflare')
    providers = plan['providers']
    require(isinstance(providers, dict) and set(providers) == required)
    for value in [plan['node_uid'], plan['run'], plan['host_key'], *providers.values()]:
        require(isinstance(value, str) and value.strip())
    phases = ['cold'] if len(ports) == 1 else ['cold', 'switch']
    pending = {(port, phase) for port in ports for phase in phases}
    seen, boots = set(), set()
    previous = None
    for sample in samples:
        port, phase = sample['port'], sample['phase']
        require((port, phase) in pending)
        pending.remove((port, phase))
        require(sample['ports'].get(port) == 'ROUTE_CANDIDATE')
        require(all(sample['ports'].get(p) in ('NO_CARRIER', 'ADMIN_DOWN', 'STANDBY')
                    for p in ports if p != port))
        require(set(sample['ports']) == set(ports))
        boot = sample['boot']
        require(isinstance(boot, str) and boot.strip())
        if phase == 'cold':
            require(boot not in boots)
            boots.add(boot)
        else:
            require(len(boots) == len(ports) and previous and previous[0] == boot
                    and previous[1] != port)
        previous = (boot, port)
        require(set(sample['probes']) == required)
        for channel, result in sample['probes'].items():
            require(result['provider_id'] == providers[channel] and result['ok'] is True)
            require(result['host_key'] == plan['host_key'] and result['node_uid'] == plan['node_uid'])
            require(result['run'] == plan['run'] and result['boot'] == boot)
            require(result['egress'] == port and result['transport'] == channel)
            receipt = result['receipt']
            require(isinstance(receipt, str) and receipt.strip() and receipt not in seen)
            seen.add(receipt)
    require(not pending)
    return len(seen)


if __name__ == '__main__':
    try:
        with open(sys.argv[1], encoding='utf8') as f:
            plan = json.load(f)
        count = verify(plan, json.load(sys.stdin))
    except (OSError, IndexError, ValueError, KeyError, AttributeError, TypeError):
        print('GF_UPLINK_EVIDENCE_INCOMPLETE')
        sys.exit(1)
    print('GF_UPLINK_MATRIX_COMPLETE', count, 'CF_EXEMPT' if 'cf_exception' in plan else 'DUAL')
