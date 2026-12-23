def remove() -> None:
    if os.geteuid() != 0: raise ClientError('REMOVE_REQUIRES_ROOT')
    check_owned_files()
    if not MANIFEST.is_file() or MANIFEST.is_symlink(): raise ClientError('INSTALL_MANIFEST_REQUIRED')
    data = json.loads(MANIFEST.read_text())
    if data.get('protocol') != 'ghostfleet-presence-install/v1' or set(data.get('files', {})) != {str(SCRIPT), str(SERVICE), str(TIMER)}:
        raise ClientError('INVALID_INSTALL_MANIFEST')
    for p in [SCRIPT, SERVICE, TIMER]:
        if p.exists() and hashlib.sha256(p.read_bytes()).hexdigest() != data['files'][str(p)]:
            raise ClientError('LOCAL_DRIFT_REVIEW_BEFORE_REMOVE')
    update_units(False)
    systemctl('disable', '--now', TIMER.name); systemctl('stop', SERVICE.name)
    for p in [SCRIPT, SERVICE, TIMER, CONFIG, MANIFEST]:
        if p.is_symlink(): raise ClientError('TARGET_SYMLINK_REFUSED')
        p.unlink(missing_ok=True)
    systemctl('daemon-reload')
    print('GF_REMOVED; REVOKE_REPORTING_IN_PANEL_SEPARATELY; SSH_UNCHANGED')

@contextmanager
def maintenance_lock():
    import fcntl

    lock_dir = LOCK_DIR
    safe_parent(lock_dir, 0o700)
    fd = os.open(lock_dir / 'maintenance.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'rb') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ClientError('LOCAL_MAINTENANCE_IN_PROGRESS') from None
        yield


def require_clean_upgrade():
    journal = upgrade_journal()
    if journal.exists() or journal.is_symlink():
        raise ClientError('UPGRADE_RECOVERY_REQUIRED_RERUN_PINNED_UPGRADE')


def recover_interrupted() -> int:
    journal = upgrade_journal()
    if journal.exists() or journal.is_symlink():
        rollback_upgrade(load_config(CONFIG))
        print('GF_UPGRADE_RECOVERED')
        return 1  # ExecCondition skips the network check for this cycle.
    return 0


def mutate(args) -> int | None:
    if sys.platform != 'linux' or os.geteuid() != 0:
        raise ClientError('LINUX_ROOT_REQUIRED')
    with maintenance_lock():
        if args.action == 'recover-interrupted':
            return recover_interrupted()
        if args.action == 'check-update':
            check_update()
            return
        if args.action == 'upgrade':
            upgrade(args)
            resume_updates()
            return
        require_clean_upgrade()
        if args.action == 'enable-updates':
            update_units(True)
            return
        if args.action == 'resume-updates':
            resume_updates()
            return
        if args.action == 'install': install(args)
        elif args.action == 'repair': repair()
        elif args.action == 'remove':
            remove()
            return
        else:
            raise ClientError('UNKNOWN_MAINTENANCE_ACTION')
        resume_updates()
