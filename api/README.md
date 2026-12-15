# First enrollment / 首次纳管

[OpenAPI 3.1](enrollment.openapi.yaml) · [Operator client](operator.mjs) · [Console](../console-ui/README.md) · [Release](../docs/PRESENCE.md)

## 面板先签码 / Panel first

新下位机默认先在面板选名称、身份和组件，签发后在目标机可信 root 工作目录下载并运行 `guide.entry_url` 所指的 HTTPS 脚本。脚本绑定部署域名，校验客户端和引导文件，只要求输入一次分组短码。前四位定位票据，后六位验证，每张票据十分钟有效，五次错误后锁定。首次下载依赖可信 HTTPS 来源。不得在共享可写目录运行。已注册节点使用配置入口，不运行新机脚本。

For a fresh node, call `issueEnrollmentTicket({mode:'panel_first', label, selection, attempt_id:crypto.randomUUID()})`. Keep this intent for retries. Run the HTTPS entry from a trusted operator directory using Linux, a root TTY, systemd, Python 3.10+ and trusted CAs. Enter the grouped code once. Its first four characters locate the ticket and the final six verify it. Five failures lock the ticket. Expiry is ten minutes. The initial HTTPS download is the trust anchor. This mode cannot rebind an existing identity or authorize providers. The device-first procedure below remains available for advanced pairing.

### 重复运行 / Re-running the entry

已注册主机再次运行固定入口时，客户端只读检查本机登记来源、安装文件摘要、已启用且运行的定时器，以及最近 180 秒内一次成功的上报服务退出。符合时输出 `GF_ENROLL_UNCHANGED` 并返回 0，不输码、不重新领取、不升级、不重启。域名不符、残缺、升级中或近期上报无法确认时返回非零，核对原节点后按原身份恢复。面板的最新接收时间和组件需另行核对。

On a repeat run, a matching local origin, intact install manifest and files, enabled active timer and successful one-shot exit within 180 seconds produce `GF_ENROLL_UNCHANGED` and exit 0. No prompt, claim, upgrade or restart occurs. A mismatch, partial install, pending upgrade or unconfirmed report returns nonzero. Reconcile the original identity before recovery. Verify server receipt and component state separately.

## 节点选择与回执 / Selection and status

按操作系统区分设备。此入口仅纳管 Linux 下位机，Windows 工作站为主控端。上报器、SSH、Tailscale、自动更新必选。Cloudflare Tunnel 默认勾选，K3s Agent 默认不勾选，两项可独立选择。旧配置仅在保存时转换，保留已有可选项。既有已领取节点可用 `setEnrollmentSelection(node_uid, selection, revision)` 补选，无需重发。冲突后重新读取节点。选择不授予控制权，也不安装组件。按本次票据与领取时间核对新心跳。短码输入时可见，终端录屏和旁观者可看到它。不要转发短码。

This entry manages Linux nodes only. The Windows workstation is the controller. Reporter, SSH, Tailscale and automatic updates are mandatory. Cloudflare Tunnel defaults on and K3s Agent defaults off. Both are independent options. Editing legacy preferences preserves optional choices on save. Existing claimed identities can set preferences with their current revision without reissuing. Reload on conflict. Selection confers no permissions and installs nothing. Match the current ticket and a report at or after its claim. Terminal input is visible to observers and recordings. Do not share the code.

## 操作员与目标机

1. 在已认证的操作员面板选择「添加节点」→「完全纳管下位机」。在开发环境可运行 `node --test test/enrollment-api.test.mjs` 验证无界面路径。服务地址在规范中使用保留的示例域名，接入时分别配置面板与节点源。面板登录沿用实例的 Access 或 Bearer 模式。
2. 只从可信面板取得命令，核对目标域名与两个发布摘要。仅支持无 OMV 的 Linux、root 交互终端、systemd、可信 CA、curl、sha256sum、mktemp 和 /usr/bin/python3 3.10+。命令在专用临时目录校验客户端，再将域名和预期引导摘要交给它。没有信任文件时只信任本次命令指定的单一源，不写入信任文件。已有策略必须允许该域名映射到自身。委托到其他域名的机器继续使用原有受信客户端。摘要不提供独立的发布者签名，面板失陷时不要执行。
3. 目标机保留随机秘密，面板仅收到摘要。核对末 12 位后选择唯一匹配项，填写名称并签发。在原终端输入短码，10 分钟内有效。过期、摘要改变或结果不明时，先在面板按原请求核对，已有节点按原 UID 重新配对，避免创建第二个身份。领取失败不自动重试。上报已在线只说明近期收到了心跳。SSH、网络入口和控制权限分别验收。
4. 无界面客户端由调用方提供认证传输，Access 部署仍需可验证的身份和精确 Origin。禁止将面板身份传到节点源。适配器不得自动重试写请求、跟随重定向、记录请求体、短码、领取证明或上报凭据。示例中的 `send` 接收标准 Request 并返回 Response，认证材料由外部注入。目标端交互配对仍然保留。

## Operator and target

On a trusted panel choose Add node → Fully managed lower node. Replace the two reserved example origins independently. The deployment selects Access or Bearer. The operator client accepts an authenticated Request → Response transport scoped to the panel. Access writes still require the exact Origin and a verified identity. Never forward panel credentials to the target, follow redirects, log secrets, or automatically retry writes.

Run the reviewed command only from a trusted operator source. Compare the origin and both digests with the release record. Use a Linux root TTY with systemd, trusted CAs, curl, sha256sum, mktemp and /usr/bin/python3 3.10+; OMV needs separate preflight. The command verifies a temporary client, which checks discovery and the host artifact before pairing. With no trust file it trusts only that origin for this run. Existing policy must map it to itself. Keep using the installed client for delegated domains. Digests cannot protect against a compromised panel.

Compare the final 12 characters and choose a unique match. Enter the six-character code in the original terminal within ten minutes. Reconcile an uncertain issue with the identical attempt. On expiry or rotation, pair again using the same node UID if created. Never retry an uncertain claim blindly. The host stage installs the reporter only. Check SSH, providers and control independently. To roll back, restore the previous Worker and matching assets together. Discard pending pairings after rotation. No state migration or node removal is needed.

```js
import {createEnrollmentOperator} from './operator.mjs';
const api = createEnrollmentOperator(panelOrigin, send);
const guide = await api.getManagedEnrollmentGuide();
// Present guide.command on a trusted terminal. Wait for the target's matching ID.
const pairs = await api.listManagedEnrollmentRequests();
// An operator selects the complete ID after comparison. Preserve this intent for reconciliation.
const selection = {identity: 'linux', components: guide.selection_options.defaults};
const intent = {label, request_id: selectedId, attempt_id: crypto.randomUUID(), selection};
const delivery = await api.issueEnrollmentTicket(intent);
// Show delivery.short_code once via a private channel. A replay returns null.
const node = (await api.listNodes()).find(item => item.node_uid === delivery.ticket.node_uid);
```

`node --test test/enrollment-api.test.mjs` validates schemas against the Worker using isolated state. The client never runs the command. Browser and Worker tests use synthetic inputs.
