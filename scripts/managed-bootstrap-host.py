"""Host and reporter stage of the owner-authorized managed bootstrap."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

import heartbeat


PAIR = re.compile(r'[0-9a-f]{64}')
CODE = re.compile(r'[0-9A-HJKMNP-TV-Z]{6}', re.ASCII | re.IGNORECASE)
PROOF_FIELDS = {'request_id', 'request_secret', 'short_code'}
MANAGED_PROFILE = 'FULL_MANAGED_LOWER_NODE'


def check_local_host():
    if sys.platform != 'linux' or os.geteuid() != 0:
        raise heartbeat.ClientError('OWNER_ROOT_TERMINAL_REQUIRED')
    if sys.version_info < (3, 10):
        raise heartbeat.ClientError('PYTHON_3_10_REQUIRED')
    omv = Path('/etc/openmediavault')
    if omv.exists() or omv.is_symlink():
        raise heartbeat.ClientError('OMV_PROFILE_REQUIRES_OWNER_PREFLIGHT')
    if Path('/proc/1/comm').read_text().strip() != 'systemd' or not Path('/run/systemd/system').is_dir():
        raise heartbeat.ClientError('SYSTEMD_MANAGER_REQUIRED')


def check_install_paths():
    paths = (heartbeat.CONFIG, heartbeat.MANIFEST, heartbeat.SCRIPT, heartbeat.SERVICE, heartbeat.TIMER)
    for pathname in paths:
        for location in [pathname, *pathname.parents]:
            try:
                info = location.lstat()
            except FileNotFoundError:
                continue
            matches_type = stat.S_ISREG(info.st_mode) if location == pathname else stat.S_ISDIR(info.st_mode)
            if not matches_type or info.st_uid != 0 or info.st_mode & 0o022:
                raise heartbeat.ClientError('UNSAFE_REPORTER_INSTALL_PATH')
    heartbeat.check_owned_files()


def read_proof(raw):
    if len(raw) > 1024:
        raise heartbeat.ClientError('INVALID_MANAGED_PAIRING_PROOF')
    try:
        proof = json.loads(raw)
    except (UnicodeError, ValueError):
        raise heartbeat.ClientError('INVALID_MANAGED_PAIRING_PROOF') from None
    if isinstance(proof, dict) and set(proof) == {'bootstrap_sha256', 'short_code'}:
        if (isinstance(proof['bootstrap_sha256'], str) and PAIR.fullmatch(proof['bootstrap_sha256'])
                and isinstance(proof['short_code'], str)
                and re.fullmatch(r'[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{6}', proof['short_code'])):
            return proof
        raise heartbeat.ClientError('INVALID_MANAGED_PAIRING_PROOF')
    if not isinstance(proof, dict) or set(proof) != PROOF_FIELDS or any(not isinstance(v, str) for v in proof.values()):
        raise heartbeat.ClientError('INVALID_MANAGED_PAIRING_PROOF')
    if not PAIR.fullmatch(proof['request_id']) or not PAIR.fullmatch(proof['request_secret']) or not CODE.fullmatch(proof['short_code']):
        raise heartbeat.ClientError('INVALID_MANAGED_PAIRING_PROOF')
    proof['short_code'] = proof['short_code'].upper()
    return proof


def install(origin, raw, reporter_source):
    check_local_host()
    with heartbeat.maintenance_lock():
        heartbeat.require_clean_upgrade()
        install_locked(origin, raw, reporter_source)


def install_locked(origin, raw, reporter_source):
    check_install_paths()
    approved_origin = heartbeat.check_origin(origin)
    proof = read_proof(raw)
    existing = heartbeat.load_config(heartbeat.CONFIG) if heartbeat.CONFIG.exists() else None
    if existing:
        if 'bootstrap_sha256' in proof:
            raise heartbeat.ClientError('ALREADY_REGISTERED_CONFIGURE_IN_PANEL')
        if existing['origin'] != approved_origin:
            raise heartbeat.ClientError('EXISTING_REPORTER_ORIGIN_MISMATCH')
        proof['expected_node_uid'] = existing['node_uid']
    try:
        receipt = heartbeat.post_json(approved_origin, '/v1/managed-enrollment/claim', proof)
    except heartbeat.ClientError as error:
        raise heartbeat.ClientError(str(error) + ' MANAGED_CLAIM_NOT_RETRIED') from None
    if receipt.get('profile') != MANAGED_PROFILE or set(receipt) != {'ok', 'node_uid', 'profile', 'reporting_token'}:
        raise heartbeat.ClientError('INVALID_MANAGED_REPORTER_RECEIPT')
    config = heartbeat.validate_config({'origin': approved_origin, 'node_uid': receipt['node_uid'],
        'reporting_token': receipt['reporting_token'], 'units': heartbeat.DEFAULT_UNITS})
    heartbeat.install_claimed_reporter(config, reporter_source, existing)


def maintenance(admin_check):
    """Enrollment alone never attests remote administrator access."""
    try:
        profile = subprocess.run(['/bin/sh', '-s'], input=admin_check,
            env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        status = 'PROFILE_OK' if profile.returncode == 0 else 'PROFILE_REVIEW_REQUIRED'
    except (OSError, subprocess.TimeoutExpired):
        status = 'PROFILE_UNKNOWN'
    print('GF_ADMIN_TASK_REQUIRED', status, 'OWNER_BINDING_AND_REMOTE_PROOF_PENDING')
    try:
        heartbeat.mutate(argparse.Namespace(action='resume-updates'))
    except heartbeat.ClientError as error:
        print('GF_UPDATE_PENDING', str(error), file=sys.stderr)
    except (OSError, subprocess.TimeoutExpired):
        print('GF_UPDATE_PENDING LOCAL_CHECK_FAILED', file=sys.stderr)


def reconcile_updates(origin, uid, reporter_source):
    """Repair only a missing updater on an already claimed, pinned installation."""
    check_local_host()
    with heartbeat.maintenance_lock():
        heartbeat.require_clean_upgrade()
        check_install_paths()
        config = heartbeat.load_config(heartbeat.CONFIG)
        if config['origin'] != heartbeat.check_origin(origin) or config['node_uid'] != uid:
            raise heartbeat.ClientError('NODE_IDENTITY_CONFLICT')
        if os.path.lexists(heartbeat.UPDATE_TIMER):
            raise heartbeat.ClientError('UPDATE_TIMER_PRESENT_RECHECK')
        # An interrupted install or a mask needs a separate decision.
        if os.path.lexists(heartbeat.UPDATE_SERVICE) or os.path.lexists(
                heartbeat.CONFIG.with_name('presence-recovery.py')):
            raise heartbeat.ClientError('UPDATE_PARTIAL_INSTALL_REVIEW')
        for unit in (heartbeat.UPDATE_SERVICE, heartbeat.UPDATE_TIMER):
            load = subprocess.check_output(['/usr/bin/systemctl', '--system', 'show',
                '--property=LoadState', '--value', '--', unit.name], timeout=5, stderr=subprocess.DEVNULL)
            if load.strip() != b'not-found':
                raise heartbeat.ClientError('UPDATE_UNIT_PRESENT_RECHECK')
        manifest = heartbeat.checked_manifest(heartbeat.read_installed(heartbeat.MANIFEST, 16384))
        heartbeat.validate_units(manifest)
        current = heartbeat.read_installed(heartbeat.SCRIPT, 262144)
        if manifest['files'][str(heartbeat.SCRIPT)] != hashlib.sha256(current).hexdigest():
            raise heartbeat.ClientError('LOCAL_REPORTER_DRIFT')
        for check in ('is-enabled', 'is-active'):
            heartbeat.systemctl(check, '--quiet', heartbeat.TIMER.name)
        version, digest = heartbeat.verified_release(origin, heartbeat.release_keyring())
        if version != heartbeat.VERSION or digest != hashlib.sha256(reporter_source).hexdigest():
            raise heartbeat.ClientError('UPDATE_NOT_SIGNED_FOR_THIS_STAGE')
        if current != reporter_source:
            old = re.findall(rb"^VERSION = '([0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6})'$", current, re.M)
            if len(old) != 1 or tuple(map(int, old[0].split(b'.'))) >= tuple(map(int, version.split('.'))):
                raise heartbeat.ClientError('UPDATE_DOWNGRADE_OR_REPACK')
            heartbeat.upgrade(argparse.Namespace(origin=origin, sha256=digest,
                              expected_node_uid=uid), reporter_source)
        heartbeat.update_units(True)
        print('GF_UPDATE_BOOTSTRAPPED REMOTE_READBACK_REQUIRED')


def main(reporter_source, admin_check=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', required=True)
    parser.add_argument('--reconcile-uid')
    args = parser.parse_args()
    try:
        if args.reconcile_uid is not None:
            reconcile_updates(args.origin, args.reconcile_uid, reporter_source)
            return 0
        install(args.origin, sys.stdin.buffer.read(1025), reporter_source)
        print('GF_MANAGED_HOST_STAGE_OK REPORTER_STARTED')
        if admin_check:
            maintenance(admin_check)
        heartbeat.uplink_notice(stream=sys.stderr)
        return 0
    except heartbeat.ClientError as error:
        print('GF_MANAGED_HOST_ERROR ' + str(error), file=sys.stderr)
    except (OSError, ValueError, subprocess.SubprocessError):
        print('GF_MANAGED_HOST_ERROR LOCAL_OPERATION_FAILED', file=sys.stderr)
    return 1
