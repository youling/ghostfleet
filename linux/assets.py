"""Return only independently verified, public Linux release assets to the static builder."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import sys

from archive import MAX_BYTES, decode, require
import feed


def read(path, limit):
    require(not path.is_symlink() and path.is_file() and 0 < path.stat().st_size <= limit, 'INVALID_ASSET')
    data = path.read_bytes()
    require(0 < len(data) <= limit, 'INVALID_ASSET')
    return data


def assets(origin, channel, directory, policy, ring, approved):
    data = feed.policy(read(policy, 4096))
    require((origin, channel) == (data['origin'], data['channel']), 'WRONG_FEED')
    name = 'public-' + channel + '.txt'
    raw = read(directory / name, 512)
    sig = read(directory / (name + '.sig'), 8192)
    version, pin, _ = feed.verify(data, read(ring, 65536), raw, sig, 'public')
    require(pin == approved, 'WRONG_PACKAGE')
    payload = read(directory / (pin + '.zip'), MAX_BYTES)
    files = decode(payload, pin)
    require('host.pyz' not in files and files['VERSION'] == version.encode(), 'PUBLIC_PACKAGE_REQUIRED')
    return {name: raw, name + '.sig': sig, pin + '.zip': payload}


if __name__ == '__main__':
    _, origin, channel, directory, policy, ring, approved = sys.argv
    files = assets(origin, channel, Path(directory), Path(policy), Path(ring), approved)
    print(json.dumps({name: base64.b64encode(data).decode('ascii') for name, data in files.items()}))
