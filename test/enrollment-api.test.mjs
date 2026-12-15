import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createHash, randomBytes, randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createEnrollmentOperator } from '../api/operator.mjs';
import {parse} from 'yaml';
import SwaggerParser from '@apidevtools/swagger-parser';
import Ajv from 'ajv/dist/2020.js';
import formats from 'ajv-formats';
import worker, { GhostFleetState } from '../src/adapters/cloudflare/worker.js';

const api = await SwaggerParser.validate(parse(readFileSync('api/enrollment.openapi.yaml', 'utf8')), {resolve: {external: false}});
const ajv = formats(new Ajv({strict: false}));
const panel = 'https://panel.example.invalid', node = 'https://node.example.invalid';
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const secret = () => randomBytes(32).toString('hex');
const client = readFileSync('scripts/enroll-managed.py', 'utf8').replaceAll('\r\n', '\n');
const artifact = '#!/bin/sh\nexit 1\n';
const guidePath = '/v0/managed-enrollment-guide';

function fixture() {
  const assets = new Map([
    [node + '/bootstrap/' + digest(client) + '.enroll.py', client],
    [node + '/bootstrap/' + digest(artifact) + '.managed.sh', artifact],
  ]);
  const operator = secret(), reader = secret();
  const env = {
    GHOSTFLEET_OPERATOR_TOKEN: operator, GHOSTFLEET_READ_TOKEN: reader,
    GHOSTFLEET_PANEL_ORIGIN: panel, GHOSTFLEET_NODE_ORIGIN: node,
    GHOSTFLEET_MANAGED_BOOTSTRAP_SHA256: digest(artifact),
    GHOSTFLEET_ENROLLMENT_CLIENT_SHA256: digest(client),
    ASSETS: { fetch: async req => assets.has(req.url) ? new Response(assets.get(req.url)) : new Response(null, {status:404}) },
  };
  const store = new Map();
  const state = new GhostFleetState({storage: { transaction: fn => fn({
    get: key => structuredClone(store.get(key)), put: (key, data) => store.set(key, structuredClone(data)),
  }) }}, env);
  env.GHOSTFLEET_STATE = { idFromName: name => name, get: () => state };
  const send = (url, init) => worker.fetch(new Request(url, init), env);
  async function call(path, status, body, token = path.startsWith('/v0/') ? operator : null, uid) {
    const method = body ? 'post' : 'get';
    const op = api.paths[path][method];
    const origin = api.paths[path].servers ? node : panel;
    if (body) check(op.requestBody, body);
    const response = await send(origin + path.replace('{node_uid}', uid), {
      method, headers: { ...(token ? {authorization: 'Bearer ' + token} : {}), 'content-type': 'application/json' },
      body: JSON.stringify(body),
    });
    assert.equal(response.status, status, op.operationId);
    assert.equal(response.headers.get('cache-control'), 'no-store');
    const data = await response.json();
    check(op.responses[status] ?? op.responses.default, data);
    return data;
  }
  return {env, assets, send, call, store, reader, operator};
}
function check(container, data) {
  const schema = container.content['application/json'].schema;
  assert.ok(ajv.validate(schema, data), ajv.errorsText());
}

test('OpenAPI headless round trip through Worker, state transaction, replay and first report', async () => {
  const {call, send, operator, reader, store} = fixture();
  const guide = await call(guidePath, 200);
  assert.deepEqual(guide.selection_options.identities, ['linux']);
  assert.deepEqual(guide.selection_options.required, ['reporter','ssh','tailscale','auto_update']);
  assert.deepEqual(guide.selection_options.defaults, ['reporter','ssh','tailscale','cloudflare','auto_update']);
  assert.equal(store.size, 0);
  assert.ok(!guide.command.includes(operator));
  assert.ok([guide.client.url, guide.client.sha256, guide.artifact.sha256].every(x => guide.command.includes(x)));
  assert.equal(await (await send(guide.client.url)).text(), client);
  const discovery = await call('/.well-known/ghostfleet-enrollment', 200);
  assert.deepEqual(guide.artifact, discovery.artifact);
  const request_secret = secret(), request_id = digest(request_secret);
  const pairing = '/v1/managed-enrollment/requests', pending = '/v0/managed-enrollment-requests';
  await call(pairing, 409, {request_id, bootstrap_sha256: digest('previous')});
  const first = await call(pairing, 201, {request_id, bootstrap_sha256:guide.artifact.sha256});
  assert.deepEqual(await call(pairing, 200, {request_id}), first);
  assert.equal((await call(pending, 200)).requests[0].request_id, request_id);
  const issue = '/v0/enrollment-tickets';
  const selection = {identity:'linux', components:guide.selection_options.defaults};
  const intent = {label: 'example', profile: guide.profile, request_id, attempt_id: randomUUID(), selection};
  await call(issue, 403, intent, reader);
  const issued = await call(issue, 201, intent);
  const replay = await call(issue, 200, intent);
  assert.equal(replay.short_code, null);
  await call(issue, 409, {...intent, selection:{...selection, components:[...selection.components, 'k3s_agent']}});
  const edit = '/v0/nodes/{node_uid}/enrollment-selection', uid = issued.ticket.node_uid;
  await call(edit, 409, {revision:1,selection}, operator, uid);
  assert.deepEqual(issued.ticket, replay.ticket);
  assert.equal((await call(pending, 200)).requests.length, 0);
  await call(issue, 409, {...intent, attempt_id: randomUUID()});
  const claim = '/v1/managed-enrollment/claim';
  const proof = {request_id, request_secret, short_code:issued.short_code};
  await call(claim, 403, {...proof, request_secret:secret()});
  const receipt = await call(claim, 200, proof);
  assert.equal(receipt.node_uid, issued.ticket.node_uid);
  await call(claim, 409, proof);
  await call(guidePath, 401, undefined, receipt.reporting_token);
  const list = async () => (await call('/v0/nodes', 200, undefined, reader)).nodes[0];
  assert.equal((await list()).enrollment.ticket_state, 'CONSUMED');
  assert.equal((await list()).presence, 'PENDING');
  await call('/v1/nodes/{node_uid}/heartbeat', 200, {
    protocol:'ghostfleet-heartbeat/v1', reporter_version:'test', boot_id:null,
    services:{ ssh:'active', cloudflared:'not_found', tailscaled:'unknown' },
  }, receipt.reporting_token, receipt.node_uid);
  const current = await list();
  assert.equal(current.presence, 'ONLINE');
  assert.equal(current.lifecycle, 'PROVISIONAL');
  assert.equal(current.enrollment.ticket_id, issued.ticket.ticket_id);
  assert.equal(current.enrollment.claimed_at, current.registered_at);
  assert.deepEqual(current.enrollment.selection, selection);
  const update = {revision:1, selection:{identity:'linux', components:[...selection.components,'k3s_agent']}};
  await call(edit, 403, update, reader, uid);
  await call(edit, 401, update, receipt.reporting_token, uid);
  const updated = await call(edit, 200, update, operator, uid);
  assert.equal(updated.revision, 2);
  assert.deepEqual(await call(edit, 200, update, operator, uid), updated);
  await call(edit, 409, {revision:1,selection}, operator, uid);
  const after = await list();
  assert.deepEqual(after.enrollment.selection, update.selection);
  assert.deepEqual(after.report, current.report);
  assert.equal(after.registered_at, current.registered_at);
  assert.equal(after.enrollment.ticket_id, current.enrollment.ticket_id);
  for (const raw of [request_secret, receipt.reporting_token]) assert.ok(!JSON.stringify(current).includes(raw));
});

test('operator client stays on the panel, reconciles one attempt without a UI or target secrets', async () => {
  const {env, operator, call} = fixture();
  const client = createEnrollmentOperator(panel, req => {
    assert.equal(new URL(req.url).origin, panel);
    assert.equal(req.redirect, 'error');
    req.headers.set('authorization', 'Bearer ' + operator);
    return worker.fetch(req, env);
  });
  const guide = await client.getManagedEnrollmentGuide();
  assert.equal(guide.node_origin, node);
  const request_id = digest(secret());
  await call('/v1/managed-enrollment/requests', 201, {request_id});
  const [pair] = await client.listManagedEnrollmentRequests();
  assert.equal(pair.request_id, request_id);
  const intent = {request_id, attempt_id:randomUUID(), label:'synthetic'};
  const issued = await client.issueEnrollmentTicket(intent);
  assert.equal(issued.short_code.length, 6);
  assert.equal((await client.issueEnrollmentTicket(intent)).short_code, null);
  assert.equal((await client.listNodes())[0].node_uid, issued.ticket.node_uid);
});

test('operator may add preferences to an old claimed UID, never promote or replace the node', async () => {
  const {call, send, operator} = fixture();
  const request_secret = secret(), request_id = digest(request_secret);
  await call('/v1/managed-enrollment/requests', 201, {request_id});
  const {short_code, ticket} = await call('/v0/enrollment-tickets', 201, {
    label:'existing', profile:'FULL_MANAGED_LOWER_NODE', request_id, attempt_id:randomUUID(),
  });
  await call('/v1/managed-enrollment/claim', 200, {request_secret, request_id, short_code});
  const path = '/v0/nodes/{node_uid}/enrollment-selection';
  const components = ['reporter','ssh','tailscale','auto_update'];
  for (const invalid of [{identity:'controller',components}, {identity:'windows',components},
    {identity:'linux',components:components.filter(x => x !== 'tailscale')},
    {identity:'linux',components:components.filter(x => x !== 'auto_update')},
    {identity:'linux',components:[...components,'shell']}]) {
    const r = await send(panel + path.replace('{node_uid}',ticket.node_uid), {method:'POST',
      headers:{authorization:'Bearer ' + operator,'content-type':'application/json'},
      body:JSON.stringify({revision:0,selection:invalid})});
    assert.equal((await r.json()).error, 'INVALID_SELECTION');
  }
  const selection = {identity:'linux',components};
  assert.equal((await call(path, 200, {revision:0, selection}, operator, ticket.node_uid)).revision, 1);
  const {nodes} = await call('/v0/nodes', 200);
  assert.equal(nodes.length, 1);
  assert.equal(nodes[0].node_uid, ticket.node_uid);
  assert.deepEqual(nodes[0].enrollment.selection, selection);
});

test('panel-first entry is node-only, bound to a new identity and a single-use short code', async () => {
  const {call, send, store, operator, reader} = fixture();
  const guide = await call(guidePath, 200);
  assert.equal(guide.entry_url, node + '/enroll.sh');
  const entry = await send(guide.entry_url);
  assert.equal(entry.status, 200);
  assert.equal(entry.headers.get('cache-control'), 'no-store');
  const source = await entry.text();
  assert.ok(source.startsWith('#!/bin/sh'));
  for (const key of [guide.client.url, guide.client.sha256, guide.artifact.sha256, '--panel-first']) assert.ok(source.includes(key));
  assert.ok(!source.includes(operator));
  assert.notEqual((await send(panel + '/enroll.sh')).status, 200);
  const issue = '/v0/enrollment-tickets', claim = '/v1/managed-enrollment/claim';
  const intent = {mode:'panel_first', label:'new server', attempt_id:randomUUID(), profile:guide.profile,
    selection:{identity:'linux',components:guide.selection_options.defaults}};
  await call(issue, 403, intent, reader);
  const first = await call(issue, 201, intent);
  assert.match(first.short_code, /^[0-9A-Z]{4}-[0-9A-Z]{6}$/);
  assert.equal((await call(issue, 200, intent)).short_code, null);
  assert.equal((await call('/v0/managed-enrollment-requests', 200)).requests.length, 0);
  const proof = {short_code:first.short_code, bootstrap_sha256:guide.artifact.sha256};
  await call(claim, 409, {...proof,bootstrap_sha256:digest('stale')});
  const bound = await call(claim, 200, proof);
  assert.equal(bound.node_uid,first.ticket.node_uid);
  await call(claim,409,proof);
  const {readManagedPanelDecision} = await import('../src/control-plane/presence.js');
  assert.equal(readManagedPanelDecision(store.get('ghostfleet-state'),bound.node_uid,first.ticket.ticket_id,proof.bootstrap_sha256).ok,false);
  const another = await call(issue,201,{...intent,attempt_id:randomUUID()});
  const wrong = another.short_code.slice(0,-1) + (another.short_code.endsWith('0')?'1':'0');
  for(let i=0;i<5;i++) await call(claim,403,{...proof,short_code:wrong});
  await call(claim,409,{...proof,short_code:another.short_code});
  assert.equal((await call('/v0/nodes',200)).nodes[1].enrollment.ticket_state,'LOCKED');
  const illegal = await send(panel+issue,{method:'POST',headers:{authorization:'Bearer '+operator,'content-type':'application/json'},
    body:JSON.stringify({...intent, attempt_id:randomUUID(),node_uid:bound.node_uid})});
  assert.equal(illegal.status,400);
});

test('changing the release between pairing and issuance requires a fresh request', async () => {
  const {env, call, assets} = fixture();
  const request_id = digest(secret());
  await call('/v1/managed-enrollment/requests', 201, {request_id});
  const updated = artifact + '# v2';
  env.GHOSTFLEET_MANAGED_BOOTSTRAP_SHA256 = digest(updated);
  assets.set(node + '/bootstrap/' + digest(updated) + '.managed.sh', updated);
  const denied = await call('/v0/enrollment-tickets', 409, {
    request_id, profile: 'FULL_MANAGED_LOWER_NODE', label: 'example', attempt_id: randomUUID(),
  });
  assert.equal(denied.error, 'MANAGED_BOOTSTRAP_CHANGED');
  assert.deepEqual((await call('/v0/nodes', 200)).nodes, []);
});

test('guide requires operator, separate origin and verified bytes for both assets', async () => {
  const {call, send, reader, assets, env} = fixture();
  await call(guidePath, 401, undefined, null);
  await call(guidePath, 403, undefined, reader);
  assert.equal((await send(node + guidePath)).status, 404);
  const {client, artifact} = await call(guidePath, 200);
  assert.equal((await send(client.url.replace(node, panel))).status, 404);
  assets.set(client.url, 'tampered');
  assert.equal((await call(guidePath, 503)).error, 'ENROLLMENT_CLIENT_UNAVAILABLE');
  assets.delete(artifact.url);
  assert.equal((await call(guidePath, 503)).error, 'MANAGED_BOOTSTRAP_UNAVAILABLE');
  env.GHOSTFLEET_NODE_ORIGIN = 'https://node.example.invalid:8443';
  assert.equal((await call(guidePath, 503)).error, 'ENROLLMENT_ORIGIN_INVALID');
});
