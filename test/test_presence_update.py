"""Isolated release transport and real filesystem. No network or systemd writes."""
import hashlib
import base64
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/heartbeat.py'
spec = importlib.util.spec_from_file_location('hb_update', SCRIPT)
hb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hb)
SOURCE = SCRIPT.read_text().encode()
ORIGIN = 'https://node.example.invalid'
DIGEST = hashlib.sha256(SOURCE).hexdigest()


class PresenceUpdates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        paths = {name: self.root / getattr(hb, name).relative_to('/')
                 for name in ('CONFIG', 'SCRIPT', 'MANIFEST', 'SERVICE', 'TIMER', 'UPDATE_SERVICE', 'UPDATE_TIMER')}
        self.enter(patch.multiple(hb, **paths))
        self.system = self.enter(patch.object(hb, 'systemctl'))
        cfg = dict(origin=ORIGIN, node_uid='node-' + str(uuid.uuid4()),
                   reporting_token='gf_hb_'+'a'*43, units=hb.DEFAULT_UNITS)
        self.cfg = json.dumps(cfg).encode()
        for p in paths.values():
            p.parent.mkdir(parents=True, exist_ok=True)
        hb.atomic_write(hb.CONFIG, self.cfg, 0o600)
        files = {hb.SCRIPT:SOURCE, hb.SERVICE:hb.SERVICE_TEXT.encode(), hb.TIMER:hb.TIMER_TEXT.encode()}
        for p, data in files.items():
            hb.atomic_write(p, data, 0o644)
        hb.atomic_write(hb.MANIFEST, json.dumps({'protocol':'ghostfleet-presence-install/v1',
            'files':{str(p):hashlib.sha256(data).hexdigest() for p,data in files.items()}}).encode(), 0o600)
        self.key = hb.CONFIG.with_name('presence-release.gpg')
        self.release = '1.2.0'
        self.payload = SOURCE.replace(hb.VERSION.encode(), self.release.encode())
        self.digest = hashlib.sha256(self.payload).hexdigest()

    def enter(self, context):
        result = context.start()
        self.addCleanup(context.stop)
        return result

    def test_release_gets_identify_reporter_without_credentials(self):
        with patch.object(hb.urllib.request.OpenerDirector, 'open') as fetch:
            response = fetch.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b'ok'
            for name in ('stable.txt', 'stable.txt.sig', DIGEST + '.py'):
                response.geturl.return_value = ORIGIN + '/bootstrap/' + name
                self.assertEqual(hb.release_bytes(ORIGIN, name, 10), b'ok')
                req = fetch.call_args.args[0]
                self.assertEqual(req.full_url, response.geturl.return_value)
                self.assertEqual(req.get_method(), 'GET')
                self.assertEqual(req.header_items(), [('User-agent', 'GhostFleet-Reporter/1')])
                self.assertIsNone(req.data)

    def test_release_error_identifies_step_without_response_text(self):
        for name, part in [('stable.txt', 'INDEX'), ('stable.txt.sig', 'SIGNATURE'), (DIGEST + '.py', 'ARTIFACT')]:
            for code in (403, 404, 503):
                error = hb.urllib.error.HTTPError(ORIGIN, code, 'private reason', {}, None)
                expected = (f'UPDATE_{part}_HTTP_{code}' if code != 503
                            else 'UPDATE_UNAVAILABLE_RETRY_NEXT_INTERVAL')
                with patch.object(hb.urllib.request.OpenerDirector, 'open', side_effect=error) as fetch:
                    with self.assertRaisesRegex(hb.ClientError, '^' + expected + '$'):
                        hb.release_bytes(ORIGIN, name, 10)
                    fetch.assert_called_once()
                self.assertTrue(error.closed)

    def test_missing_trust_cannot_activate_timer(self):
        with self.assertRaisesRegex(hb.ClientError, 'TRUST_NOT_PROVISIONED'):
            hb.update_units(True)
        self.system.assert_not_called()
        self.assertFalse(hb.UPDATE_TIMER.exists())

    def test_existing_timer_and_foreign_file(self):
        with patch.object(hb, 'release_keyring', return_value=self.key):
            hb.update_units(True)
            inode = hb.UPDATE_TIMER.stat().st_ino
            hb.update_units(True)
            self.assertEqual(inode, hb.UPDATE_TIMER.stat().st_ino)
            hb.UPDATE_SERVICE.write_bytes(b'other')
            with self.assertRaisesRegex(hb.ClientError, 'UPDATE_UNIT_DRIFT'):
                hb.update_units(True)
            self.assertEqual(hb.UPDATE_SERVICE.read_bytes(), b'other')

    def test_disabled_timer_stays_disabled_until_explicit_enable(self):
        with patch.object(hb, 'release_keyring', return_value=self.key):
            hb.update_units(True)
            self.system.reset_mock()
            self.system.side_effect = hb.ClientError('TIMER_DISABLED')
            hb.resume_updates()
            self.system.assert_called_once_with('is-enabled', '--quiet', hb.UPDATE_TIMER.name)
            self.system.side_effect = None
            hb.update_units(True)
            self.system.assert_any_call('enable', '--now', hb.UPDATE_TIMER.name)

    def test_independent_condition_restores_unloadable_reporter_before_network(self):
        with patch.object(hb, 'release_keyring', return_value=self.key):
            hb.update_units(True)
        self.assertIn(b'presence-recovery.py recover-interrupted', hb.UPDATE_SERVICE.read_bytes())
        rescue = hb.CONFIG.with_name('presence-recovery.py')
        self.assertEqual(rescue.read_bytes(), SOURCE)
        manifest = hb.MANIFEST.read_bytes()
        pending = dict(origin=ORIGIN, node_uid=json.loads(self.cfg)['node_uid'],
                       reporter=base64.b64encode(SOURCE).decode(),
                       manifest=base64.b64encode(manifest).decode())
        hb.atomic_write(hb.upgrade_journal(), json.dumps(pending).encode(), 0o600)
        hb.atomic_write(hb.SCRIPT, b'invalid syntax!', 0o755)
        hb.atomic_write(hb.MANIFEST, b'{}', 0o600)
        ns = {'__name__': 'rescue_fixture'}
        exec(compile(rescue.read_bytes(), 'rescue_fixture', 'exec'), ns)
        for name in ('SCRIPT', 'MANIFEST', 'SERVICE', 'TIMER', 'CONFIG', 'systemctl'):
            ns[name] = getattr(hb, name)
        ns['release_bytes'] = lambda *args: self.fail('network request during recovery')
        self.assertEqual(ns['recover_interrupted'](), 1)
        self.assertEqual(ns['recover_interrupted'](), 0)
        self.assertEqual(hb.SCRIPT.read_bytes(), SOURCE)
        self.assertEqual(hb.MANIFEST.read_bytes(), manifest)
        self.assertFalse(hb.upgrade_journal().exists())

    def test_disconnect_reconnect_then_noop(self):
        self.enter(patch.object(hb, 'release_keyring', return_value=self.key))
        self.enter(patch.object(hb, 'verified_release', side_effect=[
            hb.ClientError('UPDATE_UNAVAILABLE_RETRY_NEXT_INTERVAL'), (self.release,self.digest),
            (self.release,self.digest)]))
        download = self.enter(patch.object(hb, 'release_bytes', return_value=self.payload))
        with self.assertRaisesRegex(hb.ClientError,'RETRY_NEXT'):
            hb.check_update()
        self.system.assert_not_called()
        self.assertEqual(hb.SCRIPT.read_bytes(), SOURCE)
        hb.check_update()
        self.assertEqual(hb.SCRIPT.read_bytes(), self.payload)
        self.assertFalse(hb.upgrade_journal().exists())
        self.system.reset_mock()
        with patch.object(hb, 'VERSION', self.release):
            hb.check_update()
        self.system.assert_not_called()
        download.assert_called_once_with(ORIGIN, self.digest+'.py', 262144)
        self.assertEqual(self.cfg,hb.CONFIG.read_bytes())

    def test_downgrade_repack_mismatch_activation_failure(self):
        self.enter(patch.object(hb,'release_keyring',return_value=self.key))
        release = self.enter(patch.object(hb, 'verified_release'))
        self.enter(patch.object(hb,'release_bytes',return_value=self.payload))
        for version, digest in [('0.0.1',DIGEST),(hb.VERSION,self.digest),(self.release,DIGEST)]:
            release.return_value = version,digest
            with self.assertRaises(hb.ClientError):
                hb.check_update()
        self.system.assert_not_called()
        release.return_value = self.release,self.digest
        self.system.side_effect=[None,None,hb.ClientError('FAILED'),None]
        with self.assertRaisesRegex(hb.ClientError,'ROLLED_BACK'):
            hb.check_update()
        self.assertEqual(hb.SCRIPT.read_bytes(),SOURCE)
        self.assertEqual(self.cfg,hb.CONFIG.read_bytes())

    @unittest.skipUnless(shutil.which('gpg') and Path('/usr/bin/gpgv').exists(), 'requires GnuPG')
    def test_real_detached_signature_and_freshness(self):
        self.signed_cases()

    @unittest.skipUnless(shutil.which('gpg') and Path('/usr/bin/sqv').exists(), 'requires sqv and gpg')
    def test_real_sqv_signature_and_freshness(self):
        with patch.object(hb, 'release_verifier', return_value='/usr/bin/sqv'):
            self.signed_cases()

    def test_verifier_selection_and_no_retry_on_rejection(self):
        with patch.object(Path, 'is_file', autospec=True, side_effect=lambda p: p.name=='sqv'), \
                patch.object(hb.os, 'access', return_value=True):
            self.assertEqual(hb.release_verifier(), '/usr/bin/sqv')
        with patch.object(Path, 'is_file', return_value=False), self.assertRaisesRegex(hb.ClientError, 'VERIFIER_MISSING'):
            hb.release_verifier()
        with patch.object(hb, 'release_verifier', return_value='/usr/bin/gpgv'), \
                patch.object(hb, 'release_bytes', side_effect=[b'index',b'proof']), \
                patch.object(hb.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1)) as verify:
            with self.assertRaisesRegex(hb.ClientError, 'SIGNATURE_INVALID'):
                hb.verified_release(ORIGIN,self.key)
            verify.assert_called_once()
            self.assertEqual(verify.call_args.args[0][0], '/usr/bin/gpgv')

    def signed_cases(self):
        gpg = ['gpg','--homedir',str(self.root),'--batch','--pinentry-mode','loopback','--passphrase','']
        def run(*args, data=None):
            return subprocess.run(gpg+list(args), check=True, capture_output=True, input=data).stdout
        self.addCleanup(subprocess.run,['gpgconf','--homedir',str(self.root),'--kill','gpg-agent'],capture_output=True)
        run('--quick-gen-key','Synthetic Release <test@example.invalid>','ed25519','sign','1d')
        self.key.write_bytes(run('--export'))
        now = int(time.time())
        def doc(start,end):
            return f'ghostfleet-presence/v1 stable {hb.VERSION} {DIGEST} {start} {end}\n'.encode()
        raw=doc(now-60,now+60)
        if (shutil.which('node') and Path('/usr/bin/gpgv').exists()
                and Path('/usr/bin/gpg').exists() and (SCRIPT.parents[1]/'console/enrollment.js').exists()):
            signer = next(line.split(':')[9] for line in run('--with-colons','--list-keys').decode().splitlines()
                          if line.startswith('fpr:'))
            stage = self.root/'renewal'
            process = subprocess.run([sys.executable,'-IB',str(SCRIPT.with_name('release_presence.py')),
                'renew','--source',str(SCRIPT),'--version',hb.VERSION,'--sha256',DIGEST,
                '--directory',str(stage),'--keyring',str(self.key),'--signer',signer,
                '--keyring-sha256',hashlib.sha256(self.key.read_bytes()).hexdigest()],
                env=dict(os.environ,GNUPGHOME=str(self.root)),capture_output=True,timeout=30)
            self.assertEqual(process.returncode,0,process.stdout + process.stderr)
            self.assertEqual(json.loads(process.stdout)['status'],'SIGNED_NOT_PUBLISHED')
            pair = [(stage/name).read_bytes() for name in ('stable.txt','stable.txt.sig')]
            self.check_release_build(*pair)
            with patch.object(hb,'release_bytes',side_effect=pair):
                self.assertEqual(hb.verified_release(ORIGIN,hb.release_keyring()),(hb.VERSION,DIGEST))
        for record, tamper, error in [(raw,False,None),(raw,True,'SIGNATURE_INVALID'),
                (doc(now-300,now-100),False,'EXPIRED'),(doc(now,now+90000),False,'EXPIRED')]:
            sig=run('--detach-sign','--output','-',data=record)
            with patch.object(hb,'release_bytes',side_effect=[record+b'x' if tamper else record,sig]):
                if error:
                    with self.assertRaisesRegex(hb.ClientError,error):
                        hb.verified_release(ORIGIN,hb.release_keyring())
                else:
                    self.assertEqual(hb.verified_release(ORIGIN,hb.release_keyring()),(hb.VERSION,DIGEST))

    def check_release_build(self, raw, sig):
        repo=self.root/'fixture'
        for directory in ('scripts','console'):
            shutil.copytree(SCRIPT.parents[1]/directory,repo/directory)
        shutil.copyfile(SCRIPT.parents[1]/'wrangler.jsonc',repo/'wrangler.jsonc')
        index=self.root/'stable.txt'
        index.write_bytes(raw)
        index.with_suffix('.txt.sig').write_bytes(sig)
        deployment=self.root/'in.json'
        output=self.root/'out.json'
        deployment.write_text(json.dumps(dict(name='fixture',
            durable_objects={'bindings':[dict(name='GHOSTFLEET_STATE',class_name='GhostFleetState')]},
            vars=dict(GHOSTFLEET_NODE_ORIGIN=ORIGIN,GHOSTFLEET_PANEL_ORIGIN='https://panel.example.invalid'))))
        env=dict(os.environ,GHOSTFLEET_PRESENCE_INDEX=str(index),GHOSTFLEET_PRESENCE_KEYRING=str(self.key))
        def build():
            return subprocess.run(['node',str(repo/'scripts/build-presence.mjs'),'--deployment-config',
                str(deployment),'--output-config',str(output)],env=env,capture_output=True,timeout=20)
        result=build()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(output.read_bytes())['vars']['GHOSTFLEET_SIGNED_PRESENCE'],DIGEST)
        index.with_suffix('.txt.sig').write_bytes(b'bad')
        self.assertIn(b'RELEASE_SIGNATURE_INVALID',build().stderr)
