UPDATE_SERVICE = SERVICE.with_name('ghostfleet-presence-update.service')
UPDATE_TIMER = TIMER.with_name('ghostfleet-presence-update.timer')
UPDATE_UNIT = b"""[Unit]
Description=Check signed GhostFleet presence releases
After=network-online.target

[Service]
Type=oneshot
ExecCondition=/usr/bin/python3 -I /etc/ghostfleet/presence-recovery.py recover-interrupted
ExecStart=/usr/bin/python3 -I /usr/local/libexec/ghostfleet-heartbeat.py check-update
TimeoutStartSec=240
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=/etc/ghostfleet /usr/local/libexec
RuntimeDirectory=ghostfleet-presence
RuntimeDirectoryMode=0700
RuntimeDirectoryPreserve=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
"""
UPDATE_SCHEDULE = b"""[Unit]
Description=Retry GhostFleet presence updates after boot and network outages

[Timer]
OnBootSec=2min
OnUnitInactiveSec=15min
RandomizedDelaySec=2min

[Install]
WantedBy=timers.target
"""


def release_verifier():
    # Select by installed binary only. Never retry a rejected signature.
    for executable in ('/usr/bin/gpgv', '/usr/bin/sqv'):
        if Path(executable).is_file():
            if not os.access(executable, os.X_OK):
                break
            return executable
    raise ClientError('UPDATE_VERIFIER_MISSING')


def release_keyring():
    key = CONFIG.with_name('presence-release.gpg')
    if not key.exists() and not key.is_symlink():
        raise ClientError('UPDATE_TRUST_NOT_PROVISIONED')
    if not read_installed(key, 65536):
        raise ClientError('UPDATE_VERIFIER_MISSING')
    release_verifier()
    return key


def update_units(enable):
    units = [(UPDATE_SERVICE, UPDATE_UNIT), (UPDATE_TIMER, UPDATE_SCHEDULE)]
    rescue = CONFIG.with_name('presence-recovery.py')
    saved = None
    if rescue.is_symlink() or rescue.exists():
        saved = read_installed(rescue, 262144)
        if MARKER.encode() not in saved[:160] or b"commands.add_parser('recover-interrupted')" not in saved:
            raise ClientError('UPDATE_RECOVERY_DRIFT')
    existing = []
    for path, expected in units:
        if path.exists() or path.is_symlink():
            if read_installed(path, 4096) != expected:
                raise ClientError('UPDATE_UNIT_DRIFT')
            existing.append(path)
    if enable:
        safe_parent(CONFIG.parent, 0o700)
        safe_parent(SERVICE.parent)
        release_keyring()
        load_config(CONFIG)
        manifest = checked_manifest(read_installed(MANIFEST, 16384))
        validate_units(manifest)
        current = read_installed(SCRIPT, 262144)
        if (hashlib.sha256(current).hexdigest() != manifest['files'][str(SCRIPT)] or
                ("VERSION = '" + VERSION + "'").encode() not in current.splitlines() or
                b"commands.add_parser('check-update')" not in current):
            raise ClientError('UPDATE_BOOTSTRAP_REQUIRED')
        # Keep a verified, independent copy. Automatic upgrades never change it.
        if b"commands.add_parser('recover-interrupted')" not in current:
            raise ClientError('UPDATE_BOOTSTRAP_REQUIRED')
        if saved != current:
            atomic_write(rescue, current, 0o600)
        for path, expected in units:
            if path not in existing:
                atomic_write(path, expected, 0o644)
        systemctl('daemon-reload')
        systemctl('enable', '--now', UPDATE_TIMER.name)
        systemctl('is-active', '--quiet', UPDATE_TIMER.name)
        print('GF_UPDATE_TIMER_ACTIVE')
    elif existing or rescue.exists():
        if UPDATE_TIMER in existing:
            systemctl('disable', '--now', UPDATE_TIMER.name)
        for path in existing:
            path.unlink()
        rescue.unlink(missing_ok=True)
        systemctl('daemon-reload')


def resume_updates():
    # A paired node may be offline or awaiting its release trust anchor.
    # Never spend a second ticket or undo a working reporting identity.
    try:
        if UPDATE_TIMER.exists() or UPDATE_TIMER.is_symlink():
            # An existing timer may have been stopped for rollback. Only an
            # explicit enable-updates may override that operational decision.
            systemctl('is-enabled', '--quiet', UPDATE_TIMER.name)
            systemctl('is-active', '--quiet', UPDATE_TIMER.name)
        update_units(True)
    except ClientError as error:
        print('GF_UPDATE_PENDING', str(error), file=sys.stderr)
    except (OSError, subprocess.TimeoutExpired):
        print('GF_UPDATE_PENDING LOCAL_CHECK_FAILED', file=sys.stderr)


def release_bytes(origin, name, limit):
    url = check_origin(origin) + '/bootstrap/' + name
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
        with opener.open(request, timeout=12) as response:
            if response.status != 200 or response.geturl() != url:
                raise ClientError('UPDATE_RESPONSE_INVALID')
            raw = response.read(limit + 1)
    except urllib.error.HTTPError as error:
        error.close()
        if error.code in (403, 404):
            part = {'stable.txt': 'INDEX', 'stable.txt.sig': 'SIGNATURE'}.get(name, 'ARTIFACT')
            raise ClientError(f'UPDATE_{part}_HTTP_{error.code}') from None
        raise ClientError('UPDATE_UNAVAILABLE_RETRY_NEXT_INTERVAL') from None
    except OSError:
        raise ClientError('UPDATE_UNAVAILABLE_RETRY_NEXT_INTERVAL') from None
    if not raw or len(raw) > limit:
        raise ClientError('UPDATE_SIZE_INVALID')
    return raw


def verified_release(origin, key):
    raw = release_bytes(origin, 'stable.txt', 512)
    sig = release_bytes(origin, 'stable.txt.sig', 8192)
    with tempfile.TemporaryDirectory() as work:
        doc, proof = Path(work)/'index', Path(work)/'index.sig'
        doc.write_bytes(raw)
        proof.write_bytes(sig)
        verifier = release_verifier()
        if verifier == '/usr/bin/gpgv':
            args = ['--homedir', work, '--keyring', str(key), str(proof), str(doc)]
        else:
            args = ['--keyring', str(key), '--signature-file', str(proof), str(doc)]
        result = subprocess.run([verifier, *args], timeout=10, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'HOME': work})
        if result.returncode:
            raise ClientError('UPDATE_SIGNATURE_INVALID')
    match = re.fullmatch(rb'ghostfleet-presence/v1 stable ([0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}) ([a-f0-9]{64}) ([0-9]{10}) ([0-9]{10})\n', raw)
    if not match:
        raise ClientError('UPDATE_INDEX_INVALID')
    version, digest, start, end = (s.decode('ascii') for s in match.groups())
    if not (int(start) <= time.time() < int(end) <= int(start) + 86400):
        raise ClientError('UPDATE_INDEX_EXPIRED_OR_FUTURE')
    return version, digest


def check_update():
    # Called under the same maintenance lock as manual upgrade and removal.
    for directory in (CONFIG.parent, SCRIPT.parent, SERVICE.parent):
        safe_parent(directory)
    config = load_config(CONFIG)
    if upgrade_journal().exists() or upgrade_journal().is_symlink():
        rollback_upgrade(config)
        print('GF_UPGRADE_RECOVERED')
        return
    manifest = checked_manifest(read_installed(MANIFEST, 16384))
    validate_units(manifest)
    current = read_installed(SCRIPT, 262144)
    old_digest = hashlib.sha256(current).hexdigest()
    if manifest['files'][str(SCRIPT)] != old_digest:
        raise ClientError('LOCAL_REPORTER_DRIFT')
    origin = config['origin']
    version, digest = verified_release(origin, release_keyring())
    def number(value):
        return tuple(map(int, value.split('.')))
    def matches_version(source, value):
        return source.splitlines().count(("VERSION = '" + value + "'").encode()) == 1
    if not matches_version(current, VERSION):
        raise ClientError('UPDATE_RUNNING_VERSION_CHANGED')
    if number(version) <= number(VERSION):
        if version == VERSION and digest == old_digest:
            print('GF_UPGRADE_UNCHANGED ' + VERSION)
            return
        raise ClientError('UPDATE_DOWNGRADE_OR_REPACK')
    source = release_bytes(origin, digest + '.py', 262144)
    if hashlib.sha256(source).hexdigest() != digest or not matches_version(source, version):
        raise ClientError('UPDATE_ARTIFACT_MISMATCH')
    upgrade(argparse.Namespace(sha256=digest, expected_node_uid=config['node_uid'],
                               origin=origin, release_version=version), source)
