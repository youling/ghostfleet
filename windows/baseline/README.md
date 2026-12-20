# Windows 基本纳管 / Windows baseline

适用于新版 Windows 工作站。实例方用可信管理包在管理员上下文中运行，普通用户桌面始终独立。短码只关联登记请求，不能签发系统权限。现有 Linux 引导脚本不适用于 Windows。

1. 验证目标机与控制设备各自已批准的 Tailscale 设备 ID。控制设备还要匹配角色标签、完整 MagicDNS 名称和唯一在线地址。默认检查自动更新，只有显式 EnsureAutoUpdate 才能开启并回读。缺少客户端或未登录时交回网络管理方。设备身份来自管理方，不能用本机发现结果自我授权。
2. 实例方用系统 OpenSSH、管理公钥和来源受限的防火墙规则启用 sshd，检查开机自启、故障恢复、主机公钥和有效规则。连接使用经验证的完整 MagicDNS 名及已独立固定的主机密钥。地址漂移时重新核验，不放大网段。另从批准的控制机验收允许连接及未经授权的连接被拒绝。
3. 在普通用户已登录会话验收桌面。Cloudflare 是可选救援通道，诊断组件按需选用。主机、桌面、救援及异机收件的状态分别报告。任何一项在线都不能代表全部纳管通过。

## 安全日志 / Security events

运行 `pwsh -NoProfile -File windows/baseline/Read-FleetSecurity.ps1 -Minutes 60`，只读本机。登录成功/失败、显式凭据、特殊权限分配、审计策略、用户或组变动、服务安装、日志服务停止和日志清除按事件 ID 计数。OpenSSH 仅识别标准 payload，其余记作 SSH_OTHER。任一查询在窗口内出现至少五次失败时提示复核，不能仅凭次数断定入侵。4672 也会出现在正常特权登录。默认每组最多 500 条，TRUNCATED 时缩小窗口。UNKNOWN、DISABLED、NO_MATCH 均不能证明没有滥用。

`events.xml` 是供 Windows 事件转发订阅使用的筛选条件。未安装订阅、未启用 WinRM、未修改审计策略。先核实目标审计策略和 OpenSSH 事件通道，再让独立收集端确认来源、订阅心跳、缺口和受控样例。转发的是含账号、地址等敏感信息的原始事件，只能进入受权限、保留期和删除保护约束的私有接收端，不进面板或 GitHub。主机日志无法覆盖每条命令，也无法证明控制面执行主体。

## English

Use an administrator-approved bundle and keep the signed-in desktop unprivileged. A short code binds registration only. Use an already admitted Tailscale client with automatic updates. Bind the expected local device ID and the unique online controller ID, role tag and full MagicDNS name. Only the current verified IPv4 address may scope the Windows firewall. The instance owner configures native OpenSSH, pins the host key independently and verifies both allowed and denied connections. Report SSH, desktop and remote evidence independently. Cloudflare recovery and diagnostics are opt-in.

Run the command above for a bounded local summary. Unknown access, disabled channels, incomplete reads and empty results are not a clean bill of health. Five failures within a query window signal a review. Privilege assignment can be normal. The XML is a Windows Event Forwarding query, not an installed subscription. Raw events must stay in restricted private storage. Verify auditing policy, source identity, collector heartbeat, gaps and remote delivery separately. No remote management service, collector or policy is enabled by the reader.

Test with `pwsh -NoProfile -File windows/baseline/test.ps1`. No network or system changes are required.
