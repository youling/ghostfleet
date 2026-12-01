import { dispatch } from '../../control-plane/presence.js';
import { cancelBody, prepare, json, managedBootstrap, panelFirstEnrollment } from '../../control-plane/http.js';
import { apply } from '../../../nextgen/core.mjs';
import { admitNodeRequest } from './node-ingress.js';
import { prepareNextgen, serveNextgen } from './nextgen.js';

// Retain the original class, namespace name and snapshot key. Legacy nodes and
// their lifecycle fields survive; obsolete command/helper routes are not mounted.
export class GhostFleetState {
  constructor(state, env) { this.state = state; this.env = env; }
  async fetch(request) {
    const nextgen = new URL(request.url).pathname.startsWith('/v2/');
    const prepared = await (nextgen ? prepareNextgen(request, this.env) : prepare(request, this.env));
    if (prepared.response) {
      // Cancel an unread upload on early auth/MIME rejection before responding.
      await cancelBody(request);
      return prepared.response;
    }
    return this.state.storage.transaction(async txn => {
      const snapshot = (await txn.get('ghostfleet-state')) ?? { nodes: {} };
      const now = Date.now();
      const result = nextgen
        ? apply(snapshot, prepared.identity.operation, { ...prepared.identity, body: prepared.body }, now)
        : dispatch(prepared.input, snapshot, now);
      if (result.dirty) await txn.put('ghostfleet-state', snapshot);
      return json(result.body ?? result.data, result.status);
    });
  }
}
function validOrigin(value) {
  try {
    const u = new URL(value);
    return u.origin === value && !u.username && !u.password &&
      (u.protocol === 'https:' || (u.protocol === 'http:' && ['127.0.0.1', '[::1]'].includes(u.hostname)));
  } catch { return false; }
}
const denied = (error, status) => json({ ok: false, error }, status);
export default {
  async fetch(request, env) {
    const u = new URL(request.url);
    if (u.pathname.startsWith('/v2/')) return serveNextgen(request, env);
    const panel = env.GHOSTFLEET_PANEL_ORIGIN, node = env.GHOSTFLEET_NODE_ORIGIN;
    if (!validOrigin(panel) || !validOrigin(node) || (panel === node && new URL(panel).protocol !== 'http:')) {
      return denied('ORIGINS_NOT_CONFIGURED', 503);
    }
    const isPanel = u.origin === panel, isNode = u.origin === node;
    if ((!isPanel && !isNode) || u.search) return denied('NOT_FOUND', 404);
    if (request.method === 'GET' && u.pathname === '/.well-known/ghostfleet-enrollment') {
      const artifact = managedBootstrap(env);
      if (!artifact) return denied('MANAGED_BOOTSTRAP_UNAVAILABLE', 503);
      return json({ ok: true, protocol: 'ghostfleet-managed-enrollment/v1', node_origin: node, artifact,
        ...(panelFirstEnrollment(env) ? { panel_first: true } : {}) });
    }
    const claim = /^\/v1\/enrollment-tickets\/ticket-[0-9a-f-]+\/claim$/.test(u.pathname);
    const report = /^\/v1\/nodes\/node-[0-9a-f-]+\/heartbeat$/.test(u.pathname);
    const managed = ['/v1/managed-enrollment/requests', '/v1/managed-enrollment/claim'].includes(u.pathname);
    const planConnect = panelFirstEnrollment(env) &&
      ['/v1/managed-enrollment/connect', '/v1/managed-enrollment/status'].includes(u.pathname);
    if ((isPanel && u.pathname.startsWith('/v0/')) || (isNode && (claim || report || managed || planConnect))) {
      if (!env.GHOSTFLEET_STATE) return denied('STORE_NOT_CONFIGURED', 503);
      if (isNode && (claim || report || planConnect) && request.method === 'POST') {
        const limiter = report ? env.GHOSTFLEET_REPORT_LIMIT : env.NEXTGEN_CLAIM_LIMIT ?? env.GHOSTFLEET_CLAIM_LIMIT;
        const denial = await admitNodeRequest(request, limiter, report ? 'report' : 'claim', env.NEXTGEN_LOCAL_TEST);
        if (denial) {
          await cancelBody(request);
          return denial;
        }
      }
      // Bound and authorize at the edge before opening a DO upload. The DO
      // repeats validation at its own boundary; neither trusts client role headers.
      const prepared = await prepare(request, env);
      if (prepared.response) {
        await cancelBody(request);
        return prepared.response;
      }
      const headers = new Headers(request.headers); headers.delete('content-length');
      const forwarded = new Request(request.url, { method: request.method, headers,
        ...(request.method === 'POST' ? { body: JSON.stringify(prepared.input.body) } : {}) });
      try { return await env.GHOSTFLEET_STATE.get(env.GHOSTFLEET_STATE.idFromName('global')).fetch(forwarded); }
      catch { return denied('STATE_UNAVAILABLE', 503); }
    }
    if (isNode && request.method === 'GET' &&
        /^[0-9a-f]{64}$/.test(env.GHOSTFLEET_INSTALLER_SHA256 ?? '') &&
        u.pathname === '/bootstrap/' + env.GHOSTFLEET_INSTALLER_SHA256 + '.py') {
      if (!env.ASSETS) return denied('INSTALLER_NOT_BUILT', 503);
      return env.ASSETS.fetch(request);
    }
    if (isNode && request.method === 'GET' &&
        /^[0-9a-f]{64}$/.test(env.GHOSTFLEET_BOOTSTRAP_SHA256 ?? '') &&
        u.pathname === '/bootstrap/' + env.GHOSTFLEET_BOOTSTRAP_SHA256 + '.sh') {
      if (!env.ASSETS) return denied('BOOTSTRAP_NOT_BUILT', 503);
      return env.ASSETS.fetch(request);
    }
    if (isNode && request.method === 'GET' && u.href === managedBootstrap(env)?.url) {
      return env.ASSETS.fetch(request);
    }
    // Explicit static allowlist: node ingress can never serve the panel or any
    // admin API, and arbitrary paths cannot fall through to a SPA or old routes.
    if (isPanel && ['GET', 'HEAD'].includes(request.method) &&
        ['/', '/index.html', '/app.js', '/presence.css', '/shared/console.css', '/shared/appearance.js', '/shared/first-use.js'].includes(u.pathname)) {
      if (!env.ASSETS) return denied('PANEL_NOT_BUILT', 503);
      const original = await env.ASSETS.fetch(request);
      const headers = new Headers(original.headers);
      headers.set('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'");
      headers.set('Referrer-Policy', 'no-referrer'); headers.set('X-Content-Type-Options', 'nosniff');
      headers.set('Cache-Control', 'no-store');
      return new Response(original.body, { status: original.status, headers });
    }
    return denied('NOT_FOUND', 404);
  },
};
