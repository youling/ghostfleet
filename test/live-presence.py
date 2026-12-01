#!/usr/bin/env python3
"""Real local Worker/DO + reporter tests; optional temporary user-systemd units.
Requires npm ci and npm run build. Never deploys or changes SSH/providers.
"""
import argparse
import concurrent.futures
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid


class DirectDownload(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def assert_reporter_ok(result):
    # Emit only fixed reporter diagnostic codes, never raw output or credentials.
    codes = re.findall(r'^GF_ERROR ([A-Z0-9_]+)', result.stderr, re.MULTILINE)
    stdout_ok = result.stdout.strip() == 'GF_HEARTBEAT_OK'
    assert result.returncode == 0 and stdout_ok, (
        'REPORTER_FAILED exit=' + str(result.returncode) +
        ' stdout_match=' + str(stdout_ok) + ' codes=' + ','.join(codes))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--with-user-systemd', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    node = shutil.which('node')
    if not node or not (root / 'dist/wrangler.json').is_file():
        raise RuntimeError('Run npm ci and npm run build first with Node 22+')
    if args.with_user_systemd:
        check = subprocess.run(['systemctl', '--user', 'show-environment'], capture_output=True)
        if check.returncode: raise RuntimeError('User systemd manager required; test was not run')
    with tempfile.TemporaryDirectory(prefix='ghostfleet-presence-test-') as temporary:
        run = Path(temporary)
        (run / 'home').mkdir()
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]
        origin = 'http://127.0.0.1:' + str(port)
        operator = 'synthetic-operator-' + uuid.uuid4().hex
        reader = 'synthetic-reader-' + uuid.uuid4().hex
        config = json.loads((root / 'dist/wrangler.json').read_text())
        manifest = json.loads((root / 'dist/installer.json').read_text())
        entrypoint = json.dumps(str((root / 'dist' / config['main']).resolve()))
        fixture = run / 'local-entry.mjs'
        fixture.write_text(f'import worker from {entrypoint};\nexport * from {entrypoint};\n' + '''
export default { async fetch(request, env, ctx) {
    if (new URL(request.url).pathname === '/__test/panel-readback' && request.method === 'POST') {
        const body = await request.json();
        return Response.json(await ctx.exports.ManagedPanelDecisionReader.readManagedEnrollment(body.uid, body.ticket));
    }
    return worker.fetch(request, env, ctx);
}};
''')
        config['main'] = str(fixture)
        config['compatibility_flags'].append('enable_ctx_exports')
        assets = run / 'assets'
        shutil.copytree(root / 'dist' / config['assets']['directory'], assets)
        config['assets']['directory'] = str(assets)
        managed_pin = config['vars'].get('GHOSTFLEET_MANAGED_BOOTSTRAP_SHA256')
        if managed_pin:
            managed_fixture = (assets / 'bootstrap' / (managed_pin + '.managed.sh')).read_bytes()
            assert managed_pin == manifest['managed_bootstrap_sha256'] == sha256(managed_fixture).hexdigest()
            assert len(managed_fixture) == manifest['managed_bootstrap_bytes']
        else:
            managed_fixture = b'#!/bin/sh\n# Synthetic fixture. Never executed.\nexit 1\n'
            managed_pin = sha256(managed_fixture).hexdigest()
            (assets / 'bootstrap' / (managed_pin + '.managed.sh')).write_bytes(managed_fixture)
        managed_path = '/bootstrap/' + managed_pin + '.managed.sh'
        config['vars'].update(GHOSTFLEET_PANEL_ORIGIN=origin, GHOSTFLEET_NODE_ORIGIN=origin,
                              GHOSTFLEET_OPERATOR_TOKEN=operator, GHOSTFLEET_READ_TOKEN=reader,
                              GHOSTFLEET_MANAGED_BOOTSTRAP_SHA256=managed_pin, NEXTGEN_LOCAL_TEST='1',
                              GHOSTFLEET_PANEL_FIRST_ENROLLMENT='1')
        config_path = run / 'wrangler.json'
        config_path.write_text(json.dumps(config)); config_path.chmod(0o600)
        # No provider/account credential environment or native owner config.
        env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': str(run / 'home'),
               'XDG_CONFIG_HOME': str(run / 'home/config'), 'CI': 'true', 'WRANGLER_SEND_METRICS': 'false'}
        log = (run / 'runtime.log').open('w')
        process = None
        timer = service = None
        passed = []

        def api(path, body=None, token=operator):
            request = urllib.request.Request(origin + path,
                data=None if body is None else json.dumps(body).encode(),
                headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
            try:
                with urllib.request.urlopen(request, timeout=12) as response:
                    return response.status, json.loads(response.read())
            except urllib.error.HTTPError as error:
                return error.code, json.loads(error.read())

        def start():
            nonlocal process
            process = subprocess.Popen([node, str(root / 'node_modules/wrangler/bin/wrangler.js'),
                'dev', '--local', '--config', str(config_path), '--ip', '127.0.0.1',
                '--port', str(port), '--inspector-port', '0', '--persist-to', str(run / 'state')],
                cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            for _ in range(120):
                if process.poll() is not None: raise RuntimeError('LOCAL_WORKER_EXITED')
                try:
                    if api('/v0/access')[0] == 200: return
                except Exception: pass
                time.sleep(.5)
            raise RuntimeError('LOCAL_WORKER_START_TIMEOUT')

        def stop():
            nonlocal process
            if process is None: return
            group = process.pid
            try: os.killpg(group, signal.SIGTERM)
            except ProcessLookupError: pass
            try: process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(group, signal.SIGKILL); process.wait(timeout=5)
            try: os.killpg(group, signal.SIGKILL)
            except ProcessLookupError: pass
            process = None
            for _ in range(20):
                with socket.socket() as s:
                    s.settimeout(.2)
                    if s.connect_ex(('127.0.0.1', port)) != 0: return
                time.sleep(.1)
            raise RuntimeError('OWNED_TEST_PORT_DID_NOT_CLOSE')

        def check(name):
            passed.append(name); print('PASS ' + name, flush=True)

        def ctl(*values):
            return subprocess.run(['systemctl', '--user', *values], capture_output=True, text=True, timeout=10)

        def journal():
            return subprocess.run(['journalctl', '--user', '-u', service, '--no-pager', '-o', 'cat'],
                capture_output=True, text=True, timeout=10).stdout

        def current(uid):
            status, data = api('/v0/nodes', token=reader)
            assert status == 200
            return next(n for n in data['nodes'] if n['node_uid'] == uid)

        try:
            start(); check('real_workerd_DO_started')
            access_status, access = api('/v0/access')
            assert access_status == 200
            installer = access['installer']
            direct = urllib.request.build_opener(DirectDownload())
            for advertised, pin, size, extension in (
                (installer, manifest['sha256'], manifest['bytes'], '.py'),
                (installer['bootstrap'], manifest['bootstrap_sha256'], manifest['bootstrap_bytes'], '.sh'),
            ):
                url = origin + '/bootstrap/' + pin + extension
                assert advertised['url'] == url and advertised['sha256'] == pin
                with direct.open(url, timeout=12) as downloaded:
                    body = downloaded.read(size + 1)
                    assert downloaded.status == 200 and downloaded.geturl() == url and len(body) == size
                    assert sha256(body).hexdigest() == pin
            check('advertised_installer_and_bootstrap_serve_exact_build_bytes')
            discovery_status, discovery = api('/.well-known/ghostfleet-enrollment', token='')
            assert discovery_status == 200 and discovery['artifact'] == {'url': origin + managed_path, 'sha256': managed_pin}
            with direct.open(origin + managed_path, timeout=12) as download:
                assert download.status == 200 and download.read() == managed_fixture
            assert access['managed_bootstrap'] == discovery['artifact'], 'PANEL_ASSET_VERIFICATION_FAILED'
            secret = uuid.uuid4().hex + uuid.uuid4().hex
            request_id = sha256(secret.encode()).hexdigest()
            assert api('/v1/managed-enrollment/requests', {'request_id': request_id}, token='')[0] == 201
            issue_path = '/v0/enrollment-tickets'
            choice = {'label': 'synthetic-managed-live', 'profile': 'FULL_MANAGED_LOWER_NODE',
                'attempt_id': str(uuid.uuid4()), 'request_id': request_id}
            status, pending = api('/v0/managed-enrollment-requests')
            assert status == 200 and len(pending['requests']) == 1 and pending['requests'][0]['request_id'] == request_id
            assert api(issue_path, choice, token=reader)[0] == 403
            status, managed = api(issue_path, choice)
            assert status == 201 and len(managed['short_code']) == 6, 'MANAGED_ISSUE_' + str(status) + '_' + managed.get('error', '')
            assert api(issue_path, choice)[1]['short_code'] is None
            old_claim = '/v1/enrollment-tickets/' + managed['ticket']['ticket_id'] + '/claim'
            readback = {'uid': managed['ticket']['node_uid'], 'ticket': managed['ticket']['ticket_id']}
            assert api('/__test/panel-readback', readback, token='')[1]['ok'] is False
            assert api(old_claim, {'short_code': managed['short_code']}, token='')[0] == 404
            claim_body = {'short_code': managed['short_code'].lower(), 'request_id': request_id, 'request_secret': secret}
            status, receipt = api('/v1/managed-enrollment/claim', claim_body, token='')
            assert status == 200 and set(receipt) == {'ok', 'node_uid', 'profile', 'reporting_token'}
            assert receipt['node_uid'] == managed['ticket']['node_uid']
            assert api('/v1/managed-enrollment/claim', claim_body, token='')[0] == 409
            check('managed_domain_pairing_and_operator_code')
            rpc = api('/__test/panel-readback', readback, token='')[1]
            decision = rpc['decision']
            assert rpc['ok'] and decision['node_uid'] == readback['uid'] and decision['panel_ticket_id'] == readback['ticket']
            assert rpc['owner_decision_digest'] == 'sha256:' + sha256(json.dumps(decision, separators=(',', ':')).encode()).hexdigest()
            assert receipt['reporting_token'] not in json.dumps(rpc)
            check('named_panel_decision_rpc_reads_only_consumed_receipt')
            attempt = {'label': 'synthetic-live-fixture', 'attempt_id': str(uuid.uuid4())}
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                issues = list(pool.map(lambda _: api('/v0/enrollment-tickets', attempt), range(12)))
            assert sum(s == 201 for s, _ in issues) == 1
            assert sum(s == 200 for s, _ in issues) == 11
            delivery = next(p for s, p in issues if s == 201)
            assert all(p['ticket'] == delivery['ticket'] and p['short_code'] is None for s, p in issues if s == 200)
            listed = api('/v0/nodes', token=reader)[1]['nodes']
            assert {node['node_uid'] for node in listed} == {delivery['ticket']['node_uid'], receipt['node_uid']}
            check('real_DO_12_issue_retries_same_uid_no_code_replay')
            path = '/v1/enrollment-tickets/' + delivery['ticket']['ticket_id'] + '/claim'
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                claims = list(pool.map(lambda _: api(path, {'short_code': delivery['short_code']}, token=''), range(12)))
            assert sum(s == 200 for s, _ in claims) == 1
            assert sum(s == 409 for s, _ in claims) == 11
            claimed = next(p for s, p in claims if s == 200)
            uid, token = claimed['node_uid'], claimed['reporting_token']
            check('real_DO_12_concurrent_claims_exactly_one')
            assert api('/v0/enrollment-tickets', {'label': 'denied'}, token=reader)[0] == 403
            check('read_role_mutation_denied')
            credential = run / 'presence.json'
            absent_unit = 'ghostfleet-synthetic-absent-' + uuid.uuid4().hex + '.service'
            credential.write_text(json.dumps({'origin': origin, 'node_uid': uid, 'reporting_token': token,
                'units': {'ssh': 'ssh.service', 'cloudflared': absent_unit, 'tailscaled': 'tailscaled.service'}}))
            credential.chmod(0o600)
            # A missing system manager (for example in WSL) cannot attest that a unit is absent.
            expected_unit_state = 'unknown'
            try:
                observed = subprocess.run(['/usr/bin/systemctl', '--system', 'show', '--property=LoadState', '--', absent_unit],
                    capture_output=True, text=True, timeout=5)
                if 'LoadState=not-found' in observed.stdout.splitlines():
                    expected_unit_state = 'not_found'
            except (OSError, subprocess.TimeoutExpired):
                pass
            python = shutil.which('python3')
            command = [python, '-I', str(root / 'scripts/heartbeat.py'), 'report', '--config', str(credential), '--allow-loopback-http']
            result = subprocess.run(command, capture_output=True, text=True, timeout=35)
            assert_reporter_ok(result)
            assert token not in result.stdout + result.stderr
            n = current(uid)
            assert n['presence'] == 'ONLINE' and n['lifecycle'] == 'PROVISIONAL'
            assert n['report']['services']['cloudflared'] == expected_unit_state
            check('actual_Python_reporter_HTTP_and_unit_state_' + expected_unit_state)
            stop(); start()
            assert current(uid)['presence'] == 'ONLINE'
            assert_reporter_ok(subprocess.run(command, capture_output=True, text=True, timeout=35))
            check('real_DO_persistence_after_runtime_restart')
            if args.with_user_systemd:
                name = 'ghostfleet-presence-test-' + uuid.uuid4().hex[:10]
                timer, service = name + '.timer', name + '.service'
                launch = ['systemd-run', '--user', '--unit=' + name, '--on-active=1s', '--on-unit-inactive=2s',
                    '--timer-property=AccuracySec=100ms', '--property=Type=oneshot',
                    '--property=LoadCredential=presence.json:' + str(credential),
                    '--property=StandardOutput=journal', '--property=StandardError=journal',
                    python, '-I', str(root / 'scripts/heartbeat.py'), 'report', '--allow-loopback-http']
                assert subprocess.run(launch, capture_output=True, timeout=15).returncode == 0
                first = current(uid)['last_seen_at']; time.sleep(5)
                second = current(uid)['last_seen_at']; assert second != first
                check('real_user_systemd_timer_oneshot_LoadCredential')
                stop(); time.sleep(5)
                # Result can temporarily reset to success while the next invocation
                # is starting. Assert the actual journal event, not that race.
                assert 'GF_ERROR NETWORK_OR_TLS_FAILURE' in journal()
                check('network_outage_report_failure')
                start()
                for _ in range(30):
                    if current(uid)['last_seen_at'] != second: break
                    time.sleep(.5)
                assert current(uid)['last_seen_at'] != second
                check('timer_recovers_after_network_return')
            assert api('/v0/nodes/' + uid + '/revoke', {})[0] == 200
            frozen = current(uid)['last_seen_at']
            result = subprocess.run(command, capture_output=True, text=True, timeout=35)
            assert result.returncode == 1 and 'HTTP_REJECT_401' in result.stderr
            if args.with_user_systemd: time.sleep(4)
            n = current(uid)
            assert n['presence'] == 'REVOKED' and n['last_seen_at'] == frozen
            check('revocation_rejects_report_no_last_seen_update')
            plan_path = '/v0/enrollment-plans'
            options = access['managed_plan']
            assert discovery['panel_first'] is True and options['mode'] == 'observe_existing'
            plan_body = {'label': 'synthetic-panel-first', 'profile': options['profile'], 'revision': options['revision'],
                         'attempt_id': str(uuid.uuid4()), 'components': ['tailscaled']}
            assert api(plan_path, plan_body, token=reader)[0] == 403
            status, issued = api(plan_path, plan_body)
            assert status == 201 and len(issued['short_code']) == options['short_code_length']
            assert api(plan_path, plan_body)[1]['short_code'] is None
            plan_uid = issued['ticket']['node_uid']
            secret = uuid.uuid4().hex + uuid.uuid4().hex
            pair = sha256(secret.encode()).hexdigest()
            proof = {'request_id': pair, 'request_secret': secret, 'short_code': issued['short_code']}
            ingress = '/v1/managed-enrollment/'
            confirm_path = plan_path + '/' + issued['ticket']['ticket_id'] + '/confirm'
            assert api(ingress + 'connect', proof, token='')[1]['state'] == 'AWAITING_CONFIRMATION'
            assert api(ingress + 'claim', proof, token='')[0] == 409
            confirmed = api(confirm_path, {'revision': options['revision'], 'request_fragment': pair[-12:]})
            assert confirmed[1]['plan']['state'] == 'BOUND'
            assert api(ingress + 'status', proof, token='')[1]['state'] == 'BOUND'
            status, joined = api(ingress + 'claim', proof, token='')
            assert status == 200 and joined['node_uid'] == plan_uid
            assert api(ingress + 'claim', proof, token='')[0] == 409
            before_report = api(plan_path)[1]['plans'][0]
            assert before_report['state'] == 'CONSUMED' and before_report['first_heartbeat_at'] is None
            credential.write_text(json.dumps({'origin': origin, 'node_uid': plan_uid,
                'reporting_token': joined['reporting_token'],
                'units': {'ssh': 'ssh.service', 'cloudflared': absent_unit, 'tailscaled': 'tailscaled.service'}}))
            assert_reporter_ok(subprocess.run(command, capture_output=True, text=True, timeout=35))
            plan = api(plan_path)[1]['plans'][0]
            assert plan['first_heartbeat_at'] and plan['node_uid'] == plan_uid and list(plan['observations']) == ['tailscaled']
            assert issued['short_code'] not in json.dumps(plan) and secret not in json.dumps(plan)
            check('panel_first_bind_claim_and_selected_component_heartbeat')
            if args.with_user_systemd:
                ctl('stop', timer, service)
                records = journal()
                assert 'GF_HEARTBEAT_OK' in records and 'HTTP_REJECT_401' in records
                assert token not in records and operator not in records
                check('journald_success_failure_no_secret')
            stop(); log.flush()
            assert 'Uncaught' not in (run / 'runtime.log').read_text()
            print('LIVE_PRESENCE_OK cases=' + str(len(passed)) + ' user_systemd=' + str(args.with_user_systemd).lower())
            print('NOT_PRODUCTION: no real domains, credentials, system-unit install, SSH or provider changes')
        finally:
            if timer: ctl('stop', timer)
            if service: ctl('stop', service); ctl('reset-failed', service)
            stop(); log.close()


if __name__ == '__main__':
    main()
