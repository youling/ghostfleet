import { FIRST_USE, classifyFirstUseResponse } from './shared/first-use.js';
const $ = id => document.getElementById(id);
const MANAGED_PROFILE = 'FULL_MANAGED_LOWER_NODE';
const copy = {
  zh: { subtitle:'首次纳管与心跳状态 · 远程会话仍由原生 OpenSSH 提供', login:'连接控制面', connect:'连接', disconnect:'断开', refresh:'刷新',
    enterCode:'在目标机输入短码', enterHelp:'执行上方短命令，域名会自动带入。按提示只输入完整短码（含连字符）。输入时字符可见。请勿把短码写入命令。',
    configure:'配置身份和组件', progress:'纳管进度', invalidSelection:'配置无效，请检查身份和组件。',
    identity:{linux:'Linux 下位机',cloud:'Linux 下位机',server:'Linux 下位机',compute:'Linux 下位机'}, reported:'已收到首报',
    rejoin:{WAIT_FOR_CURRENT_BOOT:'原 UID 已恢复 · 等待本次启动', CHECK_ORIGINAL_ACCESS:'原 UID 已恢复 · 远程权限需独立核验'},
    changed:'引导版本已变更，未签发短码。请重新连接面板，复制新命令并在目标机发起全新配对。已有节点请从原节点行重发。',
    expired:'该配对请求已失效，未签发短码。请在目标机重新发起配对。',
    credential:'这里只接受 GhostFleet Operator / Read 访问令牌，不是 Cloudflare 或 SSH 凭据。令牌仅留在页面内存。',
    missing:'控制面尚未初始化，请实例所有者通过原生部署流程设置应用访问令牌。', required:'请输入实例所有者提供的访问令牌。', unknown:'尚不能确认控制面状态，请检查部署或登录入口。',
    panelAccess:'面板访问', checkingAccess:'正在检查面板访问权限…', reconnect:'重新打开面板',
    accessRequired:'当前 Cloudflare Access 会话不可用。重新打开面板以继续。',
    accessDenied:'当前 Cloudflare Access 身份没有面板权限。请联系实例所有者。',
    accessMissing:'面板的 Cloudflare Access 验证尚未配置完成。请联系实例所有者。',
    accessDisconnected:'已断开面板。重新打开面板可复用当前 Cloudflare Access 会话。',
    boundary:'“在线”仅表示最近收到本节点心跳；服务栏是本机进程观测，不代表 Cloudflare/Tailscale 入口或 SSH 登录已通过。',
    create:'注册心跳', retryTicket:'核对票据', issueUncertain:'尚未收到签发结果，可用「核对票据」查看同一请求。', ticketRecovered:'已找回原节点。短码仅显示一次，如未保存，请在该节点行重发票据。节点：', label:'节点名称', columns:['节点','心跳状态','上报器版本','最后收到','SSH','Cloudflare','Tailscale','操作'],
    reissue:'重发票据', revoke:'撤销上报', replaceConfirm:'恢复票据绑定原节点，认领成功后轮换旧心跳凭据。继续？', revokeConfirm:'只撤销心跳上报，不撤销 SSH 或网络权限。继续？',
    versionUnknown:'未收到上报', versionLast:'最近一次心跳中的版本', copyUpgrade:'复制上报器升级命令', upgradeCopied:'升级命令已复制。在目标节点使用 root 执行。',
    reporterProfile:'仅心跳', managedProfile:'完全纳管下位机', profileLabel:'纳管模式', managedCreate:'签发短码', managedUnavailable:'完全纳管引导尚未发布', managedRoot:'在目标机的 GhostFleet 纳管入口输入域名和短码。', managedReplace:'为同一节点重发完全纳管短码？', managedUpgrade:'完全纳管', managedUpgradeConfirm:'为这个现有节点签发完全纳管短码？', domain:'纳管域名', selectRequest:'选择目标机显示的配对请求',
    claim:'3 · 在刚才的目标机终端输入短码', pairingHelp:'域名已包含在引导命令中。请核对域名，在同一终端输入六位短码。输入时字符可见。', managedState:{ISSUED:'待领取',CONSUMED:'已领取，等待后续验收',REVOKED:'票据已撤销',EXPIRED:'票据已过期',LOCKED:'票据已锁定'},
    delivery:'一次性纳管材料', warning:'短码只在本次显示。响应丢失或安装中断时，先检查同一节点，不要重复创建节点。',
    code:'终端中输入的独立短码', expires:'过期时间', copy:'复制安装命令', hide:'清除此材料', root:'在目标 Linux 终端运行这一行命令。须已有可信 CA、curl 或 wget 和 sha256sum；命令先校验下载脚本，非 root 时请求 sudo，仅在缺少 Python 时安装 python3，不做系统升级。已有 Python 需为 3.10+。请在终端提示时输入八位短码。输入时数字可见。恢复票据绑定原节点 UID。',
    footer:'面板中断不会切断现有 SSH。节点端没有命令接收器、任务队列或常驻 Agent。',
    empty:'尚无节点。', noInstaller:'安装材料未发布，暂不能生成纳管票据。', uncertain:'操作结果不确定：先刷新列表并核对同一节点，不要盲目重试。',
    stale:'刷新失败，当前显示是旧快照，不代表实时在线状态。', copied:'安装命令已复制；独立短码不在命令中。', online:'在线', total:'节点', read:'仅查看', operator:'操作员', readAt:'快照时间',
    status:{ONLINE:'在线',STALE:'心跳延迟',OFFLINE:'心跳超时',PENDING:'待首次心跳',REVOKED:'已撤销上报',UNREGISTERED:'未绑定上报',UNKNOWN:'未知'},
    states:{active:'活动',inactive:'未运行',failed:'失败',activating:'启动中',deactivating:'停止中',reloading:'重载中',not_found:'未安装/未找到',unknown:'未知'} },
  en: { subtitle:'Enrollment and presence · native OpenSSH remains the session transport', login:'Connect to control plane', connect:'Connect', disconnect:'Disconnect', refresh:'Refresh',
    enterCode:'Enter the code on the target', enterHelp:'Run the short command above. The domain is supplied automatically. Enter only the full code, including the hyphen, when prompted. Characters are visible as you type. Keep the code out of the command.',
    configure:'Configure identity and components', progress:'Enrollment progress', invalidSelection:'Check the selected identity and components.',
    identity:{linux:'Linux managed node',cloud:'Linux managed node',server:'Linux managed node',compute:'Linux managed node'}, reported:'First report received',
    rejoin:{WAIT_FOR_CURRENT_BOOT:'Original UID restored · awaiting current boot', CHECK_ORIGINAL_ACCESS:'Original UID restored · verify remote access separately'},
    changed:'Bootstrap changed. No code issued. Reconnect, copy the new command and start a fresh pairing on the target. For existing nodes, reissue from the original row.',
    expired:'Request no longer available. No code issued. Restart pairing on the target.',
    credential:'Use a GhostFleet Operator / Read token, not a Cloudflare or SSH credential. It stays only in page memory.',
    missing:'Application authentication is not initialized. The deployment owner must configure it through the native deployment flow.', required:'Enter the access token supplied by the instance owner.', unknown:'Backend status is unknown. Check the deployment or login entry.',
    panelAccess:'Panel access', checkingAccess:'Checking panel access…', reconnect:'Reopen panel',
    accessRequired:'Your Cloudflare Access session is unavailable. Reopen the panel to continue.',
    accessDenied:'Your Cloudflare Access identity lacks panel permissions. Contact the instance owner.',
    accessMissing:'Cloudflare Access verification is not configured for the panel. Contact the instance owner.',
    accessDisconnected:'The panel is disconnected. Reopen it to use your current Cloudflare Access session.',
    boundary:'Online means a recent authenticated heartbeat. Service states are local process observations, not proof of inbound Cloudflare/Tailscale or SSH connectivity.',
    create:'Register heartbeat',retryTicket:'Check ticket',issueUncertain:'No issue receipt yet. Check ticket to recover the result of the same request.',ticketRecovered:'The original node was recovered. If you missed the one-time code, reissue the ticket from that node’s row. Node: ',label:'Node label',columns:['Node','Presence','Reporter version','Last received','SSH','Cloudflare','Tailscale','Actions'],
    reissue:'Reissue',revoke:'Revoke reporting',replaceConfirm:'This ticket restores the original node and rotates the reporting credential on claim. Continue?',revokeConfirm:'Revoke heartbeat reporting only, not SSH or network access. Continue?',
    versionUnknown:'No report', versionLast:'Version from the last heartbeat', copyUpgrade:'Copy reporter upgrade command', upgradeCopied:'Upgrade command copied. Run as root on the target node.',
    reporterProfile:'Heartbeat only', managedProfile:'Fully managed lower node', profileLabel:'Enrollment profile', managedCreate:'Issue code', managedUnavailable:'Managed bootstrap is not published', managedRoot:'Enter the domain and short code in the GhostFleet enrollment client on the target node.', managedReplace:'Reissue a managed code for the same node?', managedUpgrade:'Fully manage', managedUpgradeConfirm:'Issue a fully managed code for this existing node?', domain:'Enrollment domain', selectRequest:'Select the pairing request shown on the target',
    claim:'3 · Enter the code on the same target', pairingHelp:'The bootstrap command includes the domain. Verify it, then enter the six-character code in that same terminal. Characters are visible as you type.', managedState:{ISSUED:'Awaiting claim',CONSUMED:'Claimed, awaiting verification',REVOKED:'Ticket revoked',EXPIRED:'Ticket expired',LOCKED:'Ticket locked'},
    delivery:'One-time enrollment',warning:'The code is shown only now. On lost responses or interrupted installation, reconcile this same node instead of creating another.',code:'Separate terminal code',expires:'Expires',copy:'Copy installer command',hide:'Clear delivery',
    root:'Run this one-line command on the target Linux terminal with trusted CA certificates, curl or wget, and sha256sum already available. The command verifies the downloaded shim before execution. It requests sudo only when needed and installs only missing python3, without a system upgrade. An existing Python must be 3.10+. Enter the eight-digit code at the terminal prompt. Digits are visible as you type. Recovery tickets are bound to the original node UID.',
    footer:'A panel outage does not terminate SSH. No command receiver, job queue, or resident agent is installed.',empty:'No nodes yet.',noInstaller:'Pinned installer is not published; ticket creation is disabled.',uncertain:'Outcome uncertain. Refresh and reconcile the same node before retrying.',stale:'Refresh failed. This is an old snapshot, not current online evidence.',copied:'Installer command copied; the separate code is not in it.',online:'online',total:'nodes',read:'read only',operator:'operator',readAt:'Snapshot',
    status:{ONLINE:'Online',STALE:'Stale',OFFLINE:'Heartbeat overdue',PENDING:'Awaiting heartbeat',REVOKED:'Reporting revoked',UNREGISTERED:'Not registered',UNKNOWN:'Unknown'},
    states:{active:'Active',inactive:'Inactive',failed:'Failed',activating:'Starting',deactivating:'Stopping',reloading:'Reloading',not_found:'Not found',unknown:'Unknown'} },
};
let lang = 'zh', token = '', access = null, installer = null, managedBootstrap = null, nodeOrigin = '', rows = [], requests = [], receivedAt = null;
let authMode = null, loginStatus = FIRST_USE.CHECKING;
let epoch = 0, session = new AbortController(), timer = null, busy = false;
let enrollmentOpen = false, pairingFailed = false, ambiguous = false, target = null;
let selectionOptions = null, selection = null, editing = false, selectionNotice = '';
let tracking = null, snapshotStale = false, refreshSequence = 0;
let panelFirst = false, entryUrl = null, deliveryEntry = null;
const ticketAttemptKey = 'ghostfleet:initial-ticket-attempt';
let ticketAttempt = null;
try {
  const saved = JSON.parse(sessionStorage.getItem(ticketAttemptKey));
  if (typeof saved?.attempt_id === 'string') {
    const direct = saved.profile === MANAGED_PROFILE && saved.mode === 'panel_first';
    const managed = direct || (saved.profile === MANAGED_PROFILE && typeof saved.request_id === 'string');
    if (direct && typeof saved.label === 'string') {
      ticketAttempt = { profile: MANAGED_PROFILE, mode: 'panel_first', label: saved.label, attempt_id: saved.attempt_id };
      $('label').value = saved.label;
    } else if (managed && typeof saved.node_uid === 'string') {
      ticketAttempt = { profile: MANAGED_PROFILE, node_uid: saved.node_uid, attempt_id: saved.attempt_id, request_id: saved.request_id };
    } else if (typeof saved.label === 'string') {
      ticketAttempt = { label: saved.label, attempt_id: saved.attempt_id,
        ...(managed ? { profile: MANAGED_PROFILE, request_id: saved.request_id } : {}) };
      $('label').value = saved.label;
    }
    if (ticketAttempt && managed && saved.selection) {
      ticketAttempt.selection = { identity: saved.selection.identity, components: saved.selection.components };
    }
    if (ticketAttempt) $('enrollment-profile').value = ticketAttempt.profile ?? '';
  }
} catch { /* Use in-memory recovery when browser storage is unavailable. */ }
function saveTicketAttempt(attempt) {
  ticketAttempt = attempt;
  try {
    if (attempt) sessionStorage.setItem(ticketAttemptKey, JSON.stringify(attempt));
    else sessionStorage.removeItem(ticketAttemptKey);
  } catch { /* A normal response does not depend on browser storage. */ }
}
const t = key => copy[lang][key];
function text(id, value) { $(id).textContent = value; }
function feedback(value) { text('feedback', value); }
function date(value) { return value ? new Date(value).toLocaleString(lang === 'zh' ? 'zh-CN' : 'en') : '—'; }
function cell(value) { const td = document.createElement('td'); td.textContent = value; return td; }
function selectedProfile() { return ticketAttempt?.profile ?? $('enrollment-profile').value; }
function openEnrollment(node = null, configure = false) {
  if (busy || ticketAttempt || access !== 'operator') return;
  enrollmentOpen = true;
  target = node;
  editing = configure;
  panelFirst = !node;
  entryUrl = null;
  selectionNotice = '';
  const saved = node?.enrollment?.selection;
  selection = saved ?? null;
  if (selectionOptions?.identities?.includes('linux') && (!saved || configure)) {
    const items = saved?.components ?? selectionOptions.defaults;
    selection = { identity: 'linux', components: selectionOptions.components.filter(key =>
      selectionOptions.required.includes(key) || items.includes(key)) };
  }
  tracking = null;
  $('enrollment-profile').value = MANAGED_PROFILE;
  $('pairing-request').value = '';
  clearDelivery();
  render();
  if (node) $('enrollment').scrollIntoView({ block: 'start' });
  if (node && !configure) void refresh();
}
function watchEnrollment(ticket) {
  tracking = { uid: ticket.node_uid, ticketId: ticket.ticket_id };
}
function reportedSinceClaim(node) {
  return node.enrollment?.ticket_state === 'CONSUMED' &&
    Date.parse(node.last_seen_at) >= Date.parse(node.enrollment.claimed_at);
}
function showProgress(node) {
  if (busy || ticketAttempt || access !== 'operator') return;
  if (tracking?.ticketId !== node.enrollment.ticket_id) clearDelivery();
  watchEnrollment({ node_uid: node.node_uid, ticket_id: node.enrollment.ticket_id });
  target = null; editing = false; enrollmentOpen = false; selectionNotice = '';
  render();
  $('enrollment').scrollIntoView({ block: 'start' });
}
function progressSnapshot() {
  if (!tracking) return null;
  const node = rows.find(row => row.node_uid === tracking.uid);
  const enrollment = node?.enrollment;
  const matches = Boolean(tracking.ticketId && enrollment?.ticket_id === tracking.ticketId);
  const replaced = !matches && Boolean(enrollment?.ticket_id && tracking.ticketId);
  const claimed = matches && enrollment.ticket_state === 'CONSUMED';
  const reported = matches && reportedSinceClaim(node);
  const state = matches ? enrollment.ticket_state : null;
  return { uid: tracking.uid, node: matches ? node : null, replaced, claimed, reported, state,
    stale: snapshotStale, observedAt: date(receivedAt), lastSeen: reported ? date(node.last_seen_at) : null,
    claimedAt: claimed ? date(enrollment.claimed_at) : null,
    stateLabel: t('managedState')[state], presence: t('status')[node?.presence], serviceLabels: t('states') };
}
async function saveSelection() {
  if (!editing || !target || !selection || busy || access !== 'operator') return;
  const e = epoch, node = target;
  busy = true; selectionNotice = ''; controls();
  try {
    await api('/v0/nodes/' + node.node_uid + '/enrollment-selection', 'POST', {
      selection, revision: node.enrollment.revision,
    });
    if (e !== epoch) return;
    watchEnrollment({ node_uid: node.node_uid, ticket_id: node.enrollment.ticket_id });
    editing = false; enrollmentOpen = false; target = null;
    selectionNotice = 'saved';
    await refresh();
  } catch (error) {
    if (e !== epoch || handleSessionFailure(error)) return;
    selectionNotice = ({ SELECTION_CONFLICT: 'conflict', SELECTION_NOT_READY: 'notReady',
      INVALID_SELECTION: 'invalid' })[error.message] ?? 'uncertain';
    await refresh();
  } finally {
    if (e === epoch) { busy = false; render(); }
  }
}
function entryForOrigin() {
  return /^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(nodeOrigin)
    ? nodeOrigin + '/enroll.sh' : null;
}
async function loadGuide(signal) {
  const e = epoch;
  try {
    const guide = await api('/v0/managed-enrollment-guide', 'GET', undefined, signal);
    if (e === epoch && !signal.aborted) {
      selectionOptions = guide.selection_options ?? selectionOptions;
      entryUrl = guide.node_origin === nodeOrigin && guide.profile === MANAGED_PROFILE &&
        guide.stage === 'host-reporter' && guide.entry_url === entryForOrigin() &&
        managedBootstrap && guide.artifact?.sha256 === managedBootstrap.sha256 &&
        guide.artifact?.url === managedBootstrap.url ? guide.entry_url : null;
      controls();
    }
    return guide;
  }
  catch (error) {
    if (!signal.aborted && e === epoch) handleSessionFailure(error);
    throw error;
  }
}
function controls() {
  const managed = selectedProfile() === MANAGED_PROFILE;
  const bootstrapReady = managed ? managedBootstrap : installer;
  const ready = !managed || (panelFirst ? entryUrl : $('pairing-request').value);
  $('create-ticket').disabled = busy || access !== 'operator' || (!ticketAttempt && (!bootstrapReady || !ready));
  $('label').readOnly = busy || ticketAttempt !== null;
  $('enrollment-profile').disabled = busy || ticketAttempt !== null;
  $('managed-profile').disabled = !managedBootstrap;
  $('pairing-request').hidden = !managedBootstrap || access !== 'operator';
  $('pairing-request').disabled = busy || ticketAttempt !== null;
  $('managed-domain').hidden = !managedBootstrap || access !== 'operator';
  text('managed-domain', managedBootstrap && access === 'operator' ? t('domain') + ' · ' + new URL(nodeOrigin).host : '');
  text('managed-profile', t(managedBootstrap ? 'managedProfile' : 'managedUnavailable'));
  text('create-ticket', t(ticketAttempt ? 'retryTicket' : managed ? 'managedCreate' : 'create'));
  $('refresh').disabled = busy;
  const mount = $('enrollment');
  const enhanced = Boolean(mount.update);
  const open = enrollmentOpen || Boolean(ticketAttempt);
  const existing = target?.node_uid ?? ticketAttempt?.node_uid;
  $('enroll-form').hidden = editing || access !== 'operator' || (enhanced && (!open || !$('delivery').hidden));
  if (enhanced && managed && !ticketAttempt && (!selection?.identity || !selectionOptions || (!existing && !$('label').value.trim()))) $('create-ticket').disabled = true;
  $('enrollment-profile').hidden = enhanced;
  $('managed-domain').hidden ||= enhanced;
  $('pairing-request').hidden ||= (enhanced && (!managed || panelFirst || Boolean(ticketAttempt)));
  $('label').hidden = Boolean(existing);
  $('label').required = !existing;
  $('label').setAttribute('aria-label', t('label'));
  const progress = progressSnapshot();
  if (deliveryProfile === MANAGED_PROFILE && !snapshotStale &&
    (progress?.replaced || (progress?.state && progress.state !== 'ISSUED'))) clearDelivery();
  if (deliveryProfile === MANAGED_PROFILE) {
    text('delivery-title', t(deliveryEntry ? 'enterCode' : 'claim'));
    text('root-help', t(deliveryEntry ? 'enterHelp' : 'pairingHelp'));
  } else {
    text('delivery-title', t('delivery'));
  }
  mount.update?.(access === 'operator' ? {
    lang, epoch, open, busy, managed, existing, retry: Boolean(ticketAttempt),
    editing, selectionOptions, selection, selectionNotice, progress, saveSelection,
    panelFirst, entryUrl, deliveryEntry,
    switchMethod: direct => {
      if (target || busy || ticketAttempt) return;
      panelFirst = direct; $('pairing-request').value = ''; render();
      if (!direct) void refresh();
    },
    lockedPlan: !editing && Boolean(target?.enrollment?.selection),
    select: value => { selection = value; selectionNotice = ''; controls(); },
    configure: () => openEnrollment(progress.node, true),
    dismiss: () => { tracking = null; selectionNotice = ''; clearDelivery(); controls(); },
    nodeOrigin, managedBootstrap, hasInstaller: Boolean(installer), loadGuide,
    pairingFailed, ambiguous, pending: requests.length, selected: $('pairing-request').value,
    start: () => openEnrollment(),
    close: () => {
      target = null; editing = false; enrollmentOpen = false; $('pairing-request').value = ''; render();
    },
    choose: full => {
      $('enrollment-profile').value = full ? MANAGED_PROFILE : '';
      panelFirst = full;
      if (!full) entryUrl = null;
      $('pairing-request').value = ''; render();
    },
    refresh,
  } : null);
}
function renderLogin() {
  const tokenMode = [FIRST_USE.TOKEN_REQUIRED, FIRST_USE.NOT_INITIALIZED].includes(loginStatus);
  $('login-card').hidden = Boolean(access);
  $('fleet-card').hidden = !access;
  $('login-form').hidden = !tokenMode;
  $('credential-help').hidden = !tokenMode;
  $('reconnect').hidden = ![FIRST_USE.SESSION_REQUIRED, FIRST_USE.DISCONNECTED, FIRST_USE.UNKNOWN].includes(loginStatus);
  text('login-title', t(tokenMode ? 'login' : 'panelAccess'));
  text('first-use', t(loginStatus));
}
function translate() {
  document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
  for (const [id, key] of Object.entries({subtitle:'subtitle',connect:'connect',disconnect:'disconnect',reconnect:'reconnect',refresh:'refresh','credential-help':'credential',boundary:'boundary','create-ticket':'create','delivery-title':'delivery','delivery-warning':'warning','code-label':'code','expires-label':'expires','copy-command':'copy','hide-delivery':'hide','root-help':'root','footer-note':'footer'})) text(id, t(key));
  $('label').placeholder = t('label');
  text('root-help', t(deliveryProfile === MANAGED_PROFILE ? 'managedRoot' : 'root'));
  $('enrollment-profile').setAttribute('aria-label', t('profileLabel'));
  $('pairing-request').setAttribute('aria-label', t('selectRequest'));
  text('reporter-profile', t('reporterProfile'));
  text('domain-label', t('domain'));
  $('columns').replaceChildren(...t('columns').map(v => { const th = document.createElement('th'); th.textContent = v; return th; }));
  renderLogin(); render();
}
async function api(path, method = 'GET', body, signal = session.signal) {
  const response = await fetch(path, { method, redirect:'manual', cache:'no-store', credentials:'same-origin',
    headers:{accept:'application/json', 'x-requested-with':'XMLHttpRequest', ...(token ? {authorization:'Bearer ' + token} : {}),
      ...(body !== undefined ? {'content-type':'application/json'} : {})},
    ...(body !== undefined ? {body:JSON.stringify(body)} : {}), signal:AbortSignal.any([session.signal, signal, AbortSignal.timeout(10000)]) });
  if (!response.headers.get('content-type')?.toLowerCase().includes('application/json')) {
    let state = classifyFirstUseResponse(response);
    if (response.status === 401) state = FIRST_USE.SESSION_REQUIRED;
    if (response.status === 403) state = FIRST_USE.IDENTITY_DENIED;
    throw Object.assign(new Error('UNEXPECTED_RESPONSE'), { loginStatus:state });
  }
  const data = await response.json();
  if (!response.ok || data?.ok !== true || response.redirected) {
    throw Object.assign(new Error(data?.error ?? 'REQUEST_FAILED'), {
      loginStatus:classifyFirstUseResponse(response, data), ticket:data?.ticket,
    });
  }
  return data;
}
let deliveryProfile = null;
function clearDelivery() { deliveryEntry = null; deliveryProfile = null; $('delivery').hidden = true; for (const id of ['short-code','delivery-node','expires','command','enrollment-domain']) text(id,''); }
function disconnect(status = authMode === 'cloudflare_access' ? FIRST_USE.DISCONNECTED : FIRST_USE.TOKEN_REQUIRED) {
  epoch++; session.abort(); session = new AbortController(); clearTimeout(timer);
  token = ''; access = null; authMode = null; installer = null; managedBootstrap = null; nodeOrigin = '';
  rows = []; requests = []; receivedAt = null; busy = false;
  enrollmentOpen = false; target = null; pairingFailed = false;
  selectionOptions = null; selection = null; tracking = null; editing = false; selectionNotice = ''; snapshotStale = false;
  panelFirst = false; entryUrl = null;
  $('token').value = ''; loginStatus = status;
  clearDelivery(); feedback(''); renderLogin(); render();
}
function handleSessionFailure(error) {
  const status = error.loginStatus;
  const accessFailure = [FIRST_USE.SESSION_REQUIRED, FIRST_USE.IDENTITY_DENIED, FIRST_USE.ACCESS_NOT_CONFIGURED].includes(status);
  const accessDisabled = authMode === 'cloudflare_access' && [FIRST_USE.TOKEN_REQUIRED, FIRST_USE.NOT_INITIALIZED].includes(status);
  if (!accessFailure && !accessDisabled) return false;
  disconnect(status);
  return true;
}
async function refresh() {
  if (!access) return;
  const e = epoch, seq = ++refreshSequence;
  try {
    const inventory = api('/v0/nodes');
    const pairingVisible = !$('enrollment').update || (enrollmentOpen && !editing && !panelFirst && selectedProfile() === MANAGED_PROFILE);
    const pairing = pairingVisible && managedBootstrap && access === 'operator'
      ? api('/v0/managed-enrollment-requests').catch(error => {
        if (e === epoch) handleSessionFailure(error);
        return null;
      }) : null;
    const [data, pending] = await Promise.all([inventory, pairing]);
    if (e !== epoch || seq !== refreshSequence) return;
    snapshotStale = false;
    pairingFailed = Boolean(pairing && !pending);
    rows = data.nodes; requests = pending?.requests ?? []; receivedAt = data.received_at; render(); feedback('');
    return true;
  } catch (error) {
    if (e === epoch && seq === refreshSequence && !handleSessionFailure(error)) {
      snapshotStale = true; requests = []; pairingFailed = true; render();
      feedback(t('stale') + ' ' + error.message);
    }
  }
  finally {
    if (e === epoch && seq === refreshSequence && access) {
      const progress = progressSnapshot();
      const waiting = progress && !progress.stale && (progress.state === 'ISSUED' || (progress.claimed && !progress.reported));
      clearTimeout(timer); timer = setTimeout(refresh, waiting ? 5000 : 30000);
    }
  }
}
const quote = value => "'" + String(value).replaceAll("'", "'\\''") + "'";
function installCommand(ticketId, restoreUid) {
  return bootstrapCommand('--ticket ' + quote(ticketId) + (restoreUid ? ' --restore-node ' + quote(restoreUid) : ''));
}
function bootstrapCommand(args) {
  const bootstrap = installer?.bootstrap;
  if (!bootstrap) return null;
  const url = quote(bootstrap.url), sha = quote(bootstrap.sha256);
  return [
    '(set -eu; umask 077;',
    "command -v sha256sum >/dev/null 2>&1 || { echo 'GF_BOOTSTRAP_ERROR SHA256SUM_REQUIRED' >&2; exit 1; };",
    "ca=''; for p in /etc/ssl/certs/ca-certificates.crt /etc/pki/tls/certs/ca-bundle.crt; do if [ -r \"$p\" ] && [ -s \"$p\" ]; then ca=$p; break; fi; done;",
    "[ -n \"$ca\" ] || { echo 'GF_BOOTSTRAP_ERROR CA_BUNDLE_REQUIRED' >&2; exit 1; };",
    'd=$(mktemp -d) || exit 1; trap \'rm -rf "$d"\' 0; trap \'exit 130\' HUP INT TERM;',
    `if command -v curl >/dev/null 2>&1; then status=$(curl -q -fsS --proto '=https' --tlsv1.2 --max-redirs 0 --connect-timeout 10 --max-time 60 --max-filesize 262144 -H 'User-Agent: GhostFleet-Bootstrap/1' --cacert "$ca" -w '%{http_code}' ${url} -o "$d/join.sh") || exit 1; [ "$status" = 200 ] || { echo 'GF_BOOTSTRAP_ERROR BOOTSTRAP_HTTP_STATUS' >&2; exit 1; }; elif command -v wget >/dev/null 2>&1; then wget --no-config -q --https-only --max-redirect=0 --timeout=30 --tries=1 --user-agent='GhostFleet-Bootstrap/1' --ca-certificate="$ca" -O "$d/join.sh" ${url}; else echo 'GF_BOOTSTRAP_ERROR CURL_OR_WGET_REQUIRED' >&2; exit 1; fi;`,
    `printf '%s  %s\\n' ${sha} "$d/join.sh" | sha256sum -c -;`,
    `/bin/sh "$d/join.sh" --origin ${quote(nodeOrigin)} ${args})`,
  ].join(' ');
}
async function recoverTicket(ticket, requestEpoch) {
  if (ticket.profile === MANAGED_PROFILE) watchEnrollment(ticket);
  saveTicketAttempt(null); $('label').value = '';
  target = null; enrollmentOpen = false;
  await refresh();
  if (requestEpoch === epoch) feedback(t('ticketRecovered') + ticket.node_uid);
}
async function makeTicket(node, upgrade = false) {
  if (access !== 'operator' || busy || (node && ticketAttempt)) return;
  const managed = upgrade || (node ? node.enrollment?.profile : selectedProfile()) === MANAGED_PROFILE;
  const requestId = $('pairing-request').value;
  const direct = managed && !node && panelFirst;
  if (managed && $('enrollment').update && !ticketAttempt && (!selection?.identity || !selectionOptions)) return;
  if (!ticketAttempt && !(managed ? managedBootstrap && (direct ? entryUrl : requestId) : installer)) return;
  if (node && !confirm(t(upgrade ? 'managedUpgradeConfirm' : managed ? 'managedReplace' : 'replaceConfirm'))) return;
  const e = epoch; busy = true; controls(); clearDelivery();
  try {
    if ((!node || managed) && !ticketAttempt) saveTicketAttempt({
      ...(node ? { node_uid: node.node_uid } : { label: $('label').value.trim() }), attempt_id: crypto.randomUUID(),
      ...(managed ? { profile: MANAGED_PROFILE, ...(direct ? { mode: 'panel_first' } : { request_id: requestId }),
        ...(selection?.identity === 'linux' ? { selection } : {}) } : {}),
    });
    const request = ticketAttempt ?? { node_uid: node.node_uid, restore: true };
    const data = await api('/v0/enrollment-tickets','POST',request);
    if (e !== epoch) return;
    const deliveredManaged = data.ticket.profile === MANAGED_PROFILE;
    if (request.restore && data.ticket.node_uid !== request.node_uid) throw new Error('NODE_IDENTITY_CONFLICT');
    const command = deliveredManaged ? null : installCommand(data.ticket.ticket_id, request.restore ? request.node_uid : null);
    if (data.short_code === null || (!deliveredManaged && !command)) {
      await recoverTicket(data.ticket, e);
      return;
    }
    text('delivery-node',data.ticket.node_uid); text('short-code',data.short_code); text('expires',date(data.ticket.expires_at));
    text('command',command ?? '');
    text('enrollment-domain', deliveredManaged ? new URL(nodeOrigin).host : '');
    for (const id of ['command', 'copy-command']) $(id).hidden = deliveredManaged;
    for (const id of ['domain-label', 'enrollment-domain']) $(id).hidden = !deliveredManaged;
    deliveryProfile = data.ticket.profile;
    deliveryEntry = deliveredManaged && request.mode === 'panel_first' ? (entryUrl ?? entryForOrigin()) : null;
    if (deliveredManaged) watchEnrollment(data.ticket);
    else tracking = null;
    text('root-help', t(deliveryEntry ? 'enterHelp' : deliveryProfile === MANAGED_PROFILE ? 'managedRoot' : 'root'));
    $('delivery').hidden = false;
    target = null; enrollmentOpen = false;
    $('delivery').scrollIntoView?.({ block: 'nearest' });
    if (ticketAttempt) { saveTicketAttempt(null); $('label').value = ''; }
    await refresh();
  } catch (error) {
    if (e === epoch) {
      if (handleSessionFailure(error)) {
        feedback(t('uncertain'));
        return;
      }
      if (ticketAttempt && error.message === 'ENROLLMENT_ATTEMPT_CONFLICT' && error.ticket?.node_uid) {
        await recoverTicket(error.ticket, e);
        return;
      }
      // A previous Worker may reject an unknown field. Keep the original
      // attempt through rollback until the server can reconcile it.
      if (ticketAttempt && error.message === 'SELECTION_CONFLICT') {
        saveTicketAttempt(null); target = null; enrollmentOpen = false;
        await refresh();
        if (e === epoch) feedback(t('invalidSelection'));
        return;
      }
      if (ticketAttempt && error.message === 'INVALID_SELECTION') {
        saveTicketAttempt(null); feedback(t('invalidSelection')); return;
      }
      if (ticketAttempt && ['MANAGED_BOOTSTRAP_CHANGED', 'ENROLLMENT_REQUEST_UNAVAILABLE'].includes(error.message)) {
        const staleRequest = ticketAttempt.request_id;
        requests = requests.filter(v => v.request_id !== staleRequest);
        $('pairing-request').value = '';
        saveTicketAttempt(null);
        const changed = error.message === 'MANAGED_BOOTSTRAP_CHANGED';
        if (changed) {
          target = null; enrollmentOpen = false; managedBootstrap = null;
        }
        feedback(t(changed ? 'changed' : 'expired'));
        return;
      }
      if (ticketAttempt && ['INVALID_LABEL', 'LABEL_REQUIRED', 'INVALID_ENROLLMENT_ATTEMPT', 'ENROLLMENT_PROFILE_CONFLICT'].includes(error.message)) saveTicketAttempt(null);
      feedback(t(ticketAttempt ? 'issueUncertain' : 'uncertain') + ' ' + error.message);
    }
  }
  finally { if (e === epoch) { busy = false; controls(); render(); } }
}
async function revoke(node) {
  if (busy || !confirm(t('revokeConfirm'))) return;
  const e = epoch; busy = true; controls(); clearDelivery();
  try { await api('/v0/nodes/' + node.node_uid + '/revoke','POST',{}); if (e === epoch) await refresh(); }
  catch (error) {
    if (e === epoch) feedback(t('uncertain') + (handleSessionFailure(error) ? '' : ' ' + error.message));
  }
  finally { if (e === epoch) { busy = false; controls(); render(); } }
}
function render() {
  const pairing = $('pairing-request');
  const selected = pairing.value;
  const option = (value, name) => { const elm = document.createElement('option'); elm.value = value; elm.textContent = name; return elm; };
  const unique = requests.filter(v => !requests.some(other => other !== v && other.request_id.slice(-12) === v.request_id.slice(-12)));
  ambiguous = unique.length !== requests.length;
  pairing.replaceChildren(option('', t('selectRequest')), ...unique.map(v => option(v.request_id, v.request_id.slice(-12) + ' · ' + date(v.expires_at))));
  pairing.value = unique.some(v => v.request_id === selected) ? selected : '';
  text('summary',rows.filter(n=>n.presence==='ONLINE').length+' '+t('online')+' / '+rows.length+' '+t('total')+' · '+(access==='operator'?t('operator'):t('read')));
  text('read-time',t('readAt')+': '+date(receivedAt));
  const body = $('nodes'); body.replaceChildren();
  for (const n of rows) {
    const tr = document.createElement('tr'), label = cell(n.label), small = document.createElement('small'); small.textContent = n.node_uid; label.append(small); tr.append(label);
    const managed = n.enrollment?.profile === MANAGED_PROFILE;
    if (managed) {
      const profile = document.createElement('small');
      const identity = t('identity')[n.enrollment.selection?.identity] ?? t('managedProfile');
      const status = reportedSinceClaim(n) ? t('reported') : t('managedState')[n.enrollment.ticket_state] ?? '—';
      profile.textContent = identity + ' · ' + status;
      label.append(profile);
    }
    if (n.rejoin && n.rejoin.state !== 'REVOKED') {
      const note = document.createElement('small');
      note.textContent = t('rejoin')[n.rejoin.state] ?? '—';
      label.append(note);
    }
    const state = cell(''), badge = document.createElement('span'); badge.className = 'status status-' + String(n.presence).toLowerCase(); badge.textContent = t('status')[n.presence] ?? t('status').UNKNOWN; state.append(badge);
    const version = cell(n.report?.reporter_version ?? t('versionUnknown'));
    if (n.report?.reporter_version) version.title = t('versionLast');
    tr.append(state,version,cell(date(n.last_seen_at)));
    for (const role of ['ssh','cloudflared','tailscaled']) tr.append(cell(t('states')[n.report?.services?.[role]] ?? '—'));
    const actions = cell('');
    if (access === 'operator') {
      const items = [['reissue', () => managed && $('enrollment').update ? openEnrollment(n) : makeTicket(n),
        ticketAttempt || !(managed ? managedBootstrap && ($('enrollment').update || pairing.value) : installer)],
        ['revoke', () => revoke(n), false]];
      if (managed && $('enrollment').update) {
        items.unshift(['progress', () => showProgress(n), ticketAttempt]);
        if (n.enrollment.ticket_state === 'CONSUMED' && n.presence !== 'REVOKED') {
          items.unshift(['configure', () => openEnrollment(n, true), ticketAttempt || snapshotStale || !selectionOptions]);
        }
      }
      if (!managed && managedBootstrap) items.unshift(['managedUpgrade',
        () => $('enrollment').update ? openEnrollment(n) : makeTicket(n, true), ticketAttempt || !($('enrollment').update || pairing.value)]);
      if (installer && n.report?.reporter_version) items.push(['copyUpgrade', async () => {
        try {
          await navigator.clipboard.writeText(bootstrapCommand('--upgrade-node ' + quote(n.node_uid)));
          feedback(t('upgradeCopied'));
        } catch { feedback('CLIPBOARD_UNAVAILABLE'); }
      }, false]);
      for (const [labelKey, handler, disabled] of items) {
        const b = document.createElement('button'); b.type='button'; b.textContent=t(labelKey); b.disabled=busy || Boolean(disabled); b.addEventListener('click', handler);
        if (labelKey === 'configure' || labelKey === 'progress') {
          b.className = 'node-enrollment-action'; label.append(b);
        } else actions.append(b);
      }
    }
    tr.append(actions); body.append(tr);
  }
  if (!rows.length) { const tr=document.createElement('tr'),td=cell(t('empty')); td.colSpan=t('columns').length;tr.append(td);body.append(tr); }
  controls();
}
async function connect(entered = '') {
  disconnect(FIRST_USE.CHECKING);
  token = entered;
  const e = epoch;
  try {
    const data = await api('/v0/access');
    if (e !== epoch) return;
    const cloudflareAccess = data.auth_mode === 'cloudflare_access';
    if ((!entered && !cloudflareAccess) || !['operator', 'read_only'].includes(data.access)) throw new Error('UNEXPECTED_RESPONSE');
    authMode = cloudflareAccess ? 'cloudflare_access' : 'bearer';
    if (cloudflareAccess) token = '';
    access = data.access; installer = data.installer; managedBootstrap = data.managed_bootstrap ?? null; nodeOrigin = data.node_origin;
    selectionOptions = access === 'operator' ? data.selection_options ?? null : null;
    renderLogin(); render();
    if (await refresh() && e === epoch && !installer && !managedBootstrap) feedback(t('noInstaller'));
  } catch (error) {
    if (e !== epoch) return;
    const status = error.loginStatus ?? FIRST_USE.UNKNOWN;
    const retryBearer = entered && [FIRST_USE.UNKNOWN, FIRST_USE.TOKEN_REQUIRED].includes(status);
    disconnect(retryBearer ? FIRST_USE.TOKEN_REQUIRED : status);
    if (retryBearer) feedback(error.message);
  }
}
$('login-form').addEventListener('submit', event=>{
  event.preventDefault();
  const entered = $('token').value;
  if (!$('login-form').hidden && entered) return connect(entered);
});
$('disconnect').addEventListener('click',()=>disconnect());$('refresh').addEventListener('click',refresh);
$('reconnect').addEventListener('click',()=>window.location.reload());
$('enroll-form').addEventListener('submit',e=>{
  e.preventDefault();
  if (!$('enroll-form').hidden) makeTicket(ticketAttempt ? null : target, target && target.enrollment?.profile !== MANAGED_PROFILE);
});
$('label').addEventListener('input', controls);
$('enrollment-profile').addEventListener('change',controls);
$('pairing-request').addEventListener('change',render);
$('hide-delivery').addEventListener('click',()=>{ clearDelivery(); controls(); });
$('copy-command').addEventListener('click',async()=>{try{await navigator.clipboard.writeText($('command').textContent);feedback(t('copied'));}catch{feedback('CLIPBOARD_UNAVAILABLE');}});
$('language').addEventListener('change',()=>{lang=$('language').value;translate();});
$('theme').addEventListener('click',()=>{document.documentElement.dataset.theme=document.documentElement.dataset.theme==='dark'?'light':'dark';});
window.addEventListener('pagehide',()=>disconnect(FIRST_USE.CHECKING));
window.addEventListener('pageshow',event=>{ if (event.persisted) void connect(); });
translate();
void connect();
