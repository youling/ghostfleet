def service_state(unit: str, runner=subprocess.run) -> str:
    if not UNIT.fullmatch(unit): raise ClientError('INVALID_UNIT')
    try:
        p = runner(['/usr/bin/systemctl', '--system', 'show', '--property=LoadState', '--property=ActiveState', '--', unit],
                   capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired): return 'unknown'
    fields = dict(line.split('=', 1) for line in p.stdout.splitlines() if '=' in line)
    if fields.get('LoadState') == 'not-found':
        # Only fall back when the Debian unit is absent. Never mask an inactive or failed service.
        if unit == DEFAULT_UNITS['ssh']:
            return service_state('sshd.service', runner)
        return 'not_found'
    if p.returncode or fields.get('LoadState') != 'loaded': return 'unknown'
    active = fields.get('ActiveState')
    return active if active in ACTIVE_STATES else 'unknown'

def service_snapshot_file_ok(info: os.stat_result) -> bool:
    return (stat.S_ISREG(info.st_mode) and info.st_uid == 0 and
            stat.S_IMODE(info.st_mode) == 0o644 and info.st_size <= 4096)

def read_service_snapshot(path: Path, units: dict) -> dict:
    unknown = {role: 'unknown' for role in units}
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_CLOEXEC', 0))
        with os.fdopen(fd, 'rb') as stream:
            fd = None
            if not service_snapshot_file_ok(os.fstat(stream.fileno())):
                return unknown
            raw = stream.read(4097)
        if len(raw) > 4096:
            return unknown
        data = json.loads(raw)
        if not isinstance(data, dict) or set(data) != {'protocol', 'observed_at', 'services'} or data['protocol'] != SERVICE_SNAPSHOT_PROTOCOL:
            return unknown
        observed_at = data['observed_at']
        if (isinstance(observed_at, bool) or not isinstance(observed_at, (int, float)) or
                not 0 <= time.monotonic() - observed_at <= 30):
            return unknown
        services = data['services']
        if not isinstance(services, dict) or set(services) != set(units):
            return unknown
        if any(not isinstance(value, str) or value not in ACTIVE_STATES | {'not_found', 'unknown'}
               for value in services.values()):
            return unknown
        return dict(services)
    except (OSError, ValueError, TypeError, UnicodeError):
        return unknown
    finally:
        if fd is not None:
            os.close(fd)

def probe() -> None:
    # ExecStartPre=! runs this fixed, read-only probe with UID 0 so systemctl
    # uses systemd's private local API instead of the DynamicUser D-Bus identity
    # path. The process still has CapabilityBoundingSet= empty and the unit's
    # filesystem/network sandbox; it never accepts a command or unit from a peer.
    if os.geteuid() != 0:
        raise ClientError('SERVICE_PROBE_REQUIRES_ROOT')
    try:
        fd = sys.stdout.fileno()
        info = os.fstat(fd)
        path_info = SERVICE_SNAPSHOT.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or
                not stat.S_ISREG(path_info.st_mode) or path_info.st_uid != 0 or
                (info.st_dev, info.st_ino) != (path_info.st_dev, path_info.st_ino)):
            raise ClientError('SERVICE_PROBE_OUTPUT_UNSAFE')
        # systemd opens StandardOutput=file: as the manager (root) before the
        # service sandbox. Keep the file root-owned, but readable by DynamicUser.
        os.fchmod(fd, 0o644)
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
    except (OSError, ValueError):
        raise ClientError('SERVICE_PROBE_OUTPUT_UNAVAILABLE') from None
    config_path = Path(os.getenv('CREDENTIALS_DIRECTORY', str(CONFIG.parent))) / 'presence.json'
    config = load_config(config_path)
    services = {role: service_state(unit) for role, unit in config['units'].items()}
    payload = json.dumps({'protocol': SERVICE_SNAPSHOT_PROTOCOL, 'observed_at': time.monotonic(), 'services': services},
                         separators=(',', ':')).encode()
    try:
        offset = 0
        while offset < len(payload):
            offset += os.write(fd, payload[offset:])
        os.fsync(fd)
    except OSError:
        raise ClientError('SERVICE_PROBE_OUTPUT_WRITE_FAILED') from None

def collect(config: dict, service_states: dict | None = None) -> dict:
    try:
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        if not re.fullmatch(r'[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}', boot): boot = None
    except OSError: boot = None
    services = service_states if service_states is not None else {
        role: service_state(unit) for role, unit in config['units'].items()
    }
    return {'protocol': 'ghostfleet-heartbeat/v1', 'boot_id': boot, 'reporter_version': VERSION,
            'services': services}

def report(config: dict, allow_loopback: bool = False, service_state_file: Path | None = None) -> None:
    if service_state_file:
        # Replace fd 1 itself before reading the root-owned snapshot. CPython's
        # standard stream has closefd=False: closing its wrapper is not enough.
        # fd 2 is the unit's existing journal stream, not the snapshot file.
        try: os.dup2(2, 1)
        except OSError:
            raise ClientError('SERVICE_SNAPSHOT_STDOUT_REDIRECT_FAILED') from None
        service_states = read_service_snapshot(service_state_file, config['units'])
    else:
        service_states = None
    result = post_json(config['origin'], '/v1/nodes/' + config['node_uid'] + '/heartbeat',
                       collect(config, service_states), config['reporting_token'], allow_loopback)
    if result.get('node_uid') != config['node_uid'] or not isinstance(result.get('received_at'), str):
        raise ClientError('RESPONSE_IDENTITY_MISMATCH')
    print('GF_HEARTBEAT_OK', file=sys.stderr if service_state_file else sys.stdout, flush=True)
