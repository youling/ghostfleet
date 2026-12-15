import { RefreshCw, X } from 'lucide-react';
import { Button } from './ui/button';

const labels = {
  zh: {
    locked: '重发沿用此节点的期望配置。领取后可从原节点行单独修改。',
    title: '配置身份和组件', identity: '节点身份', components: '期望组件', required: '必选', computeOnly: '仅计算下位机',
    cloud: '云服务器下位机', server: '通用服务器下位机', compute: '计算下位机',
    reporter: '心跳上报器', ssh: 'SSH', cloudflare: 'Cloudflare Tunnel', tailscale: 'Tailscale',
    auto_update: '自动更新', k3s_agent: 'K3s Agent',
    help: '请选择下位机身份。此处不能授予控制端权限。当前引导只安装心跳上报器，其余选择仅记录期望配置。',
    editHelp: '只更新此节点的期望配置。无需重发短码，不会安装或移除服务，也不会授予控制端权限。',
    unavailable: '无法读取可选配置，请重新连接面板。', save: '保存配置', saved: '已保存期望配置',
    conflict: '节点配置已变化。请关闭后从原节点重新打开，核对最新配置。', uncertain: '未确认保存结果。请重新打开原节点核对，避免覆盖他人更改。',
    invalid: '配置未获接受，请核对身份和组件。', notReady: '本次票据尚未领取，请先查看纳管进度。',
    progress: '纳管进度', close: '关闭进度', refresh: '刷新进度', snapshot: '快照',
    replaced: '本次票据已被替换。请在原节点行查看最新进度。', unknown: '尚未核对到本次票据，请刷新。',
    stale: '刷新失败，暂时无法确认本次纳管进度。', ended: '请从原节点行重新配对并签发短码。',
    issued: '已签发，等待目标机领取', claimed: '已领取，等待首次心跳', received: '已收到本次首报',
    revoked: '此节点的心跳上报已撤销。', latest: '最近心跳', claimTime: '领取时间', pending: '待配置',
    noPlan: '尚未选择身份和组件。', configure: '配置身份和组件',
    hint: '未收到首报时，请在目标机检查 ghostfleet-heartbeat.service 日志，无需重复创建节点。',
    local: '服务状态来自本机最近一次心跳，不能证明外部网络可达或控制权限已开通。',
    plan: '期望配置', observation: '本机观测', noReport: '待上报', noEvidence: '未取得安装回执',
  },
  en: {
    locked: 'Reissue preserves this node’s desired configuration. Edit it separately after claim.',
    title: 'Configure identity and components', identity: 'Node identity', components: 'Desired components',
    required: 'Required', computeOnly: 'Compute nodes only',
    cloud: 'Cloud server node', server: 'General server node', compute: 'Compute node',
    reporter: 'Heartbeat reporter', ssh: 'SSH', cloudflare: 'Cloudflare Tunnel', tailscale: 'Tailscale',
    auto_update: 'Automatic updates', k3s_agent: 'K3s Agent',
    help: 'Choose a managed node identity. This cannot grant controller authority. Bootstrap installs only the reporter. Other choices record desired configuration.',
    editHelp: 'Update desired configuration without reissuing a code. This does not install or remove services or grant controller authority.',
    unavailable: 'Options unavailable. Reconnect to the panel.', save: 'Save configuration', saved: 'Desired configuration saved',
    conflict: 'Configuration changed. Close and reopen this node to review the latest settings.',
    uncertain: 'Save outcome unknown. Reopen the original node and verify its settings before making further changes.',
    invalid: 'Selection rejected. Check identity and components.', notReady: 'Ticket unclaimed. Check enrollment progress first.',
    progress: 'Enrollment progress', close: 'Close progress', refresh: 'Refresh progress', snapshot: 'Snapshot',
    replaced: 'This ticket was replaced. See current progress on the original node.', unknown: 'Ticket not yet confirmed. Refresh to check.',
    stale: 'Refresh failed. Enrollment progress unavailable.', ended: 'Pair again and reissue from the original node.',
    issued: 'Issued, awaiting claim', claimed: 'Claimed, awaiting first heartbeat', received: 'First heartbeat received for this ticket',
    revoked: 'Reporting for this node was revoked.', latest: 'Latest heartbeat', claimTime: 'Claimed', pending: 'Pending configuration',
    noPlan: 'No identity or components selected.', configure: 'Configure identity and components',
    hint: 'If the first report is missing, check ghostfleet-heartbeat.service logs on the target before creating another node.',
    local: 'Local service states come from the last heartbeat. Network reachability and control still need separate verification.',
    plan: 'Desired configuration', observation: 'Local observations', noReport: 'Awaiting report', noEvidence: 'No installation receipt',
  },
};

export function Selection({ model }) {
  const { selectionOptions: options, selection, busy, editing, selectionNotice } = model;
  const t = labels[model.lang];
  if (!options) return <p role="alert">{t.unavailable}</p>;
  const identity = selection?.identity;
  const components = selection?.components ?? options.defaults;
  const blocked = busy || model.lockedPlan || ['conflict', 'uncertain', 'notReady'].includes(selectionNotice);
  function choose(next, items) {
    model.select({
      identity: next,
      components: options.components.filter(key => (key !== 'k3s_agent' || next === 'compute') &&
        (options.required.includes(key) || items.includes(key))),
    });
  }
  return <div className="gf-selection">
    <p>{editing ? t.editHelp : model.lockedPlan ? t.locked : t.help}</p>
    <fieldset disabled={blocked}>
      <legend>{t.identity} *</legend>
      <div className="gf-choices">
        {options.identities.filter(id => ['cloud', 'server', 'compute'].includes(id)).map(id =>
          <label key={id}>
            <input type="radio" name="identity" value={id} checked={identity === id}
              onChange={() => choose(id, components)} />{t[id]}
          </label>)}
      </div>
    </fieldset>
    <fieldset disabled={blocked}>
      <legend>{t.components}</legend>
      <div className="gf-choices">
        {options.components.map(key => {
          const required = options.required.includes(key);
          const restricted = key === 'k3s_agent' && identity !== 'compute';
          return <label key={key}>
            <input type="checkbox" value={key} disabled={required || restricted}
              checked={components.includes(key)} onChange={event =>
                choose(identity, event.target.checked ? [...components, key] : components.filter(v => v !== key))} />
            {t[key]}{(required || restricted) && <small>{required ? t.required : t.computeOnly}</small>}
          </label>;
        })}
      </div>
    </fieldset>
    {editing && <>
      {selectionNotice && <p role="alert">{t[selectionNotice]}</p>}
      <Button disabled={!identity || blocked} onClick={model.saveSelection}>{t.save}</Button>
    </>}
  </div>;
}

export function Progress({ model }) {
  const t = labels[model.lang];
  const { progress: p, busy } = model;
  const plan = p.node?.enrollment.selection;
  const error = p.stale ? t.stale : p.replaced ? t.replaced : !p.node ? t.unknown :
    !p.claimed && p.state !== 'ISSUED' ? p.stateLabel + ' · ' + t.ended :
    p.claimed && p.node.presence === 'REVOKED' ? t.revoked : '';
  const services = { ssh: 'ssh', tailscale: 'tailscaled', cloudflare: 'cloudflared' };
  function observed(key) {
    if (key === 'reporter') return p.reported ? p.node.report?.reporter_version || t.received : t.noReport;
    if (!services[key]) return t.noEvidence;
    if (!p.reported) return t.noReport;
    return p.serviceLabels[p.node.report?.services?.[services[key]]] ?? p.serviceLabels.unknown;
  }
  return <section className="gf-flow gf-progress" id="pair-progress">
    <div className="gf-heading">
      <h2>{t.progress}</h2>
      <div className="toolbar">
        <Button variant="outline" disabled={busy} onClick={model.refresh}><RefreshCw/>{t.refresh}</Button>
        <Button variant="ghost" disabled={busy} onClick={model.dismiss}><X/>{t.close}</Button>
      </div>
    </div>
    <strong>{p.node?.label}</strong> <code>{p.uid}</code>
    <div role="status">
      {model.selectionNotice === 'saved' && <p>{t.saved}</p>}
      <strong className="gf-mark" data-tone={error ? 'error' : p.reported ? 'ready' : 'waiting'}>
        {error || (p.reported ? t.received : p.claimed ? t.claimed : t.issued)}
      </strong>
    </div>
    {!error && <>
      <p>{t.snapshot} · {p.observedAt}
        {p.claimed && <>　{t.claimTime} · {p.claimedAt}</>}
        {p.reported && <>　{t.latest} · {p.lastSeen} · {p.presence}</>}
      </p>
      {p.claimed && !p.reported && <p>{t.hint}</p>}
      {p.claimed && <div className="gf-steps">
        <article><h3>{t.plan}</h3>
          {plan ? <><strong>{t[plan.identity]}</strong>
            <ul>{plan.components.map(key => <li key={key}>{t[key]}
              {key !== 'reporter' && <span>{t.pending}</span>}</li>)}</ul></> : <p>{t.noPlan}</p>}
          {p.claimed && <Button variant="outline" disabled={busy || !model.selectionOptions}
            onClick={model.configure}>{t.configure}</Button>}
        </article>
        <article><h3>{t.observation}</h3>
          <ul>{['reporter', ...Object.keys(services), ...(plan?.components ?? []).filter(k => ['k3s_agent', 'auto_update'].includes(k))].map(key =>
            <li key={key}>{t[key]}<span>{observed(key)}</span></li>)}</ul>
          <p>{t.local}</p>
        </article>
      </div>}
    </>}
  </section>;
}
