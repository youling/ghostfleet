# 阶段交付 / Staged delivery

## 当前恢复入口

**按要验收的能力选源码。** 主干、发布候选、实例回执分别核对。[#11](https://github.com/youling/ghostfleet/issues/11) 持有产品决策与现场记录，[#3](https://github.com/youling/ghostfleet/issues/3) 持有架构裁决。此页为 `DERIVED` 导航，2026-12-25 核对至 [主干 3b44fa7](https://github.com/youling/ghostfleet/commit/3b44fa7bd8555d450f8b70bc5a006124dd5bc9a1)。主干、PR 提交或合同变化时，先查原始记录和 Git 祖先，再更新本页与[责任图](ARCHITECTURE.md)。历史回执只沿固定来源复用。

| 要解决的问题 | 从哪里读 | 还需要什么证据 |
| --- | --- | --- |
| 主干有什么 | [v1 运维](PRESENCE.md)、[原生远控](REMOTE_ACCESS.md)、[#181](https://github.com/youling/ghostfleet/pull/181) 和 [Runner](../runner/README.md) | [#174](https://github.com/youling/ghostfleet/pull/174) 更新镜像固定值到 2.339.1。核对实际渲染值、接单与回退。主干模板仍为 `minRunners: 0`、`maxRunners: 2`。 |
| 新机怎么加入 | [#158](https://github.com/youling/ghostfleet/issues/158) → [#159](https://github.com/youling/ghostfleet/pull/159) [入口合同](https://github.com/youling/ghostfleet/blob/42b82967a87466ceaeb427204349536256ae9dce/api/README.md)。按 [#160](https://github.com/youling/ghostfleet/issues/160) 客户端下载、[#161](https://github.com/youling/ghostfleet/issues/161) 身份和组件、[#162](https://github.com/youling/ghostfleet/issues/162) 签码次序、[#163](https://github.com/youling/ghostfleet/issues/163) 复跑分别验收 | 下载通过后仍要验证新机首报、所选能力与无副作用复跑。先裁决下方退出码差异。 |
| 空盘如何找回原节点 | [#184](https://github.com/youling/ghostfleet/issues/184) → [#185](https://github.com/youling/ghostfleet/pull/185)、[#186](https://github.com/youling/ghostfleet/pull/186)、[#188](https://github.com/youling/ghostfleet/pull/188) 的[恢复步骤](https://github.com/youling/ghostfleet/blob/578223232182a08d2af3288b7edd33e748324b43/docs/REINSTALL.md)。另对照 [#154](https://github.com/youling/ghostfleet/pull/154) | [原生方式曾恢复一台](https://github.com/youling/ghostfleet/issues/11#issuecomment-7530572832)。产品路径还须按同一 UID、本次启动、当前 `rejoin.id` 逐口取证。丢回执先查原记录。 |
| 网络与离线安装 | [#181](https://github.com/youling/ghostfleet/pull/181) 进入 main，[#182](https://github.com/youling/ghostfleet/pull/182) 进入 [#159](https://github.com/youling/ghostfleet/pull/159)。[维护回执](https://github.com/youling/ghostfleet/issues/11#issuecomment-7913884372)列出不同验证对象 | [#167](https://github.com/youling/ghostfleet/issues/167) 按[每个上联](https://github.com/youling/ghostfleet/blob/578223232182a08d2af3288b7edd33e748324b43/docs/UPLINKS.md)验证切换。[#177](https://github.com/youling/ghostfleet/issues/177) 在首装与重装实际消费[已验证缓存](K3S_ASSETS.md)。[#179](https://github.com/youling/ghostfleet/issues/179) 在 DHCP 更新后读回 SSH 与集群身份。 |
| Windows 可以验收哪一部分 | [#171](https://github.com/youling/ghostfleet/issues/171) → [#189](https://github.com/youling/ghostfleet/pull/189) [用户桌面](https://github.com/youling/ghostfleet/blob/b5590d1b2f75ed916afb31e3d87932ed984dac3c/windows/PILOT.md)和[机器维护](https://github.com/youling/ghostfleet/blob/b5590d1b2f75ed916afb31e3d87932ed984dac3c/windows/MANAGED.md) | 分别验证普通用户退出、固定作业原键恢复、可信设备绑定、签名投递、运行版本和回退。桌面成功不能授权机器级任务。 |
| K3s 和 Runner 如何整合 | [#157](https://github.com/youling/ghostfleet/pull/157) 处理工作负载 DNS。[#169](https://github.com/youling/ghostfleet/pull/169) 处理多池路由，[#187](https://github.com/youling/ghostfleet/pull/187) 处理接单。[两者组合评审](https://github.com/youling/ghostfleet/pull/187#pullrequestreview-6500523744) | [HA 渲染层](https://github.com/youling/ghostfleet/blob/ec9220594d16826207703e0ebbb57043182ba752/runner/arc/ha_pool.py)会设置 `maxRunners = 1`。先解决脚本冲突，再独立验证所有模式在安装和升级时最终为 0/0。按原授权另测目标池开启与排空。 |

### 版本与现场依赖图

从左向右读，框内箭头也表示祖先关系。实线表示选定头之间的 Git 祖先关系，中间可省略提交。只列有关路径，省略公共祖先。图不表示 PR 的目标分支、合入顺序或现场放行。源码来源是表中 PR 及下列固定记录，现场依赖见各表最后一列。

```mermaid
flowchart LR
  H["#141 → #142 → #143"] --> O["#147 → #148"]
  O --> Q["#150 quorum"]
  O --> T["#151 TS 身份"]
  A["#133 与 #134"] --> S["#135 HOLD"]
  A --> W["#145 兼容"] --> P["#149 配对"]
  A --> L["#155 → #159"]
  L --> R["#183 → #185 → #186"] --> B["#188 Linux 包"]
  K["#181 维护"] --> M["main 含 #174"]
  K --> D["#187 接单"]
  K --> U["#189 Windows"]
```

- **两处容易误读的关系。** [#155](https://github.com/youling/ghostfleet/pull/155) 的目标分支指向 #135，但 `99d3d726` 不是 `1ff40218` 的祖先。[#189](https://github.com/youling/ghostfleet/pull/189) 也未包含 [#170](https://github.com/youling/ghostfleet/pull/170) → [#172](https://github.com/youling/ghostfleet/pull/172) 的头。[#156](https://github.com/youling/ghostfleet/pull/156) 诊断、[#166](https://github.com/youling/ghostfleet/pull/166) 桌面和 [#173](https://github.com/youling/ghostfleet/pull/173) 基线各自对照 #189 的文件、消费者和回退。#173 与主干的 CI 文件有冲突。相似功能不自动替代原 PR。
- **不同提交的版本号。** [组合试验 515e5a6](https://github.com/youling/ghostfleet/commit/515e5a6c5ace69843a3114f53a26006e71037880) 的 1.1.6 只指 reporter。它既非 main 也非 #159 的头。[#188](https://github.com/youling/ghostfleet/pull/188) 的 [包版本](https://github.com/youling/ghostfleet/blob/578223232182a08d2af3288b7edd33e748324b43/linux/VERSION) 为 1.1.0，[reporter](https://github.com/youling/ghostfleet/blob/578223232182a08d2af3288b7edd33e748324b43/linux/presence/common.py) 为 1.1.8。安装、运行、配置、上报分别读回，不按两个版本的大小推断升降级。
- **复跑语义发生变化。** [#159 的实测](https://github.com/youling/ghostfleet/issues/163#issuecomment-7746373045)验证同源、安装完整、定时器正常且 180 秒内上报成功时只读返回 `GF_ENROLL_UNCHANGED` / 0。[#183](https://github.com/youling/ghostfleet/pull/183) 至 [#188 合同](https://github.com/youling/ghostfleet/blob/578223232182a08d2af3288b7edd33e748324b43/api/README.md) 将本机阶段完成改为 `GF_ENROLL_PARTIAL` / 3，并可能补齐更新器。3 应转控制端核验，1 表示入口失败。不得自动重领短码。用同一健康样本与缺更新器样本对比写入、退出码和旧调用者处理，再裁决兼容方式。

### 现场下一步与证据边界

| 验收范围 | 可复用的证据 | 还缺什么 |
| --- | --- | --- |
| 0.3.0 渠道与迁移 | [RC3 隔离签名、定时拉取及无变化复跑](https://github.com/youling/ghostfleet/issues/11#issuecomment-7226796703)，[兼容 Worker 与组合复核](https://github.com/youling/ghostfleet/issues/11#issuecomment-7260841368) | 授权渠道、固定制品、真实限流恢复、同一 DO 与 UID 的单写者切换、救援、回退和消费者读回。#145 与 #147 分别固定源码联测。 |
| 配置管理 | [#147 一台机器的受限灰度](https://github.com/youling/ghostfleet/issues/11#issuecomment-7241582176)覆盖普通账户合成文件、锁、幂等、独立读回和回退 | [投影](https://github.com/youling/ghostfleet/blob/59c89ececcb5f86a5b55fcc16e3d9dd14c87d169/config/management/README.md)与发行包分别核对。该试验不覆盖系统管理、其它机器或正式发行。 |
| 原生传输与身份 | [#36](https://github.com/youling/ghostfleet/issues/36) 八条路径各有 64 KB SFTP 往返回执。[#64](https://github.com/youling/ghostfleet/issues/64) 留有历史 A09 失败记录 | 大文件、目录、权限和续传分别测试。按**现行**策略核对来源、账户和允许或拒绝的预期。管理员消费、撤销和恢复单独验证。[#69](https://github.com/youling/ghostfleet/issues/69) 只追原 attempt 和资源归属。 |
| 集群 | [#148](https://github.com/youling/ghostfleet/pull/148) 读观测，[#150](https://github.com/youling/ghostfleet/pull/150) 增加控制面证据，[#151](https://github.com/youling/ghostfleet/pull/151) 绑定网络身份。[隔离来宾](https://github.com/youling/ghostfleet/issues/11#issuecomment-7218509279)有工作负载回执 | 分开核对节点启动、Lease 推进、投票成员与多数、实际负载和恢复。公用产品可不接 K3s。缺少某项证据仅影响依赖它的判断。 |

### 0.3.0 RC3 固定来源

[统一安装合同](https://github.com/youling/ghostfleet/issues/11#issuecomment-7218722415)与[架构复核](https://github.com/youling/ghostfleet/pull/143#pullrequestreview-6091711303)限定以下范围。候选仍按原渠道授权，冻结字节不随导航改写。

| 分支角色 | 精确来源 | 状态与恢复方式 |
| --- | --- | --- |
| RC1 审计基线 | [#141](https://github.com/youling/ghostfleet/pull/141) · `943ad828e09c58b85fa095361018fd97722913c6` | 冻结源码与原审计材料，Draft。 |
| RC2 返修基线 | [#142](https://github.com/youling/ghostfleet/pull/142) · `99f33081b5af806da0032a8f91466443e8eb3535` | RC1 的后继，源码候选已接受，Draft；原制品不可覆盖。 |
| RC3 统一安装器 | [#143](https://github.com/youling/ghostfleet/pull/143) · `4b2a039dc6bce169d8b00ecd34736017df1732db` | RC2 的后继，`0.3.0~rc3`，Draft；[工头隔离回执](https://github.com/youling/ghostfleet/issues/11#issuecomment-7219492224)与[架构复核](https://github.com/youling/ghostfleet/pull/143#pullrequestreview-6091711303)分别说明证据。 |
| 旧纳管集成线 | [#135](https://github.com/youling/ghostfleet/pull/135) · `99d3d72655e405da60038c3514e50057c6f7c4e5` | HOLD，与 RC3 分叉；未被新版包含或宣布替代。 |
| 研究资料 | [#140](https://github.com/youling/ghostfleet/pull/140) · `b8d4a38edb7440a7331d4ddd9e9994848251300a` | 设计输入，不是独立待部署版本。 |

RC3 可执行源码与操作指针：[统一安装器](https://github.com/youling/ghostfleet/blob/4b2a039dc6bce169d8b00ecd34736017df1732db/nextgen/host/install.py)、[profile schema](https://github.com/youling/ghostfleet/blob/4b2a039dc6bce169d8b00ecd34736017df1732db/nextgen/install-profile.schema.json)、[操作手册](https://github.com/youling/ghostfleet/blob/4b2a039dc6bce169d8b00ecd34736017df1732db/docs/nextgen/OPERATIONS.md)、[候选架构](https://github.com/youling/ghostfleet/blob/4b2a039dc6bce169d8b00ecd34736017df1732db/docs/nextgen/ARCHITECTURE.md)。固定候选中的 `docs/nextgen/CURRENT.md` 仍是 R0–R6 / RC1 时期的恢复说明；本节与 #11 的更新回执提供后继导航，不改冻结发行字节。

### 旧线替代对账

祖先核对确认 #128–#134、#136–#139 的固定 HEAD 均在 #135 中；其中 #136 已合并到旧线，其余仍有开放候选入口。#135 不在 RC3 祖先链上。以下只完成源码/合同层面的映射，不能替代实例消费者和回退证据，也不自动关闭原 PR。

| 旧候选 | RC3 对应接缝或处置 | 尚不能据此宣布替代的部分 |
| --- | --- | --- |
| #128、#130、#132 同 UID、配对与 host bootstrap | 新邀请/profile、持久 pending 凭据、`enroll.py` 与统一 `install.py` | 旧短码/可信客户端、真实消费者及现役来源的切换和恢复。 |
| #129、#131 旧制品打包 | `release.py`、签名 APT、固定 bootstrap 与 reporter 制品 | 旧分发入口和仍被消费的固定摘要；新旧发行机制不能仅按功能名视为等价。 |
| #133、#138 私有 decision readback / retained pins | 新版节点/观察证据可供消费者对账 | 旧命名 service entrypoint、历史 pin 回读是否仍被私有 broker 使用；未取得替代证明。 |
| #134 Access 单登录 | 候选可复用上游 Access，应用仍检查各自角色凭据 | 旧自动打开 Console 的完整体验与真实消费是否需要迁移，不能由“支持 Access”推定等价。 |
| #137 自定义 reporter unit 映射 | v1 兼容与新版原生观察分别保留 | 真实自定义 unit 的配置和接管读回。 |
| #139 多 Controller 通用语义 | 已有后发裁决与候选角色表，本次主干导航同步 | 旧七文件分支仍留原证据；真实 Controller 及准入不由文档验收。 |
| #140 设计研究 | 固定 SHA 留作 ARCH-0 输入 | 研究资料不是发行载荷，不强制复制全部文件。 |

按[既有保留裁决](https://github.com/youling/ghostfleet/issues/11#issuecomment-7197717929)，只有消费者、回退与独立未完验收核清后，才能逐项提出关闭或退役。各子 PR 已进入 #135 只证明代码包含，不证明 #135 或 RC3 已交付相同现场能力。架构师负责裁决，原工头仅补其掌握的现场缺口。

### Current recovery summary

Start with the capability table and #11. Solid arrows show selected Git ancestors as of 2026-12-25. Check the exact commits again when the base, candidate or contract changes. #181 landed on main, #182 on #159. #174 pins Runner 2.339.1. The main template still allows two runners. Reconcile #169's HA override before relying on #187's zero-capacity installation. Verify final objects independently on both install and upgrade.

On a healthy host #159 returns 0 without a write. #183 through #188 can repair an updater and return 3 after the host stage. Check the original UID on the controller before retrying. Test existing callers against both cases. Reconcile device, boot, each access route, service version and advancing Lease independently. Confirm voting membership separately. Check #188's package (1.1.0) and reporter (1.1.8) independently. On Windows, user desktop results and machine maintenance require separate evidence.

RC3 has isolated signing and timer evidence. #147 has a bounded single-host file trial. Release approval, recovery, controller migration and real consumer acceptance remain separate. Retain #135 and the old sources until their consumers, outstanding checks and rollback paths are accounted for. The original plan below predates the #147 trial.

## 0.3.0 之后的配置管理规划 / Post-0.3.0 configuration-management plan

Human 已同意纳入 Ansible 配置管理方向，暂以 0.4.0 为规划目标。范围、责任与验证以 [#11 规划记录](https://github.com/youling/ghostfleet/issues/11#issuecomment-7227108988)为准。该路线独立于 0.3.0 的发布、迁移和现场验收。

- **配置与执行。** 获准控制端按需运行固定版本的 Ansible，复用已有 Profiles 和身份校验。实例 owner 维护实际清单、配置和授权。候选通用接缝沿用现有 UID、SSH 信任和结果读回。GhostFleet 继续负责自有安装和签名更新，每项受管配置由一个明确的 owner 写入。
- **首轮验证。** 先在可丢弃的原生 Debian 与 WSL Debian 上验证公共用户态基线及平台适配。Windows 保留原生应用、硬件、构建和调试。WSL 使用 Linux 文件系统承载工作树与热缓存，按权限明确的本机交换目录交接输入和产物。远端制品传输继续沿 [#36](https://github.com/youling/ghostfleet/issues/36)。
- **验收。** 核对目标后生成差异计划，经授权对单目标执行并读回实际状态，再复跑验证零差异和故障恢复。Windows 原生自动化、WSL 纳管和生产推广各自需要适用的实测证据。

The Human approved planning for Ansible-based configuration management, with 0.4.0 as the working target. [The decision and validation scope in #11](https://github.com/youling/ghostfleet/issues/11#issuecomment-7227108988) govern this work. The 0.3.0 release, migration and field acceptance proceed independently.

- **Configuration and execution.** An authorized controller runs a pinned Ansible version on demand and reuses existing profiles and target verification. Deployment owners retain the actual inventory, configuration and authorization. Candidate product integration reuses existing node UIDs, SSH trust and result readback. GhostFleet owns its installer and signed updates. Each managed configuration resource has a single writer.
- **Initial validation.** Prove the common userspace baseline and platform adaptations on disposable native Debian and WSL Debian. Windows keeps native apps, hardware access, builds and debugging. WSL keeps active worktrees and caches on its Linux filesystem and uses scoped local directories to exchange inputs and outputs. Remote artifact transport follows [#36](https://github.com/youling/ghostfleet/issues/36).
- **Acceptance.** Verify the target, plan the changes, apply to a single authorized target and read back actual state. Confirm a no-change rerun and test recovery. Windows native automation, WSL enrollment and production rollout each require applicable field evidence.

## 主干 v1 交付说明

以下保留 ADR004 的 M1–M4 基座流程，适用于 v1 的源码与现场证据解释；RC3 使用上方固定操作手册和现行 #11 合同，不照搬旧票据或安装命令。

### 1. 范围与用法 / Scope and use

交付当前最小产品：原生 SSH、薄面板、一次性注册和 systemd/journald 心跳。当前进度、责任人、精确候选与接受结论留在 #11 及其引用的原工单、PR 和实例回执。本页不复制动态状态，不新开父工单。沿既有授权和责任线执行；源码整合不自动扩大生产、凭据或系统级安装权限。

Deliver the current minimal product: native SSH, a thin panel, one-time enrollment and systemd/journald presence. Current progress, owners, exact revisions and acceptance remain in #11 and its linked original work, PRs and instance receipts. This page creates no parallel status register or parent work item. Use existing authority and ownership; source integration does not expand production, credential or system-installation authority.

每阶段完成即可交付其实际覆盖的能力。只解决具体缺口，不新增固定观察期、框架、数据库或命令执行面。已经接受的证据在版本和范围仍适用时复用；有变更就核对变更影响。真实节点、域名、provider 定位符、凭据及原始日志留实例 owner，公开记录只保留脱敏摘要。

Deliver each stage's proven capability when complete. Resolve concrete gaps without adding a fixed observation period, framework, database or command plane. Reuse accepted evidence while its revision and scope remain applicable; assess the actual effect of later changes. Keep real node/domain/provider locators, credentials and raw logs with the instance owner; public records contain sanitized summaries only.

### 2. 交付条件 / Delivery criteria

| 阶段 / Stage | 交付物 / Deliverable | 完成证据 / Completion evidence |
| --- | --- | --- |
| M1 源码整合 / Source integration | 在既有候选线整合已审实现，修正文档，形成实际发布源码 / Integrate the reviewed implementation on the existing candidate line, reconcile docs and identify release source | 最终 HEAD/tree、适用审查、对应 CI、构建结果与发布物摘要；旧命令面未恢复；普通合并按当前委托 / Final HEAD/tree, applicable review, matching CI, build and artifact digests; no restored command plane; ordinary merge under current delegation |
| M2 发布包与 origin / Release package and origins | 一个 Worker、既有 DO 身份、panel/node 两个 HTTPS origin、实例覆盖及回退点 / One Worker, retained DO identity, two HTTPS origins, instance overlay and rollback reference | 按 PRESENCE 构建与 dry-run；实际发布后回读版本/路由；panel 的 Access、Operator/Read 与 node origin 边界正负测；公开安装器实际字节摘要匹配 / Build and dry-run per PRESENCE; after deployment read back version/routes, verify panel Access/Operator/Read and node-origin boundaries, and match the served installer digest |
| M3 首节点可用 / First node usable | 一个已有原生传输的授权节点完成实际系统级安装和受保护浏览器首用 / Actual system installation and protected-browser first use on one authorized node with existing native transport | **核心首用验收**：受保护浏览器签发票据→固定哈希安装/同节点更新→系统级 DynamicUser/LoadCredential timer/oneshot 自动运行→连续真实 heartbeat，journald 无配置权限错误，并确认既有 SSH 保留。repair、revoke、回退及网络中断恢复作为独立韧性验收，不由一次成功心跳推定通过 / **Core first-use acceptance**: protected-browser ticket → pinned install/same-node update → system DynamicUser/LoadCredential timer/oneshot runs automatically → repeated real heartbeats, no credential-permission error in journald, and existing SSH preserved. Repair, revoke, rollback and network-outage recovery are separate resilience checks; a successful heartbeat does not imply they passed |
| M4 可复制与传输补齐 / Replication and transport completion | 相同发布物部署第二节点；CF 路径独立完成 / Reuse the same release on a second node; complete CF transport separately | 第二节点身份/凭据/服务/回退分别有证据；CF 按 ACCEPTANCE 单独验收，只有两路均通过才声明双路 / Separate second-node identity, credentials, service and rollback evidence; validate CF through ACCEPTANCE and claim dual-path access only when both paths pass |

M2 的 dry-run 是“发布包已准备”，真实版本和鉴权回读才支持“面板已发布”。M3 的核心交付是“首节点可用”：必须有真实系统级自动心跳与原生 SSH 保持证据；repair/revoke/rollback/网络中断恢复是独立韧性验收，须单独留证，不能由 happy path 代替。M3 首节点验收不证明第二节点或双路远控。M4 的第二节点复制与 CF 接线可以并行，CF 也可在源码确定后按原授权提前推进。CF 未完成时保留其未验收状态，不撤销已经成立的单路或面板交付。

M2 dry-run supports “release package prepared”; actual version and authorization readback support “panel released.” M3's core delivery is “first node usable”: require real systemd-triggered heartbeats and preserved native SSH. Repair, revoke, rollback and network-outage recovery are separate resilience checks that need their own evidence; do not infer them from the happy path. M3 first-node acceptance does not prove a second node or dual-path remote control. M4 replication and CF work may proceed in parallel; CF may start once source is established and existing authority permits it. Pending CF acceptance does not invalidate proven single-path or panel delivery.

### 交付依赖图 / Delivery dependency diagram

图源是本节与 ADR004。实线表示前置依赖，虚线表示各分支独立回写证据；均不表示已经完成，也不要求所有分支同时完成后才记录交付。首节点首用与后续韧性验收分开表达；CF 分支独立于面板首用，汇总时分别陈述已证明的范围。

This section and ADR004 are the diagram sources. Solid edges are prerequisites; dashed edges are independent evidence writebacks. Neither means completion, and recording a delivered scope does not require all branches to finish together. First-node core acceptance and later resilience checks are separate; CF is independent of panel first use. The receipt distinguishes each proven scope.

```mermaid
flowchart TD
  Source["M1 源码整合"] --> Release["M2 发布包与双入口"]
  Release --> First["M3 首节点首用"]
  First --> Second["M4 独立节点复制"]
  First --> Resilience["修复、撤销、回退与断网恢复"]
  Source --> CF["M4 Cloudflare 路径验收"]
  First -.->|证据回写| Receipt["#11 分别记录交付范围"]
  Resilience -.->|证据回写| Receipt
  Second -.->|证据回写| Receipt
  CF -.->|证据回写| Receipt
```

### 3. 实例发布与首次使用 / Instance release and first use

操作步骤复用 [PRESENCE](PRESENCE.md)，原生传输复用 [REMOTE_ACCESS](REMOTE_ACCESS.md) 与 [ACCEPTANCE](ACCEPTANCE.md)。每次执行记录实际提交、安装器字节摘要、实例版本和回执指针；不要把另一环境的行尾或构建结果直接套用到本次发布物。

Use [PRESENCE](PRESENCE.md) for operations and [REMOTE_ACCESS](REMOTE_ACCESS.md)/[ACCEPTANCE](ACCEPTANCE.md) for native transport. Record the actual source commit, installer-byte digest, instance version and receipt pointer. Do not substitute a digest from another checkout's line endings or build for the artifact being served.

1. **发布边界 / Release boundary**：核对既有 Worker/DO、对象与 node_uid；保留前一版本、适用数据恢复点和仍在使用的旧消费者。两 origin 的精确路由、panel 全站 Access、不同的 Operator/Read 应用凭据由实例配置承载。实测匿名 panel 拦截、Read 写入拒绝、node origin 管理入口拒绝、错误/撤销凭据拒绝及正确安装器哈希。/ Reconcile existing Worker/DO, object and node_uid identity; retain the previous version, applicable data recovery point and live legacy consumers. Instance configuration owns exact origin routes, whole-panel Access and distinct Operator/Read credentials. Test anonymous-panel denial, Read-write denial, node-admin rejection, invalid/revoked credentials and the served installer digest.

2. **系统级首用 / System first use**：从真实受保护浏览器创建票据，在授权节点本地输入独立短码，验证固定发布物安装、systemd timer 自动触发的 oneshot、DynamicUser 与 LoadCredential 实际工作；至少观察多次真实心跳及 journald 无凭据权限错误，并确认原生 SSH 保持。仅有临时 user-unit、DOM 夹具或静态 unit 检查时，不声称完成本项。/ Create a ticket in the protected browser, enter the separate code locally on the authorized node, and observe the pinned installer, automatically triggered systemd timer/oneshot, DynamicUser and LoadCredential working. Observe repeated real heartbeats, no credential-permission error in journald, and preserved native SSH. Temporary user units, DOM fixtures or static unit checks do not establish this result.

3. **恢复与权限边界 / Recovery and authority boundary**：按已有测试范围验证本地 repair 复用已保存凭据、同节点重发不复制身份、旧 reporting 凭据失效，以及面板中断或撤销上报时既有 SSH 仍独立。记录上报恢复和本地 journal 诊断，不上传全量日志。真实系统范围未执行的项注明缺口，不用隔离测试代填。/ Within the existing test scope, verify repair using saved credentials, same-node reissue without identity duplication, invalidation of the old reporting credential, and native SSH independence during panel outage or reporting revocation. Record reporting recovery and local journal diagnostics without uploading the full journal. State any unexecuted live-system item rather than filling it with isolated-test results.

`DynamicUser` 的身份生命周期与 `LoadCredential` 的只读凭据投递由 [systemd 官方文档](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html) 定义。记录实际安装的 systemd 版本；上游手册和临时用户服务测试都不替代该版本的系统级运行证据。

[Official systemd documentation](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html) defines DynamicUser identity lifetime and LoadCredential's read-only credential delivery. Record the installed systemd version; neither the upstream manual nor a temporary user-service test replaces its actual system-service evidence.

### 4. 回退与完成声明 / Rollback and completion claims

面板代码回退与停用 reporter 分别记录。保留既有 DO 数据、node_uid、SSH 密钥和原生连接；安装器按自己的 manifest 处理文件，本地修改的文件不盲删。不要用删除 DO、重建节点或轮换全部 SSH/provider 凭据代替本功能回退。尚在使用的旧消费者必须有明确的切换和恢复安排。

Record panel-code rollback and reporter disablement separately. Retain existing DO data, node_uid, SSH keys and native connections. The installer follows its own manifest and refuses blind deletion of locally modified files. Do not replace feature rollback with DO deletion, node recreation or broad SSH/provider credential rotation. Existing consumers require a concrete cutover and recovery arrangement.

对已有 DO 类仅更新代码时，Cloudflare 不要求新增 class migration；应用仍须兼容已有数据。保留本项目既有 migration 与存储身份，不为当前交付切换存储生命周期机制。官方来源：[既有迁移语义](https://developers.cloudflare.com/durable-objects/reference/durable-object-class-migrations-legacy/)与[事务存储](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/)。事务能力是机制依据，实际单消费和重启持久化仍由实现测试证明。

Cloudflare does not require a new class migration for a code-only update to an existing DO class; the application remains responsible for stored-data compatibility. Retain the existing migration and storage identity rather than changing lifecycle mechanisms for this delivery. See the official [legacy migration contract](https://developers.cloudflare.com/durable-objects/reference/durable-object-class-migrations-legacy/) and [transactional storage API](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/). These support the design; implementation tests still establish single consumption and restart persistence.

回执分别说明“源码整合”“发布包准备”“面板发布”“首节点可用”“第二节点复制”“双路传输”的实际结果，并引用证据和剩余限制。达到哪个范围就交付哪个范围；不以 CI、心跳或计划替代未执行的现场能力。

The receipt distinguishes source integration, package preparation, panel release, first-node usability, second-node replication and dual-path transport, with evidence and remaining limits. Deliver each established scope without using CI, heartbeat or plans as substitutes for unexecuted live capability.


## 历史 ADR007 的 FULLY_MANAGED 验收

下表保留早期全新下位机的端到端验收场景，不是 RC3 已完成声明。早期特定 VPS、单 Controller 与不使用 VM 的实例安排见 [ADR007](adr/007-fully-managed-lower-node-enrollment.md) 原文；后发的多 Controller、既有节点迁移和隔离 VM 方向已在上方现行入口引用。实际目标与权限始终由原 owner 确认。

| Gate | 完成条件 | 不可替代的证据 |
|---|---|---|
| G0 Panel profile | Operator 能创建 `FULL_MANAGED_LOWER_NODE`，签发同一 immutable UID 的一次性 ticket/短码 | 真实受保护 Panel 操作、TTL/错误锁/重复 Claim 负测 |
| G1 Root bootstrap | 该历史场景的全新目标只需一次可信 root 引导和短码输入，固定摘要校验、预检、阶段 receipt | 该目标实际 shell/systemd receipt；不以 CI 或另一目标安装替代 |
| G2 Provider/transport | 自动发现并复用现有 TS/CF，建立原生 SSH、Host Key pin 和可恢复路径 | Provider readback + 从实际获准 Controller 发起的新 SSH 会话；Tunnel healthy 不是 origin SSH |
| G3 DCR | 同一 UID 自动进入动态 DCR catalog/target/policy，无逐节点源码改动 | 当前 ChatGPT 会话真实 `node.inspect` + typed Job receipt、准确策略版本 |
| G4 Root | 专用 root-probe + 一次 Owner 委托覆盖范围/期限的连续 Root maintenance session | ChatGPT 真实 Root receipt，至少两条连续无害 Root 命令、撤销/过期负测 |
| G5 FULLY_MANAGED | G0–G4 必需阶段全通过；修复/恢复路径可用 | Panel 最终状态与真实 ChatGPT 可操作性相互吻合 |

当前按既有节点迁移与独立场景的实际 readiness 推进，不再从这份历史表推导固定机器顺序或普遍排除 VM。兼容设备保留自己的只读存储探测。Panel 状态投影不能覆盖现有 NodeLifecycle/Presence，也不能把 `UNKNOWN` 伪装成完成。每阶段失败保留同一 Node UID 和已有 Provider/SSH 成果，走 repair/resume；不得自动创建第二身份或重复消费票据。

**动态 DCR 是全自动的硬前置。** 现有每节点 `runtimeTarget.ts` 常量与 Wrangler VPC binding 若要求人工改源码/部署，尚不满足 G3。由私有 Fleet owner 在现有 Worker/DO 上完成审核过的动态 UID/transport/policy 消费；不能为此另建第二 Worker/第二身份控制面。
