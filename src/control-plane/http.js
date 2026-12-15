import { createHash } from 'node:crypto';
import { authorizePanel } from '../adapters/cloudflare/auth.js';
import { MANAGED_PROFILE, SELECTION_OPTIONS } from './presence.js';
export const MAX_BODY_BYTES = 4096;
const MAX_MANAGED_BOOTSTRAP_BYTES = 262144;
export const json = (data, status = 200) => Response.json(data, { status, headers: {
  'cache-control': 'no-store', 'x-content-type-options': 'nosniff', 'referrer-policy': 'no-referrer',
} });
const deny = (error, status) => json({ ok: false, error }, status);

export function managedBootstrap(env) {
  const sha256 = env.GHOSTFLEET_MANAGED_BOOTSTRAP_SHA256;
  if (!env.ASSETS || typeof sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(sha256) ||
      sha256 === env.GHOSTFLEET_BOOTSTRAP_SHA256 || sha256 === env.GHOSTFLEET_INSTALLER_SHA256) return null;
  return { url: env.GHOSTFLEET_NODE_ORIGIN + '/bootstrap/' + sha256 + '.managed.sh', sha256 };
}

export function enrollmentClient(env) {
  const sha256 = env.GHOSTFLEET_ENROLLMENT_CLIENT_SHA256;
  if (!managedBootstrap(env) || typeof sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(sha256)) return null;
  return { url: env.GHOSTFLEET_NODE_ORIGIN + '/bootstrap/' + sha256 + '.enroll.py', sha256 };
}

const verifiedManagedBootstrap = env => verifiedAsset(env, managedBootstrap(env));

async function verifiedAsset(env, bootstrap) {
  if (!bootstrap) return null;
  try {
    const response = await env.ASSETS.fetch(new Request(bootstrap.url, { redirect: 'manual' }));
    if (response.status !== 200 || !response.body) {
      await response.body?.cancel();
      return null;
    }
    const reader = response.body.getReader();
    const hash = createHash('sha256');
    let bytes = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      bytes += value.byteLength;
      if (bytes > MAX_MANAGED_BOOTSTRAP_BYTES) { await reader.cancel(); return null; }
      hash.update(value);
    }
    return bytes > 0 && hash.digest('hex') === bootstrap.sha256 ? bootstrap : null;
  } catch {
    return null;
  }
}

export async function enrollmentEntry(env) {
  const guide = await enrollmentGuide(env);
  if (!guide.ok) return guide;
  const {node_origin, client, artifact} = await guide.json();
  // Keep stdin attached to the terminal. Both embedded values were validated above.
  const script = `#!/bin/sh
set -eu
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
[ -t 0 ] || { echo "Run sh enroll.sh in an interactive terminal" >&2; exit 1; }
[ -x /usr/bin/python3 ] || { echo "Python 3.10+ required" >&2; exit 1; }
exec /usr/bin/python3 -I -c '
import hashlib,sys,urllib.request
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args): return None
req=urllib.request.Request("${client.url}",headers={"User-Agent":"GhostFleet-Enrollment/1.0"})
try:
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=30) as response:
        if response.status!=200 or response.geturl()!=req.full_url: sys.exit("CLIENT_FETCH_FAILED")
        data=response.read(262145)
except OSError: sys.exit("CLIENT_FETCH_FAILED")
if len(data)>262144 or hashlib.sha256(data).hexdigest()!="${client.sha256}": sys.exit("CLIENT_HASH_MISMATCH")
exec(compile(data,"client.py","exec"),{"__name__":"__main__"})
' --panel-first ${node_origin.slice(8)} ${artifact.sha256}
`;
  return new Response(script, {headers:{'content-type':'text/plain; charset=utf-8','cache-control':'no-store',
    'x-content-type-options':'nosniff'}});
}

async function enrollmentGuide(env) {
  // Only a deployment-owned DNS origin and hex digests may enter the command.
  const origin = env.GHOSTFLEET_NODE_ORIGIN;
  if (typeof origin !== 'string' || !/^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(origin)) {
    return deny('ENROLLMENT_ORIGIN_INVALID', 503);
  }
  const artifact = await verifiedManagedBootstrap(env);
  if (!artifact) return deny('MANAGED_BOOTSTRAP_UNAVAILABLE', 503);
  const client = await verifiedAsset(env, enrollmentClient(env));
  if (!client) return deny('ENROLLMENT_CLIENT_UNAVAILABLE', 503);
  // Keep stdin attached to the operator's terminal throughout pairing.
  const command = [
    '(set -eu', 'umask 077', 'd=$(mktemp -d /tmp/gf-enroll.XXXXXXXXXX)',
    'trap \'rm -f -- "$d/client.py"; rmdir -- "$d"\' EXIT',
    'curl -q -fsS --proto =https --max-time 60 --max-filesize 262144 -o "$d/client.py" ' + client.url,
    'echo "' + client.sha256 + '  $d/client.py" | sha256sum -c -',
    '/usr/bin/python3 -I "$d/client.py" --first-use ' + origin.slice(8) + ' ' + artifact.sha256 + ')',
  ].join('; ');
  return json({ ok: true, profile: MANAGED_PROFILE, stage: 'host-reporter', selection_options: SELECTION_OPTIONS, entry_url: origin + '/enroll.sh', node_origin: origin, client, artifact,
    requirements: ['linux', 'root-tty', 'systemd', 'python>=3.10', 'curl', 'sha256sum'], command });
}

export async function prepare(request, env) {
  const url = new URL(request.url);
  if (url.search || url.hash) return { response: deny('INVALID_URL', 400) };
  if (!['GET', 'POST'].includes(request.method)) return { response: deny('METHOD_NOT_ALLOWED', 405) };
  let access = null;
  if (url.pathname.startsWith('/v0/')) {
    const authority = await authorizePanel(request, env);
    if (authority instanceof Response) return { response: authority };
    access = authority.access;
    if (url.pathname === '/v0/managed-enrollment-guide') {
      if (request.method !== 'GET') return { response: deny('METHOD_NOT_ALLOWED', 405) };
      if (access !== 'operator') return { response: deny('READ_ONLY_CREDENTIAL', 403) };
      return { response: await enrollmentGuide(env) };
    }
    if (request.method === 'GET' && url.pathname === '/v0/access') {
      const sha = env.GHOSTFLEET_INSTALLER_SHA256;
      const bootstrapSha = env.GHOSTFLEET_BOOTSTRAP_SHA256;
      const installerReady = typeof sha === 'string' && /^[0-9a-f]{64}$/.test(sha);
      const bootstrapReady = typeof bootstrapSha === 'string' && /^[0-9a-f]{64}$/.test(bootstrapSha);
      return { response: json({ ok: true, access, ...(access === 'operator' ? {selection_options: SELECTION_OPTIONS} : {}), node_origin: env.GHOSTFLEET_NODE_ORIGIN,
        ...(authority.authMode === 'cloudflare_access' ? { auth_mode: authority.authMode } : {}),
        installer: installerReady && bootstrapReady ? {
          url: env.GHOSTFLEET_NODE_ORIGIN + '/bootstrap/' + sha + '.py', sha256: sha,
          bootstrap: { url: env.GHOSTFLEET_NODE_ORIGIN + '/bootstrap/' + bootstrapSha + '.sh', sha256: bootstrapSha },
        } : null, managed_bootstrap: await verifiedManagedBootstrap(env) }) };
    }
  }
  let body = {};
  if (request.method === 'POST') {
    if (request.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !== 'application/json') {
      return { response: deny('UNSUPPORTED_CONTENT_TYPE', 415) };
    }
    const declared = request.headers.get('content-length');
    if (declared && (!/^\d+$/.test(declared) || Number(declared) > MAX_BODY_BYTES)) {
      return { response: deny('REQUEST_BODY_TOO_LARGE', 413) };
    }
    const reader = request.body?.getReader();
    const chunks = []; let size = 0;
    try {
      if (reader) for (;;) {
        const { value, done } = await reader.read(); if (done) break;
        size += value.byteLength;
        if (size > MAX_BODY_BYTES) { await reader.cancel(); return { response: deny('REQUEST_BODY_TOO_LARGE', 413) }; }
        chunks.push(value);
      }
      const bytes = new Uint8Array(size); let offset = 0;
      for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
      body = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
    } catch { return { response: deny('INVALID_JSON', 400) }; }
  }
  const managed = url.pathname === '/v0/enrollment-tickets' && body?.profile === MANAGED_PROFILE
    ? await verifiedManagedBootstrap(env) : managedBootstrap(env);
  return { input: { method: request.method, path: url.pathname, body, access,
    managedBootstrapSha: managed?.sha256 ?? null,
    authorization: request.headers.get('authorization') ?? '' } };
}
