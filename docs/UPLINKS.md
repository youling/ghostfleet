# 管理上联验收 / Management uplink acceptance

## 范围与标准

首装、同身份恢复、增换网卡、布线或网络管理器变更后，清点每块网卡。
默认逐个验证所有获准连接管理网络的物理口，包括板载、扩展卡和 USB 网卡。
由现场负责人将接口名与实际硬件对应，注明排除项及原因。存储专网、隔离口、未受信网络不能擅自开 DHCP。
设备增减、改名或换地址后重新清点，不拿地址、网卡名或 MAC 做节点授权。保留同一节点 UID、TS 设备与完整 MagicDNS、CF 隧道和 SSH 主机密钥。
每口必须实证 Tailscale，默认同时实证 Cloudflare。仅受限设备按既有批准记录豁免 CF。
未验、缺项或失败的节点仍可保留心跳与救援，但不能签收多口远控。

### 1. 只读预检

Linux 上报器候选 1.1.4 在安装、原身份恢复、修复和升级后向终端标准错误附加 GF_UPLINKS。
旧版已登记的短入口只提示复查，不自动替换程序。可用当前受审脚本单独复查，无需密钥或 root。

```sh
python3 -I -B scripts/heartbeat.py uplinks --expect port0 --expect port1
```

用实际预期接口名替换示例。系统须有 iproute2。检查 sysfs 带 device 的接口，核对当前地址、主表默认路由和主备绑定。
ADMIN_DOWN 看系统启用与启动配置，NO_CARRIER 查接线，NO_ADDRESS 查地址分配，NO_DEFAULT 查同族路由，MISSING 查硬件与命名。
单独命令退出 3 表示缺口，2 表示证据不足（包括复杂拓扑或采样中变化）。退出 0 仅表示本机看到候选路径，可含 STANDBY。
单线时未插口报告缺口属预期，须轮换验证。策略路由、桥、VLAN、VRF、非标准接口由现场另核。
脚本不读取业务流量，不改网络，不上传接口清单。安装退出码只表示安装结果。

### 2. 配置与回退

先确认独立控制台可用、现有配置与 DHCP 预留已备份、断联时能自动或在控制台恢复。仅由现有网络配置负责人执行。
同一受信二层的有线接口可用 Linux active-backup，加链路监测与首选口。将地址和默认路由交给逻辑口，核对固定 MAC、DHCP 客户标识和预留，避免两个物理口同时持有同一地址。
不同网段用系统网络管理器的独立配置和路由优先级。单线换口不提供无人值守冗余。
检查开机拉起、DNS、防火墙、源地址绑定、服务退避和断网后自动重连。不要启动第二套传输身份。
仅链路监测不能识别有载波但上游故障。另测断上游后恢复。失联、身份或业务地址漂移立即停止，按前像恢复原接口、路由与预留，独立核对两通道。

### 3. 现场签收

每个口单独接线冷启动，再在同一次启动中逐口换线并切回。多线主备另测拔线接管。
每次等待地址、路由和 DNS 收敛，记录时长。外部控制端分别强制使用 TS 与 CF 完成全新、固定主机密钥的只读远控，
不得自动回落至另一通道或 LAN。核对节点和启动身份、实际物理出口、首报与必要的业务地址。
切换后重新建连，禁止拿旧长连接、ping、服务 active 或心跳代替。记录恢复耗时和超限，保留私域回执。
同一多口矩阵按时间顺序记录每口一次 cold 和一次 switch，最后一次 cold 可作为切换起点；其他演练独立留证。

```sh
python3 -I scripts/verify_uplinks.py plan.json < observations.json
```

输入格式见 [fixture](../test/test_managed_uplink_matrix.py)。由可信控制端提供独立的计划和已验回执，
计划固定本次唯一 run、批准端口、节点、主机钥和提供方身份；仅有明确豁免时计划写 cf_exception 并移除 CF。
每行只含计划内的物理口，其他口的隔离另验。每个探针绑定本次 run、boot、实际出口、身份和独立 receipt。
仅在本次现场核验完成后填 ok。工具只核完整性与一致性，不验证来源或签发权限，不接受节点自证。
返回 1 时不可签收。不得把私有计划、凭据或原始日志送入公仓。

## Operator reference

Inventory all physical ports on enrollment, recovery or topology change. Bind approved uplinks to actual hardware.
Document exclusions. Never enable untrusted or storage networks automatically. The Linux installer reports local hints on stderr.
Run the standalone command above for missing ports and gaps (3), unknown evidence (2) or local candidates only (0).
No result proves provider reachability. Keep the same node, provider identities, MagicDNS and host key.

Before any change, arrange independent rescue and rollback. Use one network owner. Active-backup with monitored links
and a stable DHCP identity suits a shared trusted LAN. Use separate profiles and route priorities across networks.
Test cold boot with each cable alone, live moves and failback, upstream recovery and dual-cable failover where applicable.
On drift, restore the previous configuration via rescue and recheck both paths.

For each port require fresh, pinned readbacks over Tailscale and Cloudflare independently with no transport fallback.
Only a preapproved restricted profile may omit Cloudflare. Check actual egress, boot, DNS, reconnect time and service continuity.
Use the trusted controller plan and verified observations from the fixture format above. Include one cold row per port,
then one switch row per port without rebooting. The offline checker only evaluates consistency and coverage.
Keep independent receipts private. Missing checks block acceptance without disabling recovery.

In a disposable Linux lab with namespaces, bonding, iproute2 and ping, run `sh test/uplink-lab.sh` as root.
Only the physical-device inventory is simulated. The kernel links, failover and bidirectional packets are real.
This exercise does not test providers or persistent boot configuration.

采样前后复核物理口或承载它的逻辑口的全局地址、接口编号、前缀和可用状态。变化返回 UNKNOWN。忽略地址顺序、租约倒计时和无关虚拟口的地址变化。地址只在本机比较，不上报。

The local check compares global addresses, interface indices, prefixes and eligibility twice for each physical port or its master. Changes yield UNKNOWN. Address ordering, lease countdowns and unrelated virtual address changes are ignored. Address values stay local.
