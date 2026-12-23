def uplink_snapshot(expected=(), sys_net=Path('/sys/class/net')):
    """Read-only local hints. No network packets, identity claims or route changes."""
    def ip(*args):
        raw = subprocess.run(['/usr/sbin/ip', '-j', *args], check=True,
                             capture_output=True, timeout=2).stdout
        rows = json.loads(raw)
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError
        return rows

    def inventory():
        return {path.name for path in sys_net.iterdir() if (path / 'device').exists()}

    def links():
        # ip -d also reports changing counters and timers. Compare only
        # link identity, state and the bonding fields used by uplink_state.
        result = {}
        for row in ip('-d', 'link', 'show'):
            link = {k: row.get(k) for k in ('ifindex', 'master', 'flags')}
            info = row.get('linkinfo') or {}
            if info.get('info_kind') == 'bond':
                data = info.get('info_data', {})
                link['linkinfo'] = {'info_kind': 'bond', 'info_data': {
                    k: data.get(k) for k in ('mode', 'active_slave')}}
            result[row['ifname']] = link
        return result

    def defaults():
        # Ignore the ticking lifetime of IPv6 router advertisements.
        return {family: [{k: v for k, v in row.items() if k != 'expires'}
                         for row in ip(flag, 'route', 'show', 'default')]
                for family, flag in [('inet', '-4'), ('inet6', '-6')]}

    def address_sample(owners):
        # A lease countdown and row ordering are not address transitions.
        result = {}
        for row in ip('address', 'show'):
            name = row['ifname']
            if name not in owners:
                continue
            if name in result:
                raise ValueError
            fields = ('family', 'local', 'prefixlen', 'scope', 'tentative', 'dadfailed', 'deprecated')
            items = [{k: a.get(k) for k in fields} for a in row['addr_info'] if a.get('scope') == 'global']
            result[name] = dict(ifindex=row['ifindex'], addr_info=sorted(items, key=json.dumps))
        return result

    try:
        hardware, devices, routes = inventory(), links(), defaults()
        owners = {devices[name].get('master') or name for name in hardware}
        addresses = address_sample(owners)
        # Check again across the sample. A cable move must not splice two paths.
        if hardware != inventory() or devices != links() or routes != defaults() or addresses != address_sample(owners):
            return {}
        ports = hardware | set(expected)
        return {name: uplink_state(name, devices, addresses, routes) if name in hardware else 'MISSING'
                for name in sorted(ports)}
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.SubprocessError):
        return {}


def uplink_state(name, devices, addresses, routes):
    link = devices[name]
    if 'UP' not in link['flags']:
        return 'ADMIN_DOWN'
    if 'LOWER_UP' not in link['flags']:
        return 'NO_CARRIER'
    target = link.get('master') or name
    owner = devices[target]
    if target != name:
        info = owner.get('linkinfo') or {}
        data = info.get('info_data', {})
        if info.get('info_kind') != 'bond' or data.get('mode') != 'active-backup':
            return 'UNKNOWN'
        active = data.get('active_slave')
        if not active or devices[active].get('master') != target or owner.get('master'):
            return 'UNKNOWN'
        if active != name:
            return 'STANDBY'
    if not {'UP', 'LOWER_UP'} <= set(owner['flags']):
        return 'UNKNOWN'
    row = addresses[target]
    if row['ifindex'] != owner['ifindex']:
        return 'UNKNOWN'
    families = {a['family'] for a in row['addr_info'] if a.get('scope') == 'global'
                and a.get('local') and not any(a.get(k) for k in ('tentative', 'dadfailed', 'deprecated'))}
    if not families:
        return 'NO_ADDRESS'
    for family in families:
        for route in routes[family]:
            if (route.get('dev') == target and route.get('type', 'unicast') == 'unicast'
                    and route.get('dst') == 'default'
                    and not {'linkdown', 'dead'} & set(route.get('flags', []))):
                return 'ROUTE_CANDIDATE'
    return 'NO_DEFAULT'


def uplink_notice(expected=(), stream=None):
    ports = uplink_snapshot(expected)
    state = 'LOCAL_ONLY'
    if not ports or any(v == 'UNKNOWN' for v in ports.values()):
        state = 'UNKNOWN'
    elif any(v not in ('ROUTE_CANDIDATE', 'STANDBY') for v in ports.values()) or \
            'ROUTE_CANDIDATE' not in ports.values():
        state = 'GAP'
    print('GF_UPLINKS ' + json.dumps({'local': state, 'ports': ports,
          'tailscale': 'UNVERIFIED', 'cloudflare': 'UNVERIFIED'}, sort_keys=True), file=stream)
    return {'LOCAL_ONLY': 0, 'UNKNOWN': 2, 'GAP': 3}[state]
