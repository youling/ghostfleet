# 架构复核与验收用例 / Architecture review and acceptance cases

2026-12-25，北京时间。基于[主干 12d0646](https://github.com/youling/ghostfleet/commit/12d06469247983ad725dc38dd18179c3d10bf1dc)和下列固定候选。先读[按能力选版本](../DELIVERY.md)，再按故障选用例。[架构师记录](https://github.com/youling/ghostfleet/issues/3#issuecomment-8045102570)保留复用决策、Windows 与签名更新的一手资料。本文是验收建议，实际放行看原工单、授权和现场回执。

## 掉线后能否重试

| 丢失的响应 | 可恢复的事实 | 下一步和反例 |
| --- | --- | --- |
| [#158](https://github.com/youling/ghostfleet/issues/158) 首次签码 | [主干签发](https://github.com/youling/ghostfleet/blob/12d06469247983ad725dc38dd18179c3d10bf1dc/src/control-plane/presence.js#L77-L100)每次生成新票。省略 UID 会创建新身份，指定原 UID 重新签发会重置上报凭据。[#188 候选](https://github.com/youling/ghostfleet/blob/578223232182a08d2af3288b7edd33e748324b43/src/control-plane/presence.js#L218-L238)对支持的模式查找原 `attempt_id`。 | 模拟提交后丢响应。主干不要盲重发。候选用原意图查回同一身份，短码不再返回，换选择应冲突。无法恢复短码时由操作者明确处理原票。再按 [#163 的版本差异](https://github.com/youling/ghostfleet/issues/158#issuecomment-8044882571)检查稳定复跑与修复后的退出码。 |
| [#187](https://github.com/youling/ghostfleet/pull/187) 调整接单上限 | [计划器](https://github.com/youling/ghostfleet/blob/e3130aa1603f9b70bddd1373db91e8d2587cffab/runner/arc/admission.py)只计算补丁，远端可能已经改变。 | 站点唯一写者在锁内重读集群、池 UID、resourceVersion、授权代次、停接意图和实际值。换 UID 或授权过期时不能沿用旧计划。API 失联时保留意图并告警，不声称已经停接。 |
| [#171](https://github.com/youling/ghostfleet/issues/171) 固定作业启动 | [#189 离线协议](https://github.com/youling/ghostfleet/blob/b5590d1b2f75ed916afb31e3d87932ed984dac3c/windows/fixed_job/README.md)由受信适配器绑定节点、操作、规格和 generation。 | 观察身份仅查状态和结果。已派发后失联沿原键查回。缺预约证据标为 `UNKNOWN`，禁止自动再投。取消请求、进程退出和清理各自读回。 |

**Worker 的边界。** [当前适配器](../../src/adapters/cloudflare/worker.js)将全局快照保存在同一个对象的单个键上。[平台自动重试](https://developers.cloudflare.com/durable-objects/best-practices/automatic-retries/)区分未送达、送达不明和可重复方法。入口调用者重发是新请求。保留事务内的本地状态变更，不给混合读写的 `fetch` 整体标记 `retryable`。验收时分别模拟提交前失败、提交后响应丢失和调用方再次提交。

[配置](../../wrangler.jsonc)声明 SQLite 后端。[上游限额](https://developers.cloudflare.com/durable-objects/platform/limits/)按后端区分，SQLite 的单键与值合计上限为 8 MB，旧 KV 后端单值为 128 KiB。用合成的历史票据、节点和上报样本测量实际存储、读写延迟及失败后的原状态。先证明是否需要分拆，再决定是否迁移。清理历史票据时要保留约定查回期内的去重依据。

## Runner 停接后如何判断

[主干模板](../../runner/arc/scale-set.yaml)仍为 0/2。[#174](https://github.com/youling/ghostfleet/pull/174) 固定 [Runner 2.339.1](https://github.com/actions/runner/releases/tag/v2.339.1)。以下是 [#169 和 #187 组合验收](https://github.com/youling/ghostfleet/pull/187#issuecomment-8045052840)的判断顺序，适用于拟停接或首次零容量安装的池。

```mermaid
flowchart TD
  A["指定集群与池的最新读回"] --> B{"显式整数 0/0？"}
  B -->|否或未知| C["停接未确认<br/>查渲染、身份与写回"]
  B -->|是| D{"ARC 报 Outdated？"}
  D -->|是| E["维持停接<br/>核对被拒绝的规格"]
  D -->|明确否| F{"任务和临时资源已清空？"}
  D -->|未知| U["补取状态<br/>不自动复开"]
  F -->|否或未知| U
  F -->|是| G["记为已排空<br/>启用另核授权与就绪"]
```

图为 `DERIVED`。箭头表示所需证据，所有分支均无写操作。文字等价步骤如下。改变 chart、路由、安装器或恢复合同时，复核本图及判断步骤。图中每项结论只针对同一次采样的原池。

1. **验最终对象。** [HA 值](https://github.com/youling/ghostfleet/blob/ec9220594d16826207703e0ebbb57043182ba752/runner/arc/ha_pool.py#L84)经[命令行覆盖](https://github.com/youling/ghostfleet/blob/ec9220594d16826207703e0ebbb57043182ba752/runner/arc/runner2.sh#L57)可把 0 变成 1。[ARC 0.15.1 模板](https://github.com/actions/actions-runner-controller/blob/23159a8e2d70ca4cece740fe43a8d9eb0c2818de/charts/gha-runner-scale-set/templates/autoscalingrunnerset.yaml#L140-L161)按类型输出容量，[上限缺省值](https://github.com/actions/actions-runner-controller/blob/23159a8e2d70ca4cece740fe43a8d9eb0c2818de/controllers/actions.github.com/resourcebuilder.go#L140-L162)为 `math.MaxInt32`。分别检验安装、升级，覆盖三种路由和各站点。独立拒绝缺字段、字符串零和上限 1，不能拿相同入参生成期望值。
2. **验控制器阶段。** [Outdated 分支](https://github.com/actions/actions-runner-controller/blob/23159a8e2d70ca4cece740fe43a8d9eb0c2818de/controllers/actions.github.com/autoscalingrunnerset_controller.go#L783-L809)保留对象但停止 Listener 并压低副本。若原 EphemeralRunnerSet 仍在，仅改容量不能修复拒绝的 Runner 规格。按[恢复条件](https://github.com/actions/actions-runner-controller/blob/23159a8e2d70ca4cece740fe43a8d9eb0c2818de/controllers/actions.github.com/autoscalingrunnerset_controller.go#L449-L487)复核，重新观察 Listener。保留人工暂停意图，跨重启也不能自行打开。
3. **验实际排空。** [0/0](https://docs.github.com/en/actions/how-tos/manage-runners/use-actions-runner-controller/deploy-runner-scale-sets)阻止按新任务创建 Runner Pod。记录在途任务终态、临时 Runner 及其资源回收。用[上游升级中取消任务的报告](https://github.com/actions/actions-runner-controller/issues/4736)设计回归样本，本仓未复现。区分同版重配和控制器、CRD 跨版本升级。

[GitHub.com 当前说明](https://docs.github.com/en/actions/reference/runners/self-hosted-runners)给关闭自动更新的 Runner 规定新版发布后 63 天的更新窗口，关键安全更新可提前停止分配。复核目标服务和实际运行版本，不将该数字写死为通用放行期。继续用 ARC 管理 Kubernetes 池，暂不引入第二个 Scale Set Client。临时 Runner 的诊断日志在销毁前交授权方保留。[公开 PR](https://docs.github.com/en/actions/reference/security/secure-use)沿用本仓托管 CI。

## 按能力补齐独立证据

| 原入口 | 上游经验 | 留给原责任线的最小验收 |
| --- | --- | --- |
| [#64](https://github.com/youling/ghostfleet/issues/64) 控制器与链路 | [Tailscale 变更](https://tailscale.com/changelog)和[字段恢复事件](https://status.tailscale.com/incidents/01K76ZVEFT538NWXK0XJFKT2HD)说明 `lastSeen` 存在性可变。[Tunnel 健康](https://developers.cloudflare.com/tunnel/observability/)只覆盖连接器到边缘。 | 兼容在线且有或无时间戳。缺明确连接证据记未知。验证连接器健康但源站不可用的样本。区分网络准入、主机身份、用户认证和实际操作。[Tailscale SSH](https://tailscale.com/docs/features/tailscale-ssh)会接管来自尾网的 22 端口，必须辨认实际服务。 |
| [#36](https://github.com/youling/ghostfleet/issues/36) 文件恢复 | [SFTP 续传](https://man.openbsd.org/sftp.1)假定已有部分与源文件一致。[主机密钥更新](https://man.openbsd.org/ssh_config.5)有已信任密钥及客户端配置条件。 | 用匹配和不匹配的半文件分别验证恢复、最终摘要和清理。保留原有八路径小文件证据，单验目录、权限、中断和大文件。重装换钥先独立核验。 |
| [#167](https://github.com/youling/ghostfleet/issues/167)、[#179](https://github.com/youling/ghostfleet/issues/179) 换口与 DNS | [Linux DNS 说明](https://tailscale.com/docs/reference/linux-dns)指出 DHCP 与解析器之间可能争写配置。[Services 排空](https://tailscale.com/docs/features/tailscale-services)允许原连接自然结束。 | 先辨认 DNS 由谁维护。租约前后、逐口重新解析完整 MagicDNS 名，再用新连接核对主机密钥和服务证书。已有连接、服务虚拟地址不证明原节点可达。 |
| [#177](https://github.com/youling/ghostfleet/issues/177) 离线安装 | [条件导入](https://docs.k3s.io/installation/airgap)可跳过未变的归档，已清理的镜像可能仍缺失。[仓库回退](https://docs.k3s.io/installation/private-registry)依赖登记范围。[节点间镜像共享](https://docs.k3s.io/installation/registry-mirror)会改变私有镜像可见范围。 | 首纳、重装各测目标已命中、缓存部分命中、同名错摘要、归档未变但镜像被清理。按[完整步骤](https://github.com/youling/ghostfleet/issues/177#issuecomment-8045052501)分别记录下载来源与字节数、暂存复验、平台摘要和断网运行。 |
| [#184](https://github.com/youling/ghostfleet/issues/184) 原身份恢复 | [K3s 节点密码](https://docs.k3s.io/architecture)另有生命周期。[节点心跳](https://kubernetes.io/docs/reference/node/node-status/)和[投票多数](https://docs.k3s.io/datastore/ha-embedded)回答不同问题。 | 按[候选恢复合同](https://github.com/youling/ghostfleet/blob/578223232182a08d2af3288b7edd33e748324b43/docs/REINSTALL.md)核对 UID、新启动、逐端点身份和新鲜结果。另核集群身份、Node UID、Lease 推进与投票成员。异机[恢复快照](https://docs.k3s.io/cli/etcd-snapshot)需要原 server token，由原保管方独立验证。 |
| [#188](https://github.com/youling/ghostfleet/pull/188) 定时更新 | [systemd.timer](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html)的 `Persistent` 补跑适用于日历计时，258 加入的 `RandomizedOffsetSec` 用于日历错峰。[当前候选](https://github.com/youling/ghostfleet/blob/578223232182a08d2af3288b7edd33e748324b43/linux/presence/update.py)按服务退出后间隔和随机延迟调度。 | 保留单次执行。覆盖慢执行、频繁重启、时钟不可信、签名文件和索引跨代、过期和同版续签。[reporter 索引](https://github.com/youling/ghostfleet/blob/578223232182a08d2af3288b7edd33e748324b43/docs/PRESENCE-MAINTENANCE.md)的 24 小时有效期上限仅适用于该线。记录正在运行的字节和回退结果。 |
| [#171](https://github.com/youling/ghostfleet/issues/171) Windows | [系统级更新](https://github.com/youling/ghostfleet/blob/b5590d1b2f75ed916afb31e3d87932ed984dac3c/windows/MANAGED.md)和[已登录用户桌面](https://github.com/youling/ghostfleet/blob/b5590d1b2f75ed916afb31e3d87932ed984dac3c/windows/PILOT.md)分开。更新用 `IgnoreNew` 防重入，重叠触发可能被跳过。[进程归属](https://github.com/youling/ghostfleet/blob/b5590d1b2f75ed916afb31e3d87932ed984dac3c/windows/fixed_job/job_tree.py)决定关闭最后句柄的作用范围。 | 测跳过一次触发后的最后成功时间、用户退出、监控进程中断、后代清理和相同作业查回。身份绑定、投递、版本和回退分别取证。 |

**发行与治理。** 按[构建证明](https://docs.github.com/en/actions/concepts/security/artifact-attestations)验证产物来源，再独立验证签名渠道、单调版本、时间窗和回读。借鉴 TUF 的分权和过期检查，不迁移信任根。用 [GitHub 原生父子工单](https://docs.github.com/en/rest/issues/sub-issues)记录工作拆分，依赖、代码祖先和授权分别核验。历史 PR 的保管及回退责任保持不变。

**版本观察。** 本轮核对了 [OpenSSH 10.6](https://www.openssh.org/releasenotes.html)、[Tailscale 1.106.7](https://github.com/tailscale/tailscale/releases/tag/v1.106.7) 与 [cloudflared 2026.12.2](https://github.com/cloudflare/cloudflared/releases/tag/2026.12.2)。逐机核对平台和实际版本。[cloudflared 支持窗口](https://developers.cloudflare.com/tunnel/downloads/)按最近发行回溯一年，[2027 年平台变更](https://developers.cloudflare.com/changelog/post/2026-09-18-cloudflared-architecture-deprecation/)涉及 32 位 Windows 和 Intel macOS。现有 Windows x64 候选不在该项范围。本次未变更任何安装计划。

## 一次性 OCI 与只读授权

[原问题和产品答复](https://github.com/youling/ghostfleet/issues/11#issuecomment-8045036002)列出 OCI 规范、nerdctl 版本和完整边界。主干未交付固定 OCI 入口。普通 OS 作业保留原权限，已有单机实例可评估 rootless 运行时，已有集群可评估固定模板。面板仅投影主体获准发现的操作。第一份合成样本固定平台 manifest、配置、非 root 用户、参数和配额，禁用外网、外部数据卷与凭据。

- [单副本 Job](https://kubernetes.io/docs/concepts/workloads/controllers/job/)仍有重复启动的可能。先持久化预约与规格绑定，再由执行端在产生副作用前去重。重启后核对执行计数、取消、终态和清理。用[受限 Pod](https://kubernetes.io/docs/concepts/security/pod-security-standards/)和[最小服务账号](https://kubernetes.io/docs/concepts/security/service-accounts/)，另证[网络策略](https://kubernetes.io/docs/concepts/services-networking/network-policies/)实际生效范围。
- [浏览器 OAuth 后端模式](https://www.rfc-editor.org/rfc/rfc10017.html#section-6.1)、[授权范围与刷新](https://www.rfc-editor.org/rfc/rfc9700.html)、[撤销传播](https://www.rfc-editor.org/rfc/rfc7009.html)留给单独获准的运行侧。本人授权、接收者鉴权、过期清理各有证据。普通日志只留状态和无取件权的引用。未授予新的执行或数据访问权。

## English handoff

Use [delivery by capability](../DELIVERY.md) for source selection. These cases describe proposed acceptance work. The release owner retains signing and rollout authority.

- Recover lost replies from the original identity and reservation. Main can issue a new ticket on retry. Test candidate replay separately. Leave ambiguous dispatch unresolved until the original receipt is available.
- For paused ARC pools, verify both rendered integers, inspect the controller phase and account for running jobs and cleanup. An outdated pool needs its rejected runner specification checked. Reopening requires current authority and fresh observations.
- Recheck each uplink after lease renewal. Validate provider connection, host identity, SSH access, runtime image availability, cluster membership and task completion independently. Test Windows desktop exit separately from machine maintenance.
- Keep sensitive results and credentials out of ordinary logs. No general OCI job service, new runtime or OAuth grant is delivered here.
