"""Offline release owner. Sign approved Linux bytes, or verify an independently published copy."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import time

from archive import MAX_BYTES, decode, require
import feed


def release(action, source, version, pin, flavor, policy, keyring, directory):
    data = feed.policy(policy.read_bytes())
    key = keyring.read_bytes()
    require(0 < len(key) <= 65536 and sha256(key).hexdigest() == data['keyring_sha256'], 'KEYRING_DRIFT')
    require(not source.is_symlink() and source.is_file() and source.stat().st_size <= MAX_BYTES,
            'INVALID_SOURCE')
    payload = source.read_bytes()
    files = decode(payload, pin)
    require(files['VERSION'] == version.encode() and ('host.pyz' in files) == (flavor == 'site'),
            'ARTIFACT_MISMATCH')
    name = flavor + '-' + data['channel'] + '.txt'
    origin = data['origin']
    if action == 'sign':
        require(not directory.exists(), 'NEW_DIRECTORY_REQUIRED')
        raw = feed.index(origin, data['channel'], flavor, version, pin, int(time.time()))
        result = subprocess.run(['/usr/bin/gpg', '--no-options', '--batch', '--no-tty',
                                 '--pinentry-mode', 'error', '--local-user', data['signer'],
                                 '--detach-sign', '--output', '-', '-'], input=raw,
                                capture_output=True, timeout=30)
        require(result.returncode == 0, 'SIGNER_UNAVAILABLE')
        sig = result.stdout
    else:
        require(action == 'readback', 'INVALID_ACTION')
        raw = feed.download(origin, name, 512)
        sig = feed.download(origin, name + '.sig', 8192)
        require(raw == (directory / name).read_bytes() and sig == (directory / (name + '.sig')).read_bytes(),
                'PUBLISHED_PAIR_MISMATCH')
    got, digest, expires = feed.verify(data, key, raw, sig, flavor)
    require((got, digest) == (version, pin), 'PUBLISHED_RELEASE_MISMATCH')
    if action == 'sign':
        directory.mkdir(mode=0o700)
        (directory / (pin + '.zip')).write_bytes(payload)
        (directory / (name + '.sig')).write_bytes(sig)
        (directory / name).write_bytes(raw)
        return 'SIGNED_NOT_PUBLISHED', expires
    require(feed.download(origin, digest + '.zip', MAX_BYTES) == payload and time.time() < expires,
            'PUBLISHED_ARTIFACT_MISMATCH')
    return 'READBACK_OK', expires


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('sign', 'readback'))
    for name in ('source', 'policy', 'keyring', 'directory'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--pin', required=True)
    parser.add_argument('--flavor', choices=('public', 'site'), required=True)
    try:
        print(*release(**vars(parser.parse_args())))
    except (ValueError, OSError, subprocess.SubprocessError):
        sys.exit('RELEASE_NOT_CONFIRMED')
