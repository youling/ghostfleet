"""Signed release policy, failure handling and exact artifact readback."""
from hashlib import sha256
import json
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'linux'))
try:
    import build
    import assets
    import feed
    import publish
finally:
    sys.path.pop(0)


class Feed(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = dict(origin='https://updates.example.invalid', channel='canary', signer='A'*40,
                         keyring_sha256=sha256(b'ring').hexdigest())

    def test_strict_local_policy(self):
        self.assertEqual(feed.policy(json.dumps(self.data).encode()), self.data)
        for field, value in [('origin', 'http://updates.example.invalid'), ('origin', self.data['origin']+'/'),
                             ('channel', 'latest'), ('signer', ''), ('keyring_sha256', None), ('other', '')]:
            with self.assertRaises(ValueError):
                feed.policy(json.dumps({**self.data, field:value}).encode())
        with self.assertRaisesRegex(ValueError, 'DUPLICATE'):
            feed.policy(b'{"channel":"stable","channel":"canary"}')

    def test_download_failure_does_not_redirect_or_leak(self):
        with self.assertRaisesRegex(ValueError, 'UPDATE_REDIRECT_REFUSED'):
            feed.NoRedirect().redirect_request()
        with patch.object(feed.urllib.request.OpenerDirector, 'open', side_effect=OSError('private')) as get:
            with self.assertRaisesRegex(ValueError, '^UPDATE_UNAVAILABLE$'):
                feed.download(self.data['origin'], 'public-canary.txt', 512)
            self.assertEqual(get.call_args.args[0].header_items(), [('User-agent', 'GhostFleet-Reporter/1')])

    def test_inbox_is_an_explicit_local_policy(self):
        for uid in [False, 0, -1, '1001', None, 2**32-1]:
            with self.assertRaisesRegex(ValueError, 'BAD_INBOX_UID'):
                feed.policy(json.dumps(dict(self.data, inbox_uid=uid)).encode())
        config = dict(self.data, inbox_uid=1001)
        self.assertEqual(feed.policy(json.dumps(config).encode()), config)

    @unittest.skipUnless(hasattr(feed.os, 'O_NOFOLLOW'), 'POSIX inbox')
    def test_untrusted_delivery_cannot_redirect_or_fall_back(self):
        os = feed.os
        data = dict(self.data, inbox_uid=os.getuid())
        inbox = self.root/'inbox'
        inbox.mkdir(mode=0o755)
        slot = inbox/'package.zip'
        pin = 'a'*64+'.zip'
        with patch.object(feed, 'INBOX', inbox), patch.object(feed, 'download') as net:
            for leaf in (pin, '../file'):
                with self.assertRaises(ValueError):
                    feed.receive(data, leaf, 4)
            slot.write_bytes(b'test')
            slot.chmod(0o600)
            self.assertEqual(feed.receive(data, pin, 4), b'test')
            with self.assertRaisesRegex(ValueError, 'INVALID_INBOX_FILE'):
                feed.receive(dict(data, inbox_uid=os.getuid()+1), pin, 4)
            with self.assertRaisesRegex(ValueError, 'INVALID_INBOX_FILE'):
                feed.receive(data, pin, 3)
            inbox.chmod(0o777)
            with self.assertRaisesRegex(ValueError, 'UNSAFE_DIRECTORY'):
                feed.receive(data, pin, 4)
            inbox.chmod(0o755)
            slot.chmod(0o644)
            with self.assertRaisesRegex(ValueError, 'INVALID_INBOX_FILE'):
                feed.receive(data, pin, 4)
            slot.unlink()
            slot.symlink_to(self.root)
            with self.assertRaisesRegex(ValueError, 'INBOX_UNAVAILABLE'):
                feed.receive(data, pin, 4)
            slot.unlink()
            os.mkfifo(slot)
            with self.assertRaisesRegex(ValueError, 'INVALID_INBOX_FILE'):
                feed.receive(data, pin, 4)
            net.assert_not_called()

    def test_trust_requires_local_approval(self):
        with patch.object(feed, 'POLICY', self.root/'policy'), patch.object(feed, 'RING', self.root/'ring'):
            with self.assertRaisesRegex(ValueError, 'UPDATE_TRUST_PENDING'):
                feed.trust()

    def test_rejection_never_changes_verifier(self):
        with patch.object(feed, 'verifier', return_value='/usr/bin/gpgv'), \
                patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, b'')) as run:
            with self.assertRaisesRegex(ValueError, 'UPDATE_SIGNATURE_INVALID'):
                feed.verify(self.data, b'ring', b'index', b'invalid', 'site')
            run.assert_called_once()

    @unittest.skipUnless(Path('/usr/bin/sqv').exists() and Path('/usr/bin/gpg').exists(), 'requires sqv')
    def test_native_sqv(self):
        with patch.object(feed, 'verifier', return_value='/usr/bin/sqv'):
            self.check_signer()

    @unittest.skipUnless(all(Path('/usr/bin', tool).exists() for tool in ('gpg', 'gpgv', 'gpgconf')),
                         'requires native GPG')
    def test_signer_release_boundary(self):
        self.check_signer()

    def check_signer(self):
        home = self.root/'home'
        home.mkdir(mode=0o700)
        env = dict(PATH='/usr/bin:/bin', GNUPGHOME=str(home), LC_ALL='C')
        self.addCleanup(subprocess.run, ['/usr/bin/gpgconf', '--kill', 'gpg-agent'], env=env, capture_output=True)
        def gpg(*args, data=b''):
            return subprocess.run(['/usr/bin/gpg', '--batch', *args], check=True, input=data,
                                  capture_output=True, env=env, timeout=20).stdout
        gpg('--pinentry-mode', 'loopback', '--passphrase', '', '--quick-gen-key',
            'Fixture <release@example.invalid>', 'ed25519', 'sign', '1d')
        signer = next(l.split(':')[9] for l in gpg('--with-colons', '--list-keys').decode().splitlines()
                      if l.startswith('fpr:'))
        key = gpg('--export')
        data = dict(self.data, signer=signer, keyring_sha256=sha256(key).hexdigest())
        payload = build.package('1.2.3', b'fixture')
        pin = sha256(payload).hexdigest()
        ring, policy, source = (self.root/n for n in ('ring.gpg', 'policy.json', 'source.zip'))
        ring.write_bytes(key)
        policy.write_bytes(json.dumps(data).encode())
        source.write_bytes(payload)
        out = self.root/'release'
        args = (source, '1.2.3', pin, 'site', policy, ring, out)
        with patch.dict(feed.os.environ, env):
            self.assertEqual(publish.release('sign', *args)[0], 'SIGNED_NOT_PUBLISHED')
        raw = (out/'site-canary.txt').read_bytes()
        sig = (out/'site-canary.txt.sig').read_bytes()
        inbox = self.root/'inbox'
        inbox.mkdir(mode=0o755)
        with patch.object(feed, 'INBOX', inbox), patch.object(feed, 'download') as net:
            settings = dict(data, inbox_uid=feed.os.getuid())
            for name in ['site-canary.txt', 'site-canary.txt.sig', 'package.zip']:
                leaf = inbox/name
                leaf.write_bytes((out/(pin+'.zip' if name == 'package.zip' else name)).read_bytes())
                leaf.chmod(0o600)
            self.assertEqual(feed.fetch(settings, key, 'site')[:2], ('1.2.3', pin))
            self.assertEqual(feed.receive(settings, pin+'.zip', feed.MAX_BYTES), payload)
            (inbox/'site-canary.txt.sig').write_bytes(b'incomplete')
            with self.assertRaisesRegex(ValueError, 'UPDATE_SIGNATURE_INVALID'):
                feed.fetch(settings, key, 'site')
            net.assert_not_called()
        with patch.object(feed, 'download', side_effect=lambda origin,name,limit: (out/name).read_bytes()):
            self.assertEqual(publish.release('readback', *args)[0], 'READBACK_OK')
            (out/(pin+'.zip')).write_bytes(b'other')
            with self.assertRaisesRegex(ValueError, 'PUBLISHED_ARTIFACT_MISMATCH'):
                publish.release('readback', *args)
        for settings, flavor, signature in [(dict(data, signer='A'*40), 'site', sig),
                                             (dict(data, channel='stable'), 'site', sig),
                                             (dict(data, origin='https://other.example.invalid'), 'site', sig),
                                             (data, 'public', sig), (data, 'site', b'invalid')]:
            with self.assertRaises(ValueError):
                feed.verify(settings, key, raw, signature, flavor)
        with patch.object(time, 'time', return_value=int(raw.split()[-1])):
            with self.assertRaisesRegex(ValueError, 'EXPIRED'):
                feed.verify(data, key, raw, sig, 'site')
        with self.assertRaisesRegex(ValueError, 'KEYRING_DRIFT'):
            feed.verify(data, b'other', raw, sig, 'site')
        with self.assertRaisesRegex(ValueError, 'ARTIFACT_MISMATCH'):
            publish.release('sign', source, '1.2.3', pin, 'public', policy, ring, out)
        payload = build.package('1.2.3')
        pin = sha256(payload).hexdigest()
        source.write_bytes(payload)
        out = self.root/'public'
        with patch.dict(feed.os.environ, env):
            publish.release('sign', source, '1.2.3', pin, 'public', policy, ring, out)
        (out/'unrelated').write_bytes(b'ignore')
        args = (data['origin'], 'canary', out, policy, ring)
        verified = assets.assets(*args, pin)
        self.assertEqual(set(verified), {'public-canary.txt', 'public-canary.txt.sig', pin+'.zip'})
        with self.assertRaisesRegex(ValueError, 'WRONG_PACKAGE'):
            assets.assets(*args, 'b'*64)
        if shutil.which('node'):
            self.check_builder(data, out, policy, ring, pin, verified)

    def check_builder(self, data, out, policy, ring, pin, verified):
        repo = self.root/'repo'
        base = Path(__file__).resolve().parents[1]
        for folder in ('linux', 'scripts', 'console'):
            shutil.copytree(base/folder, repo/folder)
        shutil.copyfile(base/'wrangler.jsonc', repo/'wrangler.jsonc')
        config, output = self.root/'deployment.json', self.root/'built.json'
        config.write_text(json.dumps(dict(name='fixture',
            durable_objects={'bindings':[dict(name='GHOSTFLEET_STATE',class_name='GhostFleetState')]},
            vars=dict(GHOSTFLEET_NODE_ORIGIN=data['origin'], GHOSTFLEET_PANEL_ORIGIN='https://panel.example.invalid'))))
        env = dict(feed.os.environ, GHOSTFLEET_LINUX_CANARY_DIRECTORY=str(out),
                   GHOSTFLEET_LINUX_CANARY_POLICY=str(policy), GHOSTFLEET_LINUX_CANARY_KEYRING=str(ring),
                   GHOSTFLEET_LINUX_CANARY_SHA256=pin)
        cmd = ['node', str(repo/'scripts/build-presence.mjs'), '--deployment-config', str(config),
               '--output-config', str(output)]
        result = subprocess.run(cmd, env=env, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        deployment = json.loads(output.read_bytes())
        self.assertEqual(deployment['vars']['GHOSTFLEET_LINUX_CANARY'], pin)
        files = self.root/deployment['assets']['directory']/'bootstrap/linux'
        self.assertEqual({p.name:p.read_bytes() for p in files.iterdir()}, verified)
        (out/'public-canary.txt.sig').write_bytes(b'broken')
        result = subprocess.run(cmd, env=env, capture_output=True, timeout=30)
        self.assertIn(b'LINUX_FEED_NOT_VERIFIED', result.stderr)
