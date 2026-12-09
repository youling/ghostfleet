# 纳管与心跳 / Enrollment and presence

### 现有 Reporter 与正式版 FULLY_MANAGED 的关系（2026-11-22）

本文描述的现有 `join.sh` / Python installer 仍然只负责 GhostFleet reporter、systemd timer 和 heartbeat；它**不会**配置 SSH、Provider、DCR 或 Root helper。这是 ADR004 的既有轻量子能力，不能因 ADR007 的产品决策就误报已经升级。

Owner 已决定正式版增加独立的 `FULL_MANAGED_LOWER_NODE` profile：一次 Panel ticket/短码 + 目标机一次 root bootstrap，在同一受授权流程内自动完成 Host preflight、复用已有 Tailscale/Cloudflare、原生 SSH、动态 DCR、Root helper/lease 与 ChatGPT 实际验收。该全流程合同见 [ADR007](adr/007-fully-managed-lower-node-enrollment.md)；首个真实 Canary 是搬瓦工 VPS，不使用虚拟机。**当前源码尚未实现这条完整流水线**；直到新 bootstrap/动态 DCR/Root session 的真实 ChatGPT E2E 通过前，现有 reporter-only 安装不能称为 FULLY_MANAGED。

## 中文

### 开发与验证

服务端开发使用 Node22+；节点需支持 DynamicUser/LoadCredential 的 systemd，首验环境为 Debian13。首次加入前须已有可信 CA bundle、`curl` 或 GNU `wget`、`sha256sum`；它们不可由一个尚未可信下载的脚本自举。POSIX 引导仅在系统 `/usr/bin/python3` 缺失时补装 python3：Debian/Ubuntu 使用 apt-get，Fedora/RHEL 系优先 dnf、没有 dnf 时使用 yum。已有 Python 须为 3.10+，版本过低则失败，不自动替换。节点不需要 Node、npm 或额外 Python 包。原生 SSH 配置沿用 [传输指南](REMOTE_ACCESS.md)。

```sh
npm ci --ignore-scripts --no-audit --no-fund
sh test/join-bootstrap.test.sh
npm test
npm run test:python
npm run build
npm run test:live
# 仅在有 user systemd manager 的 Linux 隔离工作区运行：
python3 test/live-presence.py --with-user-systemd
```

`test:live` 启动仅绑定 loopback 的真实 Workerd/DO，使用合成凭据，验证并发领取、reporter、持久化重启和撤销。附加参数创建独立命名的临时用户 timer/service，验证凭据投递、journald、断网/恢复，最后删除测试状态。不会改 SSH、提供商或系统级 unit；没有 user manager 时附加测试明确失败，不报告为通过。全部测试属于作者/CI证据，不替代独立代码审查。

构建产生 `dist/console`、`dist/installer.json`、`dist/wrangler.json`，同时派生 shell bootstrap 与 Python installer 的固定 SHA-256。面板命令先以已验证的 HTTPS 下载 shell 文件至私有临时目录，拒绝重定向并校验摘要，再执行。引导脚本完成 Linux/TTY/发行版/依赖预检，仅在缺 Python 时安装固定 python3 包，随后下载并核对 Python 安装器的字节数与摘要，再进入原交互领取流程。curl 的 3xx 响应即使返回 0 且正文摘要匹配也拒绝；wget 使用零重定向。短码由 Python getpass 隐藏输入，不进入 argv、URL 或环境变量。具体长期效果边界见 [ADR005](adr/005-pinned-posix-join-bootstrap.md)。

### 实例发布的最短路径

1. 从已审查提交构建。保留真实部署的 Worker 名称、DO绑定/命名空间和既有 `v1` migration；不要重新创建 namespace 或抹掉 snapshot。发布前保留上一 Worker 版本与数据备份。
2. 在私有部署覆盖中把 panel/node 两个 HTTPS origin、域名路由配置到**同一个 Worker**。示例 `example.invalid` 不是可发布地址。Panel 全站 Access；node origin 不套浏览器登录页，但仅允许实现中的机器路由。保持 workers.dev/preview 关闭。
3. 所有者通过原生 secret 配置设置不同的 `GHOSTFLEET_OPERATOR_TOKEN` 和 `GHOSTFLEET_READ_TOKEN`（各至少32字符的高熵随机值）。不要交给聊天、Issue、CI或仓库。Access 登录不自动成为应用 Operator。
4. 私有覆盖应用在生成的 `dist/wrangler.json` 上，保留构建生成的 `GHOSTFLEET_INSTALLER_SHA256` 和 `GHOSTFLEET_BOOTSTRAP_SHA256`。先执行 `wrangler deploy --dry-run --config <private-config>`；正式发布/域名操作由实例 owner 按现行授权完成，不由 CI 自动发布。
5. 先验证匿名 panel 的 Access 拦截、Read 写入拒绝、node origin 管理 API 404、错误/撤销心跳凭据401、正确安装器字节哈希，再做第一台经授权节点的系统级安装。检查普通用户 SSH 与已有 root 公钥入口未改变。

旧 Worker 的 command/MCP/helper/七证据纳管 API 不再挂载，旧 node 数据和 lifecycle 字段保留。若有旧消费者，先确认切换与回滚；不能直接覆盖仍在使用旧 API 的生产实例。需要回退时回退该 Worker 版本并停用本 reporter；不要为回退删除原节点、DO或 SSH 凭据。

### NAS / appliance 首次安装安全边界

**OMV8 Phase 0 静态候选（尚未接入 bootstrap）**：`scripts/omv8_phase0_readonly.py` 是仅在受权的 NAS 本地使用的只读事实采集器，不是纳管命令。需由 NAS owner 单独授权首次本机 root ceremony 后，在 NAS 本地执行：

```sh
python3 scripts/omv8_phase0_readonly.py --check
```

仅检查 Debian 13 / OMV 8 包与标记、systemd/PID1、本地 root 身份、容器环境标记、sudo/su 工具、`openmediavault-engined`、SSH/Tailscale、Docker/containerd/Podman、SMB/NFS 等固定 systemd unit 的加载与活动状态；只统计 `docker`、`_ssh`、`sudo` 组成员数量，不输出账户名；只汇总挂载文件系统类型与根文件系统类型，并读取 MD RAID 阵列数量、降级/重同步提示。OMV 官方不支持在 LXC 或其它容器环境运行，因此通过 `/proc/1/cgroup`、`systemd-detect-virt --container` 和容器标记识别运行环境；发现容器、无法完成容器识别或 overlay 根文件系统时 fail closed。它不读取共享目录内容、磁盘序列号或设备路径，不导出完整服务配置，不访问网络、不写文件、不启动/停止服务、不领取票据。OMV 官方建议常规远程 SSH 使用 `_ssh` 组中的普通账户并按需 sudo；本 Phase 0 的本地 root ceremony 与远程 root SSH 是两件事，不强制启用 root SSH（见 [OMV 8 SSH 文档](https://docs.openmediavault.org/en/8.x/administration/services/ssh.html)）。返回码 `4` 是结构不兼容或事实未知，`3` 是事实可读但仍须 Owner 核对存储与授权。**不存在表示可安装的退出码 0**：结果固定声明 `installation_permitted=false`、`bootstrap_phase0_wired=false`。普通 CI 仅运行合成事实单元测试，不接触 OMV/NAS；本脚本尚未嵌入 `join.sh`，因此不能作为 Fleet #328 一键 FULLY_MANAGED 的 Phase 0 验收，也不能恢复旧 Helper/JIT 的产品承诺。

**未来 bootstrap 消费合同（尚未实现）**：OMV8 分支必须在首次 root ceremony 后、任何持久包/账户/配置/服务/Provider/NodeIdentity/ticket materialization 之前运行本机 Phase0。可为交付已校验的 probe 使用权限受限、短时临时文件，但不能先 apt 安装 Python、先写 GhostFleet 文件或先 claim ticket 再补 Phase0。OMV8 的系统 Python 若不存在、版本不满足或事实不可读，必须在包管理器运行前 fail closed；不能用“先装 Python”绕过 Phase0 顺序。集成时必须将 probe 作为同一 release 的固定摘要 artifact，先校验字节数与 SHA-256，再执行。退出码 4 表示 BLOCKED；退出码 3 仅表示事实可读，不表示安装授权，仍需独立 Owner 存储/恢复 attestation 与对应 Human authority。不得把 exit 3 改写成 success=0，也不得从 CI/静态报告推导 NAS READY。任何 Human 确认若需要，应属于同一受控 bootstrap ceremony，不要求第二条手工修复命令。**本合同只约束未来 consumer；当前 PR #119 尚未接入 join.sh。**

GhostFleet 的 Python 安装器是**心跳上报器安装器，不是 NAS/OMV 配置管理器**。一次性 shell 引导增加的唯一系统包效果，是在受支持发行版上按需安装缺失的 python3 及其必需依赖；随后 Python 安装器只安装 GhostFleet 自己的配置、reporter 与两个 systemd unit。两者都不替代 OMV 的本机只读 Phase 0，也不因系统基于 Debian 就推断存储或业务服务安全。

首次引导与安装的本地操作范围：

- shell 引导先检查可信 CA、下载工具、SHA 工具、Linux/TTY 和 Python 版本。仅当 Python 缺失时，APT 执行 update 及 `install --no-install-recommends --no-upgrade python3`；DNF/YUM 仅执行固定 python3 安装。依赖安装失败时不领取票据；安装成功但后续失败时不自动卸载共享系统运行时。

- 交互式检查 Linux、root、TTY、HTTPS origin、票据/短码格式，以及 GhostFleet 自有目标的符号链接/归属/权限边界。
- 在需要时创建 GhostFleet 自有目录：`/etc/ghostfleet`（0700）及 `/usr/local/libexec`（0755）。
- 仅写入 `/etc/ghostfleet/presence.json`（0600）、`/etc/ghostfleet/presence-install.json`（0600）、`/usr/local/libexec/ghostfleet-heartbeat.py`（0755）、`/etc/systemd/system/ghostfleet-heartbeat.service` 和 `ghostfleet-heartbeat.timer`（0644）。
- 仅对自己的 timer/service 执行 `systemctl stop / daemon-reload / enable --now / start`；reporter 对 SSH、cloudflared、tailscaled 只读观察，不修改这些服务。

明确不做：除上述缺失 python3 及其必需依赖外不安装系统软件包，不安装 CA/downloader，不执行系统升级、软件源改写或包删除；不创建或修改 OS 用户/组/sudoers；不修改 sshd/authorized_keys；不安装、迁移或重启 Cloudflare/Tailscale provider；不修改防火墙、路由、DNS；不调用 OMV 配置接口；不访问或修改磁盘、分区、文件系统、RAID、挂载、共享、Docker/业务容器；不重启主机。它也不提供远程命令执行、常驻 Node Agent、Helper 或 JIT 特权审批。

因此，NAS 真机仍由其 owner 在本机执行独立只读 Phase 0，确认设备身份、OS/systemd、当前权限模型、存储/业务服务提示与恢复条件；Phase 0 未通过或事实为 UNKNOWN 时，不进入安装。Phase 0 与 root ceremony 的授权属于实例 owner，不由 GhostFleet 的票据、面板或 CI 自动授予。

`repair` 只用本地当前脚本与仍有效的已保存配置恢复 GhostFleet 自有文件/unit；`remove` 只在安装 manifest 和文件摘要匹配时移除 GhostFleet 自有文件/unit。移除后仍须在面板单独撤销 reporter 凭据。两者都不清理或更改任何 SSH/provider/OMV/存储配置。

### NAS / appliance first-install safety boundary

**OMV8 Phase 0 source-only candidate (not wired into bootstrap):** `scripts/omv8_phase0_readonly.py` is a local read-only fact collector, **not** an enrollment command. Only after the NAS owner separately authorizes the one-time local root ceremony may it be executed **on the NAS itself**:

```sh
python3 scripts/omv8_phase0_readonly.py --check
```

It checks Debian 13/OMV8 package and marker, systemd/PID 1, local root identity, container markers, sudo/su tools, and load/active state for fixed `openmediavault-engined`, SSH/Tailscale, Docker/containerd/Podman, SMB and NFS units. It reports only counts for `docker`, `_ssh` and `sudo` group members (never account names), aggregate mounted filesystem types/root filesystem type, and MD RAID array/degraded/resync signals. OMV does not support LXC or other container deployments, so container detection uses `/proc/1/cgroup`, `systemd-detect-virt --container` and marker files; a detected container, unavailable detection or overlay root filesystem fails closed. It does not read share contents, disk serials/device paths or full service configuration; it makes no network calls, writes no files, starts/stops no services and claims no ticket. OMV's documented normal SSH model uses a non-root user in `_ssh` and sudo as needed; the local root ceremony here is distinct from remote root SSH, and Phase 0 does not require root SSH to be enabled (see [OMV 8 SSH documentation](https://docs.openmediavault.org/en/8.x/administration/services/ssh.html)). Exit `4` means incompatibility or unknown required facts; exit `3` means read-only facts were collected but Owner storage review and authorization remain outstanding. **Exit 0 is never an install authorization:** the report always states `installation_permitted=false` and `bootstrap_phase0_wired=false`. CI uses synthetic fact fixtures only, not a real OMV/NAS. The probe is not yet integrated into `join.sh`; it does not satisfy Fleet #328's one-click FULLY_MANAGED Phase 0 gate or revive the old Helper/JIT product.

**Future bootstrap consumer contract (not implemented):** the OMV8 path must run the local Phase0 after the first root ceremony but before any persistent package/account/config/service/provider/NodeIdentity/ticket materialization. A permission-restricted short-lived temporary file may deliver the verified probe, but the consumer must not install Python with apt, write GhostFleet files or claim a ticket before Phase0. If OMV8 system Python is missing/unsupported or required facts are unreadable, fail closed before invoking a package manager; do not install Python first and then claim Phase0 preceded materialization. Integration must ship the probe as a hash-pinned artifact in the same release and verify exact bytes/SHA-256 before execution. Exit 4 means BLOCKED; exit 3 means facts were readable only and is **not** install authorization—separate Owner storage/recovery attestation and the corresponding Human authority remain required. Do not rewrite exit 3 as success=0 or infer NAS READY from CI/static output. Any Human confirmation belongs inside the same controlled bootstrap ceremony, not a second manual repair command. **This contract describes a future consumer; PR #119 is not yet wired into join.sh.**

The Python installer is a **presence-reporter installer, not a NAS/OMV configuration manager**. The one-time POSIX bootstrap may install missing system python3 and its required dependencies on supported distributions. The Python installer then writes only GhostFleet-owned configuration, reporter and two systemd units. It does not replace OMV's local read-only Phase 0, and it must not infer that disks, RAID, mounts or business services are safe merely because the host is Debian-based.

The bootstrap and installer's local effect scope is limited to:

- Requiring trusted CA certificates, a downloader and SHA-256 tooling before download; checking Linux, TTY and Python version. Only missing Python triggers APT index refresh plus `install --no-install-recommends --no-upgrade python3`, or a fixed DNF/YUM python3 install. Dependency failure precedes ticket claim. Installed system Python is retained if later enrollment fails.

- Checking Linux, root, an interactive TTY, HTTPS origin, ticket/short-code shape, and symlink/ownership/permission boundaries for GhostFleet-owned targets.
- Creating GhostFleet-owned directories when absent: `/etc/ghostfleet` (0700) and `/usr/local/libexec` (0755).
- Writing only `/etc/ghostfleet/presence.json` (0600), `/etc/ghostfleet/presence-install.json` (0600), `/usr/local/libexec/ghostfleet-heartbeat.py` (0755), `/etc/systemd/system/ghostfleet-heartbeat.service` and `ghostfleet-heartbeat.timer` (0644).
- Running `systemctl stop / daemon-reload / enable --now / start` only for its own timer/service. SSH, cloudflared and tailscaled are observed read-only, never modified.

Apart from missing python3 and its required dependencies, it does **not** install packages, CA bundles or downloaders; upgrade the system; modify repositories; remove packages; create or modify OS users/groups/sudoers; change sshd/authorized_keys; install, migrate or restart Cloudflare/Tailscale providers; change firewall/routes/DNS; call OMV configuration APIs; inspect or mutate disks, partitions, filesystems, RAID, mounts, shares, Docker/business containers; or reboot the host. It provides no remote command execution, resident Node Agent, privileged Helper or JIT approval.

A real NAS must still pass its owner-run local read-only Phase 0 for device identity, OS/systemd, current privilege model, storage/business-service hints and recovery conditions. If Phase 0 fails or a material fact is UNKNOWN, installation does not proceed. Phase 0 and the root ceremony are instance-owner authority; a GhostFleet ticket, panel or CI does not grant them.

`repair` restores GhostFleet-owned files/units from the local script and still-valid saved config. `remove` removes GhostFleet-owned files/units only when the install manifest and file digests match. Reporter credentials must still be revoked separately in the Panel after removal. Neither operation cleans up or changes SSH/provider/OMV/storage configuration.

### 日常使用与修复

Operator 登录面板，输入节点名称，创建票据；在目标机可信交互终端运行面板生成的一行命令。命令先验证下载的 shell，引导按需请求 sudo、检查并补齐缺失 Python，最后验证并运行 Python 安装器。已是 root 时不再调用 sudo；独立短码仍在隐藏终端提示中输入。客户端默认观察 `ssh.service`、`cloudflared-ssh.service`、`tailscaled.service`；实际 unit 名称不同，通过安装器 `--ssh-unit` / `--cloudflared-unit` / `--tailscaled-unit` 指定。不存在的服务显示“未安装/未找到”，不要伪装成活动。

**服务观察的管理器范围：** reporter 使用 `systemctl --system show`，因此 `--ssh-unit` / `--cloudflared-unit` / `--tailscaled-unit` 只选择 system manager 中要查询的 unit 名称，不会切换到 `systemctl --user`。如果某服务只存在于某个用户的 systemd user manager，即使该 user unit 正在运行，system-level probe 仍会报告 `not_found`。这是观测范围不匹配，不代表服务或隧道已停止。不要为了让面板徽标变绿而擅自迁移/重建现有 provider unit。若确需 system-level unit 或 user-manager 原生观测，应作为单独的 owner-authorized 变更，保留原有执行用户、环境、凭据和回退路径，并先验证原生连接不中断。

**DynamicUser 与 system bus 兼容性：** 某些 `dbus-daemon` 版本无法解析 systemd 临时分配的 DynamicUser UID，导致非 root 的 `systemctl` 经 system bus 返回 `Transport endpoint is not connected`。reporter 仍保留 `DynamicUser=yes`；每次运行只在 `ExecStartPre=!` 中启动一个固定的本地只读探针，以 root UID 调用 `systemctl --system show` 查询配置中的三个 allowlist unit。systemd 的 `!` 前缀只绕过 `User=/Group=` 身份切换，不绕过空的 `CapabilityBoundingSet=`、`NoNewPrivileges=yes` 或文件系统沙箱。systemd manager 以 root 打开 `/run/ghostfleet-heartbeat-services.json`；探针只通过继承的标准输出文件描述符写入不含凭据的 JSON，并将文件设为 0644。unit 只为这个固定文件增加 `ReadWritePaths`。reporter 先用 `os.dup2(2, 1)` 将底层 stdout 文件描述符重定向到已有 journald stderr，撤销继承的快照写句柄，再以 DynamicUser 身份只读 root-owned 快照；仅关闭 Python stdout 对象不会关闭其底层 fd。每次探针先截断旧内容，并写入单调时钟时间戳，超过 30 秒的快照一律视为 `unknown`。快照缺失或校验失败时服务状态回退为 `unknown`，但心跳仍继续上报。探针没有 shell、远端命令或服务控制路径。

```sh
systemctl status ghostfleet-heartbeat.timer
journalctl -u ghostfleet-heartbeat.service --no-pager
# 凭据已经保存、后续本地安装/启用失败：
sudo /usr/bin/python3 -I /usr/local/libexec/ghostfleet-heartbeat.py repair
# 明确移除本功能；遇到文件本地改动先核查，不强行覆盖：
sudo /usr/bin/python3 -I /usr/local/libexec/ghostfleet-heartbeat.py remove
```

领取结果不确定时，先核对原节点和本地恢复进度，沿下文“恢复原节点”处理。凭据仍有效、只有本地文件或 unit 需要修复时，直接运行 `repair`。

### 更新已安装的 reporter（不要把 repair 当作升级）

**repair** 只会用当前正在执行的本地脚本（Path(__file__).read_bytes()）重写 GhostFleet 自己的文件与 systemd unit，并重新启用 timer；它不下载新安装器、不领取票据，也不轮换 reporting token。因此，旧版本执行 repair 仍会恢复旧版本，不能用它升级到新版本。

**发布摘要核对（新增只读工具）**：如果源码已包含 PR #110 的服务快照预探针，但生产 Panel 仍提供旧 bootstrap，旧节点会继续安装不带 `ExecStartPre` 的服务单元，出现心跳在线但服务状态 `unknown`。这通常是**线上发行包固定 SHA 尚未更新**，不应仅凭 GitHub main 或 `repair` 判断部署已升级。实例 owner 可在本地构建当前候选，并通过原有受保护 `GET /v0/access` 读取发布元数据，保存为仅限本机读取的 JSON，执行：

```sh
npm run build
node scripts/check-presence-release.mjs \
  --build-json dist/installer.json \
  --access-json /private/access-readback.json
```

退出码 `0` 只表示当前本地发行包的 **installer + bootstrap 两个固定 SHA** 都与线上 Worker 对外宣告的摘要相同；退出码 `3` 表示任一 SHA 不匹配或线上未配置；退出码 `4` 表示输入不合规。该工具不调用 API、不含凭据、不部署。**即使摘要匹配，也不证明某台已安装节点的 reporter 或 systemd unit 已升级**；还要按原本的 `presence-install.json`、脚本/Unit SHA 与实际 timer/快照回执确认。摘要不匹配时先由 owner 修复部署一致性，再考虑对同一 node_uid 重发票据，避免提前失效现有心跳。

### 重装后恢复原节点或换装 reporter

1. 先由实例 owner 发布同一版本的 Worker、面板和两个固定摘要的安装制品，核对线上摘要。用可信 LAN、跳板或物理终端核验重装主机的新 SSH 主机公钥。只有 `su` 的系统先进入 `su -`，再运行安装命令。
2. 在受保护的 Panel 上选中原节点，点击“恢复原节点”。票据绑定已有 `node_uid`，面板命令包含 `--restore-node`。签发会撤销该节点此前未用的票据，旧心跳凭据在新票据成功领取前还能工作。
3. 在核验过的节点上运行该命令，在隐藏提示中输入短码。领取时校验票据用途和原 UID，成功后才轮换心跳凭据并等待新心跳。安装器落盘凭据、补齐自有文件与 systemd unit、启用 timer，再立即启动上报。
4. 看到 `GF_ORIGINAL_NODE_HEARTBEAT_OK` 后，从面板独立读取原 UID 的新接收时间，核对 timer 及后续自动心跳。

如果凭据已经落盘，同一条恢复命令会续跑本地安装，不再次请求短码或领取。领取结果不明且本地没有保存该次凭据时，从原节点签发新恢复票据，勿新建节点。旧 API 的普通重发和 `--replace` 保留原行为。恢复票据只影响心跳。

无人值守恢复由已授权的操作端签发原 UID 票据，并通过已核验的目标 root 通道启动固定摘要的引导脚本。在 `--restore-node` 与 `--ticket` 之外增加 `--restore-code-stdin`，由操作端把八位短码和一个换行送入独立标准输入流。短码不进入命令、环境变量、TTY、日志或常驻文件。恢复续跑可复用已落盘票据并以空标准输入执行。不带该选项时保留隐藏提示。

已纳管且上报凭据有效的 Linux 节点可以在面板复制“升级命令”。在可信的 root 执行环境运行，参数包含 `--upgrade-node <原 UID>`。它校验安装摘要、本机 UID 与现役 origin，以及旧安装清单、服务单元和 timer。正常升级只替换上报器与清单。新版本启动失败时恢复旧文件。若主机中断，可重跑同一个已核验制品，先恢复未完成事务再试。同摘要复跑只触发寻常心跳，无文件变更。先选一台节点读回新心跳和实际摘要，再分批执行。面板“上报器版本”来自该节点最近一次心跳，旁边的心跳状态和接收时间表明读数是否新鲜。

重装现场还要分别用现有实例入口恢复并验收原生服务：

- **Tailscale** → 恢复原设备角色和完整 MagicDNS 名称绑定，验证新设备身份与实际 SSH；有可用入口后再清理旧设备。
- **Cloudflare** → 复用原 Tunnel，先验证连接器健康，再核对 Worker 固定的 SSH 主机公钥和既有客户端身份，以实际 SSH 读回验收。
- **K3s Server** → 先验原集群、存活成员仲裁、可用快照及新节点到 API 和 etcd 的可达性。旧成员阻挡恢复时，由现有集群管理员处理已确认的旧登记，随后从存活成员读回同一集群中的 Ready、投票健康与原角色。

### 重装后的跳板入口

重装后旧节点的 SSH 用户公钥和服务端主机密钥可能都已更换。优先从可信 LAN 直连，否则从有交互终端的工作站经现有的原生 OpenSSH 跳板连接。可私下复制 [跳板配置示例](../config/ssh/recovery-jump.conf.example)，分别固定跳板主机公钥和经独立渠道核验的新节点主机公钥。目标地址由跳板侧解析，只用于建立连接。跳板新专用账户只需到该目标 SSH 端口的 TCP 转发，可用 OpenSSH 的 `AllowTcpForwarding local` 与 `PermitOpen` 限定，使用 `MaxSessions 0` 关闭该账户的 shell 会话。

```sh
ssh -F ~/.ssh/ghostfleet-recovery.conf -t fleet-recovery-node
# 在目标交互会话中
su -
```

目标登录和本地提权的提示留在目标 SSH 会话。跳板只转发字节，无需保管目标密码或代理密钥。工作台若只有非交互命令接口，应使用独立的工作站交互客户端；若现有跳板与 LAN 直连均不可用，则用物理或带外控制台引导。验收至少读回一次目标普通身份，有安装需要时再读回 UID 0，然后运行原节点恢复命令。

## English — Updating an installed reporter (repair is not upgrade)

**repair** rewrites GhostFleet-owned files and systemd units from the locally executing script (Path(__file__).read_bytes()), then re-enables the timer. It does not download a newer installer, claim a ticket or rotate the reporting token. Running repair from an old installation therefore restores that old version; it is not a software update.

**Read-only release-pin currentness check:** If source already contains the PR #110 systemd snapshot pre-probe but the production Panel still serves an old bootstrap, an enrolled node can keep installing a unit without `ExecStartPre`, yielding a fresh heartbeat with `unknown` service states. This is usually **deployment artifact pin drift**; a newer GitHub main or a local `repair` does not prove the Worker distribution has been updated. The instance owner can build the reviewed candidate and save an authorized, protected `GET /v0/access` metadata response locally, then run:

```sh
npm run build
node scripts/check-presence-release.mjs \
  --build-json dist/installer.json \
  --access-json /private/access-readback.json
```

Exit `0` proves only that both **installer and bootstrap SHA-256 pins** match the Worker-advertised distribution. Exit `3` means a mismatch or unconfigured metadata; exit `4` means invalid input. The tool makes no API call, reads no token and performs no deployment. **Matching distribution pins do not prove any already-enrolled node's script or systemd unit was updated.** Reconcile its local `presence-install.json`, installed source/unit hashes, timer and snapshot receipts separately. If the pins differ, align the reviewed deployment first; do not reissue a reporting credential prematurely.

### Restore an original node after reinstall or update its reporter

1. Deploy the matching Worker, Console and both pinned installer artifacts. Verify the reinstalled host's new SSH key via a trusted LAN, jump host or physical terminal. On systems with only `su`, start with `su -`.
2. Select the existing node and click **Restore original node**. The command carries `--restore-node`. Issuance revokes prior unclaimed tickets for that UID. The old reporting credential remains valid until a successful claim.
3. Run the command on the verified host. Enter the code at the hidden prompt. The server checks the ticket purpose and original UID before rotating the credential. The installer persists the credential, finishes its own files and systemd units, enables the timer and sends an immediate heartbeat.
4. After `GF_ORIGINAL_NODE_HEARTBEAT_OK`, independently verify a fresh Panel receipt under the original UID and subsequent automatic heartbeats.

Once the credential has persisted, rerun the same command to resume locally without a new prompt or claim. If no credential from that attempt was saved and the claim outcome is uncertain, issue a new recovery ticket for the original UID. Legacy API reissue and `--replace` keep their original behavior. Recovery tickets have reporting authority only.

For unattended recovery, have the authorized operator issue the original UID ticket and run the pinned bootstrap through a verified root channel. Use `--restore-code-stdin` with `--restore-node` and `--ticket`. Deliver the eight-digit code and one LF through private stdin. Keep the code out of arguments, environment variables, terminals, logs and persistent files. The same command can resume from a saved ticket with empty stdin. Interactive recovery still uses the hidden prompt.

For an already enrolled Linux node with working reporting credentials, use the Console's **Copy upgrade command** and run it as root. The pinned command checks the existing node UID, reporting origin, install manifest and active timer. This upgrade replaces the reporter and its manifest, retaining credentials and units. If the new service run fails it restores the previous files. Retry the same pinned version after an interruption to reconcile a pending upgrade. Reapplying the same digest sends a fresh heartbeat without rewriting files. Verify a canary's new heartbeat and installed digest before widening the rollout. **Reporter version** shows the last heartbeat's version alongside its age and presence state.

For a clean reinstall, independently recover and verify native access. Verify the restored Tailscale role, device identity, full MagicDNS name and actual SSH access. Reuse the Cloudflare Tunnel, verify connector health, then check the Worker SSH host pin and execute an approved SSH readback. Before restoring a K3s server, verify the original cluster, the surviving quorum, a usable snapshot and API/etcd reachability. The existing cluster operator handles any confirmed stale member, then independently verifies Ready, voting health and the original node role.

### Recovery jump host after a reinstall

The reinstalled node may have a new SSH host key and have lost prior authorized user keys. Use a trusted LAN or an interactive workstation session through an existing native OpenSSH jump host. Copy the [example profile](../config/ssh/recovery-jump.conf.example) privately and pin both server keys, verifying the new node key independently. The relay resolves the target locator and forwards TCP. A dedicated relay login can use `AllowTcpForwarding local`, a single destination in `PermitOpen` and `MaxSessions 0` to restrict it to forwarding.

Run `ssh -F ~/.ssh/ghostfleet-recovery.conf -t fleet-recovery-node`, then `su -` on the target if required. Respond to target authentication and elevation prompts in the target SSH session. A command-only workbench needs an independent interactive client for this route. Use physical or out-of-band access when neither the trusted LAN nor an existing jump host reaches the node. Verify the target user and, where needed for installation, effective UID 0 before running the restore command.

节点端持久写域仅为 `/etc/ghostfleet/presence.json`、`presence-install.json`、`/usr/local/libexec/ghostfleet-heartbeat.py` 和两个 `ghostfleet-heartbeat` systemd unit。运行时另有上文的固定 `/run/ghostfleet-heartbeat-services.json` 服务观测快照。config0600，凭据由 LoadCredential 送入临时身份。单次 HTTP 有超时和响应上限，不跟随重定向、不盲重试、不使用调用方代理环境。Timer 每次完成后约60秒再触发，开机首次约30秒；失败下轮重试上报，绝不重放纳管。

“撤销上报”只阻止 heartbeat；SSH/network 权限仍按原生工具撤销。面板离线不影响已经建立的原生 SSH。心跳新鲜度不是主机存活或入站可达性的独立证明。UI/API 当前只显示最后一次上报，不提供全量历史图表。

### 验收分层

确定性测试覆盖协议、凭据隔离、失效与错误路径；真实本地 Workerd/DO 覆盖事务与重启；临时 user-unit 覆盖调度/凭据/journal。生产 root system-unit + DynamicUser 安装、真实 Access/DNS、真实浏览器受保护登录与公网/内网完整路径仍须单独验收。不得把临时用户服务称为已在生产安装。

## English

Develop with Node22+; the node needs systemd supporting DynamicUser/LoadCredential. Debian13 is the first validated Linux environment. Trusted CA certificates, curl or GNU wget, and sha256sum must already be available. The one-time shim installs only missing system python3 via apt-get or dnf/yum. Existing Python must be 3.10+; an older version is refused without replacement. The node requires no Node/npm or extra Python packages. Native transport installation is documented separately in [REMOTE_ACCESS](REMOTE_ACCESS.md).

Run the commands above: locked dependency install, Node/Python tests, deterministic build, then the real loopback Workerd/DO fixture. `--with-user-systemd` additionally exercises temporary user units, network outage/recovery and journald, and cleans up. This is not a production root system-unit test.

The build emits static assets, pinned shell/Python artifacts, both digests and the generated Wrangler configuration. The owner supplies two HTTPS origins routed to one Worker, protects the entire panel with Access, and keeps the node origin limited to authenticated machine endpoints plus the public pinned installer. Configure distinct high-entropy Operator/Read application tokens through native secret tooling. Never commit them or send them to chat/CI. Preserve the existing DO namespace, class, snapshot key and node_uid values; back up before rollout. Do not silently replace a live legacy API used by old consumers. Source/CI success grants no production release authority.

The panel-generated command uses verified HTTPS, rejects redirects, verifies the shell digest before execution, then verifies the Python installer digest and byte count. curl requires HTTP 200 even if a 3xx body matches the pinned digest; GNU wget allows zero redirects. Download-tool configuration files cannot enable redirects or disable TLS checks. Only the one-time shim may install missing python3; the Python installer touches its own files and units, not SSH, provider policy or user authentication. The separate short code stays in the hidden local prompt. See ADR005 for the package boundary and failure recovery. Custom service-unit names are explicit options; absent units remain not_found. Config is0600 and passed with LoadCredential to a DynamicUser service. The reporter has bounded timeouts/responses, refuses redirects and uses no inherited HTTP proxy.

**Service-observation manager scope:** the reporter invokes `systemctl --system show`. The `--ssh-unit`, `--cloudflared-unit` and `--tailscaled-unit` options select unit names within the system manager; they do not switch to `systemctl --user`. A service that exists only in a user's systemd manager will therefore be reported as `not_found` even while that user unit is active. This is an observation-scope mismatch, not proof that the service or tunnel is down. Do not migrate or recreate an existing provider unit merely to improve a Panel badge. A system-unit migration or explicit user-manager probe is a separate owner-authorized change and must preserve the existing execution user, environment, credentials and rollback path while proving native connectivity remains intact.

**DynamicUser and system-bus compatibility:** Some `dbus-daemon` versions cannot resolve a transient UID allocated by systemd's `DynamicUser`, causing an unprivileged `systemctl` system-bus query to fail with `Transport endpoint is not connected`. The reporter remains `DynamicUser=yes`. Each run first invokes one fixed local read-only probe through `ExecStartPre=!`; it uses UID 0 only to call `systemctl --system show` for the three configured allowlisted units. systemd's `!` prefix bypasses only `User=/Group=` credential switching; it does not bypass the empty `CapabilityBoundingSet=`, `NoNewPrivileges=yes`, or filesystem sandbox. The systemd manager opens `/run/ghostfleet-heartbeat-services.json` as root. The probe writes only credential-free JSON through its inherited stdout file descriptor and sets the file mode to 0644; the unit adds ReadWritePaths for this exact file only. The reporter uses `os.dup2(2, 1)` to replace the underlying stdout descriptor with the existing journald stderr stream before reading the root-owned snapshot as DynamicUser. Closing the Python stdout object alone does not close its underlying descriptor. Each probe truncates any previous snapshot and writes a monotonic timestamp; snapshots older than 30 seconds are treated as `unknown`. If the snapshot is missing or fails validation, service states fall back to `unknown` while heartbeat reporting continues. The probe has no shell, remote-command or service-control path.

Use `repair` when a valid local credential already exists and only the installed files or units need repair. To reinstall or update the reporter, follow **Restore original node** above. Removal validates its manifest and refuses locally modified files. Panel reporting revocation and local uninstall are separate actions. Native SSH remains available during a Panel outage.

Presence uses server receipt time and only the latest local process observation. It is not NodeLifecycle.ACTIVE, external tunnel reachability or proof of inbound administration. Production domain/Access policy, protected-browser first use and root system-service installation remain separate live acceptance.
