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
  let unpublished = false;
  page.on('pageerror', err => errors.push(err.message));
  page.on('dialog', dialog => dialog.accept());
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: async text => { window.copied = text; } } });
  });
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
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
  await click('复制引导命令');
  assert.equal(await page.evaluate(() => window.copied), guides[0].command);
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
  const request_secret = randomBytes(32).toString('hex'), request_id = sha(request_secret);
  assert.equal(target('requests', { request_id }).status, 201);
  await click('刷新请求');
  await page.selectOption('#pairing-request', request_id);
  await page.fill('#label', 'Synthetic server');
  await click('签发短码');
  await page.locator('#short-code').waitFor();
  assert.equal(writes[0].profile, 'FULL_MANAGED_LOWER_NODE');
  assert.equal(writes[0].request_id, request_id);
  const short_code = await page.textContent('#short-code');
  assert.equal(short_code.length, 6);
  assert.equal(target('claim', { request_id, request_secret, short_code }).status, 200);
  assert.equal(target('claim', { request_id, request_secret, short_code }).data.ok, false);
  await click('刷新');
  await page.locator('#pair-progress').getByText(/已领取/).waitFor();
  await click('清除此材料');
  assert.equal(await page.textContent('#short-code'), '');
  await click('重发票据');
  assert.equal(target('requests', { request_id: sha('second') }).status, 201);
  await click('刷新请求');
  await page.selectOption('#pairing-request', sha('second'));
  await click('签发短码');
  await page.locator('#short-code').waitFor();
  assert.equal(writes[1].node_uid, Object.keys(state.nodes)[0]);
  assert.equal(Object.keys(state.nodes).length, 1);
  await click('清除此材料');
  const staleId = sha('stale');
  assert.equal(dispatch({
    method: 'POST', path: '/v1/managed-enrollment/requests', body: { request_id: staleId },
    managedBootstrapSha: sha('superseded bootstrap'),
  }, state).status, 201);
  await click('添加节点');
  await click('刷新请求');
  await page.selectOption('#pairing-request', staleId);
  await page.fill('#label', 'Stale');
  await click('签发短码');
  await page.getByText(/引导版本已变更/).waitFor();
  assert.equal(await page.evaluate(() => sessionStorage.getItem('ghostfleet:initial-ticket-attempt')), null);
  assert.equal(Object.keys(state.nodes).length, 1);
  await click('断开');
  await login(env.GHOSTFLEET_OPERATOR_TOKEN);
  unpublished = true;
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
