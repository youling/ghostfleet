import { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { Activity, Check, CircleAlert, Clock3, Copy, Plus, RefreshCw, Server, ShieldCheck, X } from 'lucide-react';
import { Button } from './ui/button';
import { Selection, Progress } from './selection';
import './enrollment.css';

const labels = {
  zh: {
    advanced: '高级方式 · 先在目标机配对', direct: '返回面板先签码',
    before: '先填写节点名称并签发短码。再在目标机的 Linux root 终端运行下列命令。',
    after: '在目标机的 Linux root 终端运行下列命令。',
    automatic: '域名自动带入，只需按提示输入短码。', alternative: '改用 curl', primary: '改用 wget',
    copyShort: '复制短命令', manualShort: '请手动复制整条命令。', legacy: '此版本未提供短命令，请使用高级配对方式。',
    ambiguous: '已隐藏末 12 位重复的请求，请在目标机重新发起配对。',
    start: '添加节点', intro: '从全新服务器开始，或接入已有上报器。', close: '关闭',
    managed: '完全纳管下位机', heartbeat: '仅心跳', existing: '更新已有节点',
    limited: '本阶段只验证主机与心跳上报。SSH、网络入口和控制权限需要另行验证。',
    heartbeatInfo: '仅注册心跳上报，不进行设备配对。输入名称后获取安装命令。',
    noInstaller: '心跳安装材料尚未发布。请联系实例所有者。',
    reconcile: '上次签发结果未确认。请核对原票据，避免重复注册。',
    first: '1 · 在目标机运行引导', second: '2 · 核对配对请求', root: '在 Linux 的 root 交互终端执行。需要 systemd、Python 3.10+、curl、sha256sum 和可信 CA。',
    check: '正在核验引导材料…', trust: '受保护面板提供的信任来源', client: '配对客户端', artifact: '主机引导',
    unavailable: '引导材料未发布或与当前会话不匹配。请让实例所有者检查发布摘要，再重新连接面板。',
    retry: '重新检查', copy: '复制引导命令', copied: '已复制', manual: '无法访问剪贴板，请手动复制下方完整命令。',
    details: '查看完整命令与 SHA-256', waiting: '等待目标机发起请求', available: '待配对', selected: '已选择', failed: '暂时无法读取配对请求',
    instructions: '保留终端窗口。按终端显示的末 12 位选择请求，再签发短码。请勿选择其他设备的请求。',
    refresh: '刷新请求', empty: '请求每 30 秒刷新。若已过期，请在目标机重新发起配对。',
  },
  en: {
    advanced: 'Advanced · Pair on target first', direct: 'Return to panel-first enrollment',
    before: 'Enter a node name and issue a code first. Then run this command in a Linux root terminal on the target.',
    after: 'Run this command in a Linux root terminal on the target.',
    automatic: 'The domain is supplied automatically. Enter only the code when prompted.', alternative: 'Use curl', primary: 'Use wget',
    copyShort: 'Copy short command', manualShort: 'Copy the full command manually.', legacy: 'Short entry unavailable. Use advanced pairing.',
    ambiguous: 'Requests with matching suffixes were hidden. Restart pairing on the target.',
    start: 'Add node', intro: 'Start with a new server or connect a reporter.', close: 'Close',
    managed: 'Fully managed lower node', heartbeat: 'Heartbeat only', existing: 'Update existing node',
    limited: 'This stage only checks the host and reporter. SSH, network access and control still need separate verification.',
    heartbeatInfo: 'Register a heartbeat without pairing. Enter a name to get the installer command.',
    noInstaller: 'Reporter installer unavailable. Contact the deployment owner.',
    reconcile: 'The previous issue was not confirmed. Check the original ticket to avoid a duplicate node.',
    first: '1 · Run on the target', second: '2 · Match the pairing request', root: 'Use an interactive Linux root terminal with systemd, Python 3.10+, curl, sha256sum and trusted CAs.',
    check: 'Checking enrollment materials…', trust: 'Trust source from this protected panel', client: 'Pairing client', artifact: 'Host bootstrap',
    unavailable: 'Guide unpublished or inconsistent with this session. Ask the owner to check the release hashes, then reconnect.',
    retry: 'Check again', copy: 'Copy bootstrap command', copied: 'Copied', manual: 'Clipboard unavailable. Copy the full command below.',
    details: 'View full command and SHA-256', waiting: 'Waiting for a request', available: 'Pending', selected: 'Selected', failed: 'Could not read pairing requests',
    instructions: 'Keep the terminal open. Match the last 12 characters shown there before issuing a code. Do not select a different device.',
    refresh: 'Refresh requests', empty: 'Requests refresh every 30 seconds. Restart pairing on the target if expired.',
  },
};

function StatusMark({ tone, children }) {
  const Icon = tone === 'error' ? CircleAlert : tone === 'ready' ? Check : Clock3;
  return <span className="gf-mark" data-tone={tone} role="status"><Icon size={15} />{children}</span>;
}

function ShortEntry({ t, url, issued = false }) {
  const [curl, setCurl] = useState(false);
  const [notice, setNotice] = useState('');
  const command = curl ? 'curl -fsS ' + url + ' -o enroll.sh && sh enroll.sh'
    : 'wget -O enroll.sh ' + url + ' && sh enroll.sh';
  async function copy() {
    try { await navigator.clipboard.writeText(command); setNotice('copied'); }
    catch { setNotice('manualShort'); }
  }
  return <article className="gf-short" data-slot="card">
    <p>{issued ? t.after : t.before} {t.automatic}</p>
    <pre dir="ltr">{command}</pre>
    <div className="toolbar">
      <Button variant="outline" onClick={copy}><Copy/>{notice === 'copied' ? t.copied : t.copyShort}</Button>
      <Button variant="ghost" onClick={() => { setCurl(!curl); setNotice(''); }}>{curl ? t.primary : t.alternative}</Button>
      {notice === 'manualShort' && <span role="status">{t.manualShort}</span>}
    </div>
  </article>;
}

function Guide({ t, model }) {
  const [copy, setCopy] = useState('');
  const { nodeOrigin, managedBootstrap, loadGuide } = model;
  const guide = useQuery({
    queryKey: ['getManagedEnrollmentGuide', model.epoch],
    queryFn: async ({ signal }) => {
      const data = await loadGuide(signal);
      if (!managedBootstrap || data.stage !== 'host-reporter' || data.profile !== 'FULL_MANAGED_LOWER_NODE'
        || data.node_origin !== nodeOrigin || !nodeOrigin.startsWith('https://')
        || data.artifact?.sha256 !== managedBootstrap.sha256 || data.artifact?.url !== managedBootstrap.url
        || !/^[a-f0-9]{64}$/.test(data.client?.sha256)
        || data.client.url !== nodeOrigin + '/bootstrap/' + data.client.sha256 + '.enroll.py'
        || !data.command?.includes(data.client.url) || !data.command.includes(data.artifact.sha256)) {
        throw new Error('GUIDE_MISMATCH');
      }
      return data;
    },
    gcTime: 0, retry: false, refetchOnWindowFocus: false, refetchOnReconnect: false,
  });
  if (guide.isFetching) return <StatusMark>{t.check}</StatusMark>;
  if (guide.isError || !guide.data) return <>
    <StatusMark tone="error">{t.unavailable}</StatusMark>
    <Button variant="outline" onClick={() => guide.refetch()}>{t.retry}</Button>
  </>;
  const { command, client, artifact } = guide.data;
  if (model.panelFirst) return model.entryUrl && model.entryUrl === guide.data.entry_url
    ? <ShortEntry t={t} url={model.entryUrl}/> : <StatusMark tone="error">{t.legacy}</StatusMark>;
  async function copyCommand() {
    try { await navigator.clipboard.writeText(command); setCopy('copied'); }
    catch { setCopy('manual'); }
  }
  return <>
    <p>{t.root}</p>
    <div className="gf-origin"><ShieldCheck size={16} /><span>{t.trust}<br/><strong>{nodeOrigin}</strong></span></div>
    <Button onClick={copyCommand}><Copy/>{copy === 'copied' ? t.copied : t.copy}</Button>
    {copy === 'manual' && <p role="status">{t.manual}</p>}
    <details open={copy === 'manual'}>
      <summary>{t.details}</summary><pre dir="ltr">{command}</pre>
      <strong>{t.client}</strong><code>{client.sha256}</code>
      <strong>{t.artifact}</strong><code>{artifact.sha256}</code>
    </details>
  </>;
}

function Enrollment({ model }) {
  const t = labels[model.lang];
  const { open, busy, existing, retry, managed, pending, selected, pairingFailed } = model;
  if (!open && model.progress) return <>
    <Progress model={model}/>
    {model.deliveryEntry && <ShortEntry t={t} url={model.deliveryEntry} issued/>}
  </>;
  if (!open) return <div className="gf-launch">
    <Button onClick={model.start} disabled={busy} aria-expanded="false"><Plus/>{t.start}</Button>
    <span>{t.intro}</span>
  </div>;
  return <section className="gf-flow">
    <div className="gf-heading">
      <h2>{model.editing ? (model.lang === 'zh' ? '配置身份和组件' : 'Configure identity and components') :
        existing ? t.existing : t.start} {existing && <code>{existing}</code>}</h2>
      {!retry && <Button variant="ghost" disabled={busy} onClick={model.close}><X/>{t.close}</Button>}
    </div>
    {model.editing ? <Selection model={model}/> : retry ? <StatusMark>{t.reconcile}</StatusMark> : <>
      {!existing && <div className="gf-options">
        <Button variant="outline" aria-pressed={managed} disabled={busy} onClick={() => model.choose(true)}><Server/>{t.managed}</Button>
        <Button variant="outline" aria-pressed={!managed} disabled={busy} onClick={() => model.choose(false)}><Activity/>{t.heartbeat}</Button>
      </div>}
      {!managed ? <p>{model.hasInstaller ? t.heartbeatInfo : t.noInstaller}</p> : <>
        <Selection model={model}/>
        {model.panelFirst ? <Guide t={t} model={model}/> : <div className="gf-steps">
          <article data-slot="card"><h3>{t.first}</h3><Guide t={t} model={model}/></article>
          <article data-slot="card"><h3>{t.second}</h3>
            <p>{t.instructions}</p>
            {model.ambiguous && <StatusMark tone="error">{t.ambiguous}</StatusMark>}
            <StatusMark tone={pairingFailed ? 'error' : selected ? 'ready' : 'waiting'}>
              {pairingFailed ? t.failed : selected ? t.selected + ' · ' + selected.slice(-12) : pending ? t.available + ' · ' + pending : t.waiting}
            </StatusMark>
            <p>{t.empty}</p>
            <Button variant="outline" disabled={busy} onClick={model.refresh}><RefreshCw/>{t.refresh}</Button>
          </article>
        </div>}
        {!existing && <Button variant="ghost" disabled={busy} onClick={() => model.switchMethod(!model.panelFirst)}>
          {model.panelFirst ? t.advanced : t.direct}
        </Button>}
      </>}
    </>}
  </section>;
}

// The native Console owns authentication, writes, recovery, delivery and polling.
// Only session-scoped reads use Query. No credential or code enters its cache.
const host = document.getElementById('enrollment');
const root = createRoot(host);
const client = new QueryClient();
host.update = model => {
  if (!model) { client.clear(); root.render(null); return; }
  root.render(<QueryClientProvider client={client}><Enrollment key={model.epoch} model={model}/></QueryClientProvider>);
};
