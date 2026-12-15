import assert from 'node:assert/strict';
import test from 'node:test';
import { createHash, randomBytes } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';
import { chromium } from 'playwright-core';
import { prepare } from '../src/control-plane/http.js';
import { dispatch } from '../src/control-plane/presence.js';

const panel = 'https://panel.example.invalid';
const sha = value => createHash('sha256').update(value).digest('hex');
const asset = 'synthetic bootstrap';
const script = 'synthetic client';
const env = {
  GHOSTFLEET_PANEL_ORIGIN: panel, GHOSTFLEET_NODE_ORIGIN: 'https://node.example.invalid',
  GHOSTFLEET_OPERATOR_TOKEN: randomBytes(32).toString('hex'),
  GHOSTFLEET_READ_TOKEN: randomBytes(32).toString('hex'),
  GHOSTFLEET_MANAGED_BOOTSTRAP_SHA256: sha(asset),
  GHOSTFLEET_ENROLLMENT_CLIENT_SHA256: sha(script),
  ASSETS: { fetch: request => new Response(request.url.endsWith('.py') ? script : asset) },
};
const launch = () => chromium.launch({ executablePath: process.env.CHROMIUM_PATH });

test('synthetic browser enrollment, original node reissue, failure and read-only paths', async t => {
  const browser = await launch();
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 }, serviceWorkers: 'block' });
  page.setDefaultTimeout(4000);
  const state = {}, errors = [], writes = [], guides = [];
  let unpublished = false, loseReceipt = false, pairReads = 0;
  page.on('pageerror', err => errors.push(err.message));
  page.on('dialog', dialog => dialog.accept());
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: async text => { window.copied = text; } } });
  });
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (url.pathname === '/v0/managed-enrollment-requests') pairReads++;
    if (url.origin !== panel) { errors.push(url.origin); return route.abort(); }
    if (!url.pathname.startsWith('/v0/')) {
      const file = url.pathname === '/' ? '/index.html' : url.pathname;
      return route.fulfill({ path: fileURLToPath(new URL('../console' + file, import.meta.url)) });
    }
    const { response, input } = await prepare(new Request(url, {
      method: request.method(), headers: request.headers(), body: request.postData(),
    }), unpublished ? { ...env, GHOSTFLEET_ENROLLMENT_CLIENT_SHA256: null } : env);
    if (response) {
      const json = await response.json();
      if (url.pathname.endsWith('-guide')) guides.push(json);
      return route.fulfill({ status: response.status, json });
    }
    if (input.method === 'POST') writes.push(input.body);
    const result = dispatch(input, state);
    if (loseReceipt && input.path === '/v0/enrollment-tickets') {
      loseReceipt = false;
      return route.abort();
    }
    return route.fulfill({ status: result.status, json: result.data });
  });
  const click = name => page.getByRole('button', { name, exact: true }).click();
  const login = async token => {
    await page.locator('#token').fill(token);
    await page.locator('#connect').click();
    await page.locator('#fleet-card').waitFor();
  };
  await page.goto(panel);
  await login(env.GHOSTFLEET_OPERATOR_TOKEN);
  await click('添加节点');
  await click('复制短命令');
  const entry = env.GHOSTFLEET_NODE_ORIGIN + '/enroll.sh';
  assert.equal(guides[0].entry_url, entry);
  assert.equal(await page.evaluate(() => window.copied), 'wget -O enroll.sh ' + entry + ' && sh enroll.sh');
  assert.equal(await page.locator('#pairing-request').isVisible(), false);
  assert.equal(await page.locator('#enrollment').textContent().then(text => text.includes(guides[0].command)), false);
  assert.equal(pairReads, 0);
  assert.equal(await page.locator('#create-ticket').isEnabled(), false);
  assert.equal(writes.length, 0);
  for (const width of [1440, 820, 390]) {
    await page.setViewportSize({ width, height: 960 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    if (process.env.GF_SCREENSHOT_DIR) await page.screenshot({ path: join(process.env.GF_SCREENSHOT_DIR, 'gf-enrollment-' + width + '.png'), fullPage: true });
  }
  function target(path, body) {
    return dispatch({ method: 'POST', path: '/v1/managed-enrollment/' + path, body, managedBootstrapSha: sha(asset) }, state);
  }
  await page.fill('#label', 'Synthetic server');
  const choice = key => page.locator('.gf-selection input[value="' + key + '"]');
  assert.match(await page.locator('.gf-selection').textContent(), /Linux 下位机/);
  assert.equal(await page.locator('.gf-selection input:enabled').count(), 2);
  for (const key of ['reporter','ssh','tailscale','auto_update']) {
    assert.equal(await choice(key).isEnabled(), false);
    assert.equal(await choice(key).isChecked(), true);
  }
  assert.equal(await choice('k3s_agent').isChecked(), false);
  await choice('k3s_agent').check();
  await choice('cloudflare').uncheck();
  await click('签发短码');
  await page.locator('#short-code').waitFor();
  assert.equal(writes[0].profile, 'FULL_MANAGED_LOWER_NODE');
  assert.equal(writes[0].mode, 'panel_first');
  assert.equal('request_id' in writes[0], false);
  assert.equal(pairReads, 0);
  assert.deepEqual(writes[0].selection, {
    identity: 'linux', components: ['reporter', 'ssh', 'tailscale', 'auto_update', 'k3s_agent'],
  });
  const short_code = await page.textContent('#short-code');
  assert.match(short_code, /^[A-Z0-9]{4}-[A-Z0-9]{6}$/);
  await click('改用 curl');
  await click('复制短命令');
  assert.equal(await page.evaluate(() => window.copied), 'curl -fsS ' + entry + ' -o enroll.sh && sh enroll.sh');
  assert.match(await page.textContent('#root-help'), /域名会自动带入/);
  const progress = page.locator('#pair-progress');
  await progress.getByText(/等待目标机领取/).waitFor();
  assert.equal((await progress.textContent()).includes(short_code), false);
  const claim = { short_code, bootstrap_sha256: guides[0].artifact.sha256 };
  const claimed = target('claim', claim);
  assert.equal(claimed.status, 200);
  assert.equal(target('claim', claim).data.ok, false);
  await click('刷新');
  await progress.getByText(/已领取/).waitFor();
  assert.equal(await page.textContent('#short-code'), '');
  const uid = claimed.data.node_uid;
  const heartbeat = dispatch({ method: 'POST', path: '/v1/nodes/' + uid + '/heartbeat',
    authorization: 'Bearer ' + claimed.data.reporting_token, body: {
      protocol: 'ghostfleet-heartbeat/v1', reporter_version: '1.2.3', boot_id: null,
      services: { ssh: 'active', cloudflared: 'not_found', tailscaled: 'failed' },
    },
  }, state);
  assert.equal(heartbeat.status, 200);
  await click('刷新进度');
  await progress.getByText(/已收到本次首报/).waitFor();
  assert.match(await progress.textContent(), /Tailscale失败/);
  assert.match(await progress.textContent(), /K3s Agent待配置/);
  assert.equal((await progress.textContent()).includes(claimed.data.reporting_token), false);
  for (const width of [1440, 820, 390]) {
    await page.setViewportSize({ width, height: 960 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    if (process.env.GF_SCREENSHOT_DIR) await page.screenshot({ path: join(process.env.GF_SCREENSHOT_DIR, 'gf-progress-' + width + '.png'), fullPage: true });
  }
  await click('关闭进度');
  await click('配置身份和组件');
  assert.equal(await choice('k3s_agent').isChecked(), true);
  await choice('k3s_agent').uncheck();
  assert.equal(await choice('k3s_agent').isChecked(), false);
  assert.equal(writes.length, 1);
  await click('保存配置');
  await progress.getByText(/已保存期望配置/).waitFor();
  assert.equal(writes[1].revision, 1);
  assert.equal(writes[1].selection.identity, 'linux');
  assert.equal(state.nodes[uid].managed_enrollment.revision, 2);
  assert.equal(Object.keys(state.managed_enrollment_tickets).length, 1);
  await click('关闭进度');
  await click('配置身份和组件');
  await choice('cloudflare').check();
  state.nodes[uid].managed_enrollment.revision++;
  await click('保存配置');
  await page.getByText(/节点配置已变化/).waitFor();
  assert.equal(state.nodes[uid].managed_enrollment.selection.identity, 'linux');
  await click('关闭');
  await click('重发票据');
  await click('复制引导命令');
  assert.equal(await page.evaluate(() => window.copied), guides[0].command);
  assert.equal(await page.locator('.gf-short').count(), 0);
  assert.equal(target('requests', { request_id: sha('second') }).status, 201);
  await click('刷新请求');
  await page.selectOption('#pairing-request', sha('second'));
  await click('签发短码');
  await page.locator('#short-code').waitFor();
  assert.equal(writes.at(-1).node_uid, Object.keys(state.nodes)[0]);
  assert.equal(writes.at(-1).request_id, sha('second'));
  assert.equal('mode' in writes.at(-1), false);
  assert.equal(writes.at(-1).selection.identity, 'linux');
  assert.equal(Object.keys(state.nodes).length, 1);
  await click('清除此材料');
  await progress.getByText(/等待目标机领取/).waitFor();
  assert.doesNotMatch(await progress.textContent(), /首报|1\.2\.3/);
  await click('关闭进度');
  const staleId = sha('stale');
  assert.equal(dispatch({
    method: 'POST', path: '/v1/managed-enrollment/requests', body: { request_id: staleId },
    managedBootstrapSha: sha('superseded bootstrap'),
  }, state).status, 201);
  await click('添加节点');
  await click('高级方式 · 先在目标机配对');
  await click('刷新请求');
  await page.selectOption('#pairing-request', staleId);
  await page.fill('#label', 'Stale');
  await click('签发短码');
  await page.getByText(/引导版本已变更/).waitFor();
  assert.equal(await page.evaluate(() => sessionStorage.getItem('ghostfleet:initial-ticket-attempt')), null);
  assert.equal(Object.keys(state.nodes).length, 1);
  await click('断开');
  await login(env.GHOSTFLEET_OPERATOR_TOKEN);
  // Lose a committed response, reload and explicitly reconcile the exact body.
  await click('添加节点');
  await page.fill('#label', 'Recoverable');
  loseReceipt = true;
  await click('签发短码');
  await page.getByText(/上次签发结果未确认/).waitFor();
  const lost = writes.at(-1), countBeforeRecovery = writes.length;
  await page.reload();
  await login(env.GHOSTFLEET_OPERATOR_TOKEN);
  assert.equal(writes.length, countBeforeRecovery);
  await click('核对票据');
  await progress.getByText(/等待目标机领取/).waitFor();
  assert.deepEqual(writes.at(-1), lost);
  assert.equal(lost.mode, 'panel_first');
  assert.equal('request_id' in lost, false);
  assert.equal(lost.selection.identity, 'linux');
  assert.equal(Object.keys(state.nodes).length, 2);
  assert.equal(await page.textContent('#short-code'), '');
  const pendingNode = Object.values(state.nodes).find(node => node.label === 'Recoverable');
  const replacementId = sha('replacement');
  assert.equal(target('requests', { request_id: replacementId }).status, 201);
  assert.equal(dispatch({
    method: 'POST', access: 'operator', path: '/v0/enrollment-tickets', managedBootstrapSha: sha(asset),
    body: { profile: lost.profile, request_id: replacementId, attempt_id: crypto.randomUUID(), node_uid: pendingNode.node_uid },
  }, state).status, 201);
  await click('刷新进度');
  await progress.getByText(/本次票据已被替换/).waitFor();
  await click('关闭进度');
  // A previously claimed node without a selection can be edited even without a published client.
  unpublished = true;
  const legacySecret = randomBytes(32).toString('hex'), legacyId = sha(legacySecret);
  assert.equal(target('requests', { request_id: legacyId }).status, 201);
  const legacy = dispatch({
    method: 'POST', access: 'operator', path: '/v0/enrollment-tickets', managedBootstrapSha: sha(asset),
    body: { profile: lost.profile, request_id: legacyId, attempt_id: crypto.randomUUID(), label: 'Legacy' },
  }, state);
  assert.equal(target('claim', { request_id: legacyId, request_secret: legacySecret, short_code: legacy.data.short_code }).status, 200);
  const oldTicket = state.managed_enrollment_tickets[legacy.data.ticket.ticket_id];
  oldTicket.selection = {identity:'cloud',components:['reporter','ssh','tailscale']};
  const replayOld = attempt_id => dispatch({
    method:'POST', access:'operator', path:'/v0/enrollment-tickets', managedBootstrapSha:sha(asset),
    body:{profile:lost.profile, request_id:legacyId, label:'Legacy', attempt_id, selection:oldTicket.selection},
  }, state);
  assert.equal(replayOld(oldTicket.attempt_id).data.short_code, null);
  assert.equal(replayOld(crypto.randomUUID()).data.error, 'INVALID_SELECTION');
  const tickets = Object.keys(state.managed_enrollment_tickets).length;
  await click('刷新');
  await page.getByRole('row').filter({ hasText: 'Legacy' }).getByRole('button', { name: '配置身份和组件' }).click();
  await click('保存配置');
  await progress.getByText(/已保存期望配置/).waitFor();
  assert.equal(writes.at(-1).revision, 0);
  assert.equal(Object.keys(state.managed_enrollment_tickets).length, tickets);
  await click('关闭进度');
  const previous = state.nodes[legacy.data.ticket.node_uid].managed_enrollment;
  previous.selection = {identity: 'compute', components: ['reporter', 'ssh', 'tailscale', 'k3s_agent']};
  await click('刷新');
  await page.getByRole('row').filter({hasText: 'Legacy'}).getByRole('button', {name: '配置身份和组件'}).click();
  assert.equal(previous.selection.identity, 'compute');
  assert.equal(await choice('auto_update').isChecked(), true);
  assert.equal(await choice('cloudflare').isChecked(), false);
  assert.equal(await choice('k3s_agent').isChecked(), true);
  await click('保存配置');
  await progress.getByText(/已保存期望配置/).waitFor();
  assert.deepEqual(writes.at(-1).selection, {
    identity: 'linux', components: ['reporter','ssh','tailscale','auto_update','k3s_agent'],
  });
  await click('关闭进度');
  await page.selectOption('#language', 'en');
  await click('Add node');
  await page.getByText(/Guide unpublished/).waitFor();
  await click('Heartbeat only');
  assert.equal(await page.locator('#create-ticket').isEnabled(), false);
  await click('Disconnect');
  const count = guides.length;
  await login(env.GHOSTFLEET_READ_TOKEN);
  assert.equal(await page.locator('#enroll-form').isVisible(), false);
  assert.equal(await page.getByRole('button', { name: 'Add node' }).count(), 0);
  assert.equal(guides.length, count);
  assert.deepEqual(errors, []);
});
