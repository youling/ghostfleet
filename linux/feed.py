"""Fixed Linux release feed. No instructions, credentials or trust from the network."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from archive import MAX_BYTES, SUPERVISOR, decode, require, version_tuple
from guard import checked, write

POLICY = Path('/etc/ghostfleet/linux-update.json')
RING = POLICY.with_name('linux-release.gpg')
INBOX = Path('/var/lib/ghostfleet-linux-inbox')


def policy(raw):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), 'DUPLICATE_SETTING')
        return obj
    require(len(raw) <= 4096, 'BAD_UPDATE_POLICY')
    data = json.loads(raw, object_pairs_hook=unique)
    keys = {'origin', 'channel', 'signer', 'keyring_sha256'}
    require(isinstance(data, dict) and set(data) in (keys, keys | {'inbox_uid'})
            and all(type(data[k]) is str for k in keys), 'BAD_UPDATE_POLICY')
    if 'inbox_uid' in data:
        uid = data['inbox_uid']
        require(type(uid) is int and 0 < uid < 2**32 - 1, 'BAD_INBOX_UID')
    url = urllib.parse.urlsplit(data['origin'])
    require(url.scheme == 'https' and url.hostname and len(url.hostname) <= 253
            and data['origin'] == urllib.parse.urlunsplit(('https', url.hostname, '', '', ''))
            and re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}',
                             url.hostname), 'BAD_RELEASE_ORIGIN')
    require(data['channel'] in ('canary', 'stable') and
            re.fullmatch('[A-F0-9]{40}|[A-F0-9]{64}', data['signer']) and
            re.fullmatch('[a-f0-9]{64}', data['keyring_sha256']), 'BAD_UPDATE_POLICY')
    return data


def trust():
    require(os.path.lexists(POLICY) and os.path.lexists(RING), 'UPDATE_TRUST_PENDING')
    checked(POLICY.parent, directory=True)
    checked(POLICY)
    checked(RING)
    data = policy(POLICY.read_bytes())
    key = RING.read_bytes()
    require(0 < len(key) <= 65536 and sha256(key).hexdigest() == data['keyring_sha256'], 'KEYRING_DRIFT')
    return data, key


def tick(guard):
    result = 'UPDATE_UNCONFIRMED'
    try:
        result = poll(guard)
        return result
    except ValueError as exc:
        if re.fullmatch('[A-Z_]{1,64}', str(exc)):
            result = str(exc)
        raise
    finally:
        write(guard.root / 'last-check.json', json.dumps(dict(
            checked_at=int(time.time()), result=result), sort_keys=True).encode())


def status(guard, timer):
    pin = guard.active()
    version, site = guard.inspect(pin) if pin else (None, None)
    record = guard.root / 'last-check.json'
    last = None
    if os.path.lexists(record):
        checked(record)
        item = json.loads(record.read_bytes())
        require(type(item['checked_at']) is int and re.fullmatch('[A-Z_]{1,64}', item['result']),
                'INVALID_CHECK_RECORD')
        last = dict(checked_at=item['checked_at'], result=item['result'])
    try:
        config, _ = trust()
        channel = config['channel']
        transport = 'inbox' if 'inbox_uid' in config else 'https'
    except (OSError, ValueError):
        channel = 'UNVERIFIED'
        transport = 'UNVERIFIED'
    return dict(version='.'.join(map(str, version)) if version else None,
                sha256=pin, flavor=('site' if site else 'public') if version else None,
                timer=timer['ActiveState'], startup=timer['UnitFileState'],
                recovery_required=os.path.lexists(guard.journal), pending=os.path.lexists(guard.pending),
                channel=channel, transport=transport, last_check=last)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError('UPDATE_REDIRECT_REFUSED')


def download(origin, name, limit):
    url = origin + '/bootstrap/linux/' + name
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    request = urllib.request.Request(url, headers={'User-Agent': 'GhostFleet-Reporter/1'})
    try:
        with opener.open(request, timeout=15) as response:
            require(response.status == 200 and response.geturl() == url, 'UPDATE_RESPONSE_INVALID')
            data = response.read(limit + 1)
    except urllib.error.HTTPError as error:
        error.close()
        raise ValueError('UPDATE_HTTP_ERROR') from None
    except OSError:
        raise ValueError('UPDATE_UNAVAILABLE') from None
    require(0 < len(data) <= limit, 'UPDATE_SIZE_INVALID')
    return data


def index(origin, channel, flavor, version, pin, start):
    version_tuple(version)
    require(flavor in ('public', 'site') and channel in ('canary', 'stable')
            and re.fullmatch('[0-9a-f]{64}', pin), 'INVALID_RELEASE')
    return (f'ghostfleet-linux/v1 {origin} {channel} {flavor} {version} {pin} '
            f'{start} {start + 86400}\n').encode('ascii')


def verifier():
    for executable in ('/usr/bin/gpgv', '/usr/bin/sqv'):
        if Path(executable).is_file():
            require(os.access(executable, os.X_OK), 'UPDATE_VERIFIER_UNAVAILABLE')
            return executable
    raise ValueError('UPDATE_VERIFIER_UNAVAILABLE')


def verify(data, key, raw, sig, flavor):
    require(0 < len(raw) <= 512 and 0 < len(sig) <= 8192, 'BAD_RELEASE_METADATA')
    require(0 < len(key) <= 65536 and sha256(key).hexdigest() == data['keyring_sha256'], 'KEYRING_DRIFT')
    with tempfile.TemporaryDirectory() as work:
        ring, proof = Path(work, 'release.gpg'), Path(work, 'index.sig')
        ring.write_bytes(key)
        proof.write_bytes(sig)
        tool = verifier()
        document = Path(work, 'index')
        document.write_bytes(raw)
        if tool == '/usr/bin/gpgv':
            args = ['--homedir', work, '--keyring', str(ring), '--status-fd', '1', str(proof), str(document)]
        else:
            args = ['--keyring', str(ring), '--signature-file', str(proof), str(document)]
        status = subprocess.run([tool, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                                env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'HOME': work})
    lines = status.stdout.splitlines()
    if tool == '/usr/bin/gpgv':
        valid = [line.split() for line in lines if line.startswith(b'[GNUPG:] VALIDSIG ')]
        lines = [row[-1] if len(row) >= 12 else b'' for row in valid]
    require(status.returncode == 0 and lines == [data['signer'].encode()], 'UPDATE_SIGNATURE_INVALID')
    parts = raw.decode('ascii').split(' ')
    require(len(parts) == 8 and re.fullmatch('[0-9]{10}', parts[6]), 'INVALID_UPDATE_INDEX')
    version, pin, start = parts[4], parts[5], int(parts[6])
    require(raw == index(data['origin'], data['channel'], flavor, version, pin, start), 'INDEX_SCOPE_MISMATCH')
    require(start <= time.time() < start + 86400, 'INDEX_EXPIRED_OR_FUTURE')
    return version, pin, start + 86400


def receive(data, name, limit):
    if 'inbox_uid' not in data:
        return download(data['origin'], name, limit)
    # Only three pre-created files. The sender cannot replace the directory,
    # write policy, select an executable or supply any path to the reader.
    slot = 'package.zip' if re.fullmatch('[0-9a-f]{64}\\.zip', name) else name
    require(slot == 'package.zip' or re.fullmatch(
        r'(public|site)-(canary|stable)\.txt(\.sig)?', slot), 'INVALID_SLOT')
    checked(INBOX.parent, directory=True)
    checked(INBOX, directory=True)
    try:
        fd = os.open(INBOX / slot, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            st = os.fstat(fd)
            require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == data['inbox_uid']
                    and stat.S_IMODE(st.st_mode) == 0o600 and 0 < st.st_size <= limit, 'INVALID_INBOX_FILE')
            raw = os.read(fd, limit + 1)
            require(len(raw) == st.st_size, 'INBOX_CHANGED')
            return raw
        finally:
            os.close(fd)
    except OSError:
        raise ValueError('INBOX_UNAVAILABLE') from None


def fetch(data, key, flavor):
    name = flavor + '-' + data['channel'] + '.txt'
    return verify(data, key, receive(data, name, 512), receive(data, name + '.sig', 8192), flavor)


def poll(guard):
    # Caller holds upgrade.lock for the whole cycle. Reconcile existing work first.
    if os.path.lexists(guard.journal):
        return guard.recover()
    require(not os.path.lexists(guard.pending), 'UPGRADE_PENDING')
    guard.system.check_writer()
    old = guard.active()
    require(old, 'INSTALLATION_REQUIRED')
    version, site = guard.inspect(old)
    data, key = trust()
    target, pin, expires = fetch(data, key, 'site' if site else 'public')
    if pin == old:
        require(version_tuple(target) == version, 'VERSION_MISMATCH')
        raw = None
    else:
        require(version_tuple(target) > version, 'DOWNGRADE_OR_REPACK')
        raw = receive(data, pin + '.zip', MAX_BYTES)
        files = decode(raw, pin)
        require(files['VERSION'] == target.encode() and ('host.pyz' in files) == site, 'ARTIFACT_MISMATCH')
        require(all(files[k] == (guard.tree(old) / k).read_bytes() for k in SUPERVISOR),
                'GUARD_MIGRATION_REQUIRED')
    require(trust() == (data, key) and time.time() < expires, 'UPDATE_TRUST_CHANGED')
    # Do not leave a replayable network request on disk. Only the switch journal
    # is durable, and it always means recover the previous generation at boot.
    if raw is not None:
        guard.candidate(raw, pin)
    task = dict(before=old, after=pin, config=guard.system.identity())
    return guard.run(approved=task, deadline=expires)
