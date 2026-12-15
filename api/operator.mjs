// Browser-independent example. Inject the deployment's authenticated panel transport.
// Never use this transport to fetch an asset or submit a target proof.
export function createEnrollmentOperator(origin, send) {
  const panel = new URL(origin);
  if (panel.protocol !== 'https:' || panel.origin !== origin || typeof send !== 'function') {
    throw new Error('INVALID_PANEL_TRANSPORT');
  }
  async function request(path, body) {
    const response = await send(new Request(origin + path, {
      method: body ? 'POST' : 'GET', cache: 'no-store', redirect: 'error',
      headers: body ? {origin, 'content-type': 'application/json'} : {},
      body: JSON.stringify(body),
    }));
    const data = await response.json();
    if (!response.ok || data.ok !== true) {
      throw new Error(/^[A-Z_]{1,80}$/.test(data?.error ?? '') ? data.error : 'PANEL_REQUEST_FAILED');
    }
    return data;
  }
  return {
    getManagedEnrollmentGuide: () => request('/v0/managed-enrollment-guide'),
    listManagedEnrollmentRequests: async () => (await request('/v0/managed-enrollment-requests')).requests,
    issueEnrollmentTicket: ({attempt_id, request_id, label, node_uid, selection, mode}) =>
      request('/v0/enrollment-tickets', {profile: 'FULL_MANAGED_LOWER_NODE', attempt_id, request_id, label, node_uid, selection, mode}),
    setEnrollmentSelection: (uid, selection, revision) =>
      request('/v0/nodes/' + encodeURIComponent(uid) + '/enrollment-selection', {selection, revision}),
    listNodes: async () => (await request('/v0/nodes')).nodes,
  };
}
