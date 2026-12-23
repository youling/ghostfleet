def upgrade_journal() -> Path:
    return CONFIG.with_name('presence-upgrade.json')


def read_installed(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ClientError('UPGRADE_INSTALLATION_INCOMPLETE')
    info = path.stat()
    if info.st_uid != os.geteuid() or info.st_mode & 0o022 or info.st_size > limit:
        raise ClientError('UNSAFE_INSTALLED_FILE')
    return path.read_bytes()


def checked_manifest(raw: bytes) -> dict:
    data = json.loads(raw)
    if (not isinstance(data, dict) or data.get('protocol') != 'ghostfleet-presence-install/v1'
        or not isinstance(data.get('files'), dict) or set(data['files']) != {str(SCRIPT), str(SERVICE), str(TIMER)}
        or any(not isinstance(v, str) or not re.fullmatch(r'[a-f0-9]{64}', v) for v in data['files'].values())):
        raise ClientError('INVALID_INSTALL_MANIFEST')
    return data


def validate_units(manifest: dict) -> None:
    for unit in (SERVICE, TIMER):
        if hashlib.sha256(read_installed(unit, 16384)).hexdigest() != manifest['files'][str(unit)]:
            raise ClientError('LOCAL_UNIT_DRIFT')


def clear_upgrade_journal() -> None:
    journal = upgrade_journal()
    journal.unlink()
    sync_directory(journal.parent)


def rollback_upgrade(config: dict) -> None:
    journal = json.loads(read_installed(upgrade_journal(), 512 * 1024))
    if journal.get('node_uid') != config['node_uid'] or journal.get('origin') != config['origin']:
        raise ClientError('UPGRADE_JOURNAL_IDENTITY_MISMATCH')
    manifest_bytes = base64.b64decode(journal['manifest'], validate=True)
    manifest = checked_manifest(manifest_bytes)
    old_script = base64.b64decode(journal['reporter'], validate=True)
    if hashlib.sha256(old_script).hexdigest() != manifest['files'][str(SCRIPT)]:
        raise ClientError('UPGRADE_JOURNAL_DIGEST_MISMATCH')
    validate_units(manifest)
    atomic_write(SCRIPT, old_script, 0o755)
    atomic_write(MANIFEST, manifest_bytes, 0o600)
    systemctl('restart', SERVICE.name)
    clear_upgrade_journal()


def upgrade(args, source=None) -> None:
    """Upgrade an existing reporter without touching its credentials or units."""
    if source is None:
        source = Path(__file__).read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    if args.sha256 != digest or MARKER.encode() not in source[:160]:
        raise ClientError('UPGRADE_ARTIFACT_DIGEST_MISMATCH')
    check_origin(args.origin)
    for parent in (CONFIG.parent, SCRIPT.parent, SERVICE.parent):
        if not parent.is_dir():
            raise ClientError('UPGRADE_INSTALLATION_INCOMPLETE')
        safe_parent(parent)
    config = load_config(CONFIG)
    if config['node_uid'] != args.expected_node_uid or config['origin'] != args.origin:
        raise ClientError('NODE_IDENTITY_CONFLICT')
    journal = upgrade_journal()
    if journal.is_symlink() or journal.exists():
        rollback_upgrade(config)
    old_script = read_installed(SCRIPT, 262144)
    old_manifest = read_installed(MANIFEST, 16384)
    manifest = checked_manifest(old_manifest)
    validate_units(manifest)
    if hashlib.sha256(old_script).hexdigest() != manifest['files'][str(SCRIPT)]:
        raise ClientError('LOCAL_REPORTER_DRIFT')
    systemctl('is-enabled', '--quiet', TIMER.name)
    systemctl('is-active', '--quiet', TIMER.name)
    if source == old_script:
        systemctl('restart', SERVICE.name)
        print('GF_UPGRADE_UNCHANGED ' + VERSION)
        return

    saved = {'node_uid': config['node_uid'], 'origin': config['origin'],
             'reporter': base64.b64encode(old_script).decode(),
             'manifest': base64.b64encode(old_manifest).decode()}
    atomic_write(journal, json.dumps(saved).encode(), 0o600)
    try:
        manifest['files'][str(SCRIPT)] = digest
        atomic_write(SCRIPT, source, 0o755)
        atomic_write(MANIFEST, json.dumps(manifest).encode(), 0o600)
        systemctl('restart', SERVICE.name)
    except (ClientError, OSError, subprocess.TimeoutExpired, KeyboardInterrupt):
        rollback_upgrade(config)
        raise ClientError('GF_UPGRADE_FAILED_ROLLED_BACK') from None
    clear_upgrade_journal()
    print('GF_UPGRADE_OK ' + getattr(args, 'release_version', VERSION))
