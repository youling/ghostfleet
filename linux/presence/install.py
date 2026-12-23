def atomic_write(path: Path, data: bytes, mode: int) -> None:
    if path.is_symlink(): raise ClientError('TARGET_SYMLINK_REFUSED')
    fd, tmp = tempfile.mkstemp(prefix='.gf-', dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(tmp, path)
        sync_directory(path.parent)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def sync_directory(path: Path) -> None:
    directory = os.open(path, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)

def safe_parent(path: Path, mode: int = 0o755) -> None:
    # Root effects use only fixed paths, never pathnames returned by the server.
    for parent in [path, *path.parents]:
        if parent.is_symlink(): raise ClientError('PARENT_SYMLINK_REFUSED')
    try:
        path.mkdir(parents=True, mode=mode)
    except FileExistsError:
        if not path.is_dir():
            raise ClientError('INSTALL_PARENT_NOT_DIRECTORY') from None
    else:
        # The bootstrap's restrictive umask must not hide a newly created
        # program directory from the systemd DynamicUser reporter.
        path.chmod(mode)
    if path.stat().st_uid != os.geteuid() or path.stat().st_mode & 0o022:
        raise ClientError('UNSAFE_PARENT_OWNER_OR_MODE')

def check_owned_files(root: Path = Path('/')) -> None:
    for p in [SCRIPT, SERVICE, TIMER]:
        target = root / p.relative_to('/')
        if target.exists() and (target.is_symlink() or MARKER.encode() not in target.read_bytes()[:160]):
            raise ClientError('UNOWNED_INSTALL_TARGET')

def install_files(config: dict, source: bytes, root: Path = Path('/')) -> None:
    check_owned_files(root)
    for p, mode in [(CONFIG.parent, 0o700), (SCRIPT.parent, 0o755), (SERVICE.parent, 0o755)]:
        safe_parent(root / p.relative_to('/'), mode)
    if MARKER.encode() not in source[:160]: raise ClientError('INVALID_INSTALLER_SOURCE')
    files = {str(SCRIPT): source, str(SERVICE): SERVICE_TEXT.encode(), str(TIMER): TIMER_TEXT.encode()}
    # Persist credential first. If a later local step fails, repair uses this same
    # identity/credential rather than consuming another ticket.
    atomic_write(root / CONFIG.relative_to('/'), json.dumps(config).encode(), 0o600)
    for p, data in files.items(): atomic_write(root / Path(p).relative_to('/'), data, 0o755 if p == str(SCRIPT) else 0o644)
    manifest = {'protocol': 'ghostfleet-presence-install/v1', 'files': {p: hashlib.sha256(data).hexdigest() for p, data in files.items()}}
    atomic_write(root / MANIFEST.relative_to('/'), json.dumps(manifest).encode(), 0o600)

def systemctl(*args: str) -> None:
    p = subprocess.run(['/usr/bin/systemctl', *args], timeout=50, capture_output=True, check=False)
    if p.returncode: raise ClientError('SYSTEMD_ACTION_FAILED_SEE_LOCAL_JOURNAL')

def install(args) -> None:
    if os.geteuid() != 0: raise ClientError('INSTALL_REQUIRES_OWNER_ROOT_CEREMONY')
    code_from_stdin = getattr(args, 'restore_code_stdin', False)
    if sys.platform != 'linux':
        raise ClientError('LINUX_REQUIRED')
    if code_from_stdin:
        if not args.restore_node or not args.ticket or args.replace:
            raise ClientError('RESTORE_CODE_REQUIRES_UID_AND_TICKET')
        if sys.stdin.isatty():
            raise ClientError('RESTORE_CODE_REQUIRES_PRIVATE_STDIN')
    elif not sys.stdin.isatty():
        raise ClientError('LINUX_INTERACTIVE_TERMINAL_REQUIRED')
    origin = check_origin(args.origin)
    check_owned_files()
    if CONFIG.is_symlink() or MANIFEST.is_symlink(): raise ClientError('TARGET_SYMLINK_REFUSED')
    existing = load_config(CONFIG) if CONFIG.exists() else None
    restore_uid = args.restore_node
    if restore_uid is not None:
        if not UID.fullmatch(restore_uid): raise ClientError('INVALID_NODE_UID')
        if existing and (existing['node_uid'] != restore_uid or existing['origin'] != origin):
            raise ClientError('NODE_IDENTITY_CONFLICT')
        if not args.ticket: raise ClientError('RESTORE_TICKET_REQUIRED')
    elif existing and not args.replace:
        raise ClientError('ALREADY_INSTALLED_USE_REPAIR_OR_EXPLICIT_REPLACE')
    defaults = existing['units'] if restore_uid and existing else DEFAULT_UNITS
    units = {role: getattr(args, role + '_unit') for role in defaults}
    units = {role: defaults[role] if unit is None else unit for role, unit in units.items()}
    if any(not UNIT.fullmatch(v) for v in units.values()): raise ClientError('INVALID_UNIT_MAP')
    ticket = args.ticket or input('Ticket ID: ').strip()
    if not TICKET.fullmatch(ticket): raise ClientError('INVALID_TICKET')
    if restore_uid and existing and existing.get('restore_ticket_id') == ticket:
        finish_restore({**existing, 'units': units})
        return
    if code_from_stdin:
        raw_code = sys.stdin.buffer.readline(10)
        if not re.fullmatch(rb'[0-9]{8}\n', raw_code):
            raise ClientError('INVALID_CODE')
        code = raw_code[:8].decode('ascii')
    else:
        code = input('一次性 8 位短码（输入可见） / One-time 8-digit code (visible): ').strip()
        if not re.fullmatch(r'\d{8}', code, flags=re.ASCII): raise ClientError('INVALID_CODE')
    for parent, mode in [(CONFIG.parent, 0o700), (SCRIPT.parent, 0o755), (SERVICE.parent, 0o755)]:
        safe_parent(parent, mode)
    claim = {'short_code': code}
    if restore_uid:
        claim.update(expected_node_uid=restore_uid, restore=True)
    elif existing:
        claim['expected_node_uid'] = existing['node_uid']
    try: received = post_json(origin, '/v1/enrollment-tickets/' + ticket + '/claim', claim)
    except ClientError as error:
        # Network outcome can be ambiguous. Never automatically claim again.
        raise ClientError(str(error) + '; CLAIM_NOT_RETRIED_REISSUE_SAME_NODE_IF_NEEDED') from None
    config = validate_config({'origin': origin, 'node_uid': received.get('node_uid'),
                              'reporting_token': received.get('reporting_token'), 'units': units})
    expected_uid = restore_uid or (existing and existing['node_uid'])
    if expected_uid and config['node_uid'] != expected_uid:
        raise ClientError('NODE_IDENTITY_CONFLICT')
    if restore_uid:
        config['restore_ticket_id'] = ticket
        finish_restore(config)
    else:
        install_claimed_reporter(config, Path(__file__).read_bytes(), existing)
        print('GF_INSTALLED; SSH_AND_PROVIDER_CONFIG_UNCHANGED')


def install_claimed_reporter(config: dict, source: bytes, existing: dict | None = None) -> None:
    """Install the already-claimed reporter from the managed bootstrap."""
    if existing and existing['node_uid'] != config['node_uid']:
        raise ClientError('NODE_IDENTITY_CONFLICT')
    if existing:
        systemctl('stop', TIMER.name, SERVICE.name)
    install_files(config, source)
    activate_reporter('start')


def activate_reporter(action: str) -> None:
    systemctl('daemon-reload')
    systemctl('enable', '--now', TIMER.name)
    systemctl(action, SERVICE.name)


def finish_restore(config: dict) -> None:
    install_files(config, Path(__file__).read_bytes())
    activate_reporter('restart')
    print('GF_ORIGINAL_NODE_HEARTBEAT_OK ' + config['node_uid'])

def repair() -> None:
    if os.geteuid() != 0: raise ClientError('REPAIR_REQUIRES_ROOT')
    config = load_config(CONFIG)
    install_files(config, Path(__file__).read_bytes())
    systemctl('daemon-reload'); systemctl('enable', '--now', TIMER.name); systemctl('start', SERVICE.name)
    print('GF_REPAIRED; NO_NEW_TICKET_OR_NODE')
