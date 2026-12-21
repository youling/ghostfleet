# K3s 已有成员恢复 / Existing-member recovery

仅用于已部署的 Linux K3s 内嵌 etcd Server。由宿主防火墙维护方接入，默认不启用。保留原成员、数据目录、服务证书和 K3s 配置。程序不安装 K3s，不分配身份，不执行入群、重置、成员替换或工作负载写入。

三票需要两票。缺一台时其余两台可提交，选主期间可能短暂停顿。此时再重启一台会暂失多数，写请求可能超时。用原请求标识查回结果后再决定是否重试。服务进程也可能因丢失选主而退出，须保留原生服务的失败重启机制。启动通过只说明允许尝试启动，不表示 API、仲裁、调度或容器运行正常。

## 升级与回退

1. 逐台升级。先确认独立救援、备份与恢复演练、当前集群和本机 etcd 成员 ID、原数据挂载与配置、服务重启策略、规则前像及唯一写者。失去多数时先在原盘恢复足够的原成员。不要同时重启两台。若当前仅两票健康，优先热切换对端集合，避免为验证而重启。投票替换另行处理。
2. 由现有登记生成下方绑定文件，按本机独立记录指定 UID。确认 K3s 的 node-ip、通告地址和证书仍对应本机。数据库与 WAL 非空只是最低保护，不能证明数据完整或属于该成员。保留原配置校验。禁止自行按名字更新设备 ID。
3. 沿原防火墙的两条 HA 放行规则迁移。以当前规则句柄和内容双重核对，使用下方事务形式，仅替换已确认的规则。确认端口、动作、顺序、接口与原范围完全一致。先做 `nft -c -f`，在同一写锁下确认没有漂移，备好经核验的初始地址对再原子提交。旧规则不明或找不到专用拒绝规则就停止。持久化基线也要同步，重启时从空集合开始。不能整表重载。
4. 安装下列服务，替换旧的全员检查与整表重写逻辑，保留其他启动钩子。原生服务和定时器共享这一个写者。独立读回集合，确认无历史来源且其他业务规则未变，再检查两端 readyz、原投票名单、leader、写入查回和新调度。任何一项未确认都不能宣布恢复。
5. 回退时先停刷新与旧写者，等待在途操作结束。只恢复原两个规则位置和启动钩子，按当前身份重新校验来源，失效来源保持拒绝。不可直接回放旧地址。无法证明归属时清空专用集合并走独立救援。不要用回退改变 etcd 成员或重建数据库。恢复原有全员检查会复现启动阻塞，缺席未解除时保留已核验的局部恢复方案。

## 接口 / Integration contract

Python 3.10+, Linux, systemd, nftables, iproute2 and a Tailscale CLI supporting
`tailscale dns query --json`. Install the script and both units root-owned,
mode 0644, at the paths below and under `/etc/systemd/system`. Keep the profile
and environment root-owned, mode 0600. All placeholders below require local substitution.

维护前用完整 MagicDNS 名分别检查本机与每个在役对端。DHCP 续租或换网后复测。
若本机 Tailscale 解析不可用，先恢复本机解析，不用旧地址填补。保留独立救援。

Before enabling the guard, query the exact bound names (including a final dot)
through the local Tailscale CLI. Require one IN A answer matching the current
device in the network map. Repeat after DHCP renewal or uplink changes.
Failure of this preflight blocks rollout. Retain independent recovery.

- `/etc/ghostfleet/ha.json` is an array of approved server bindings, including Self. Use the existing Fleet node UID, provider stable device ID, verified full lowercase MagicDNS name and approved server tag. No address in this file.
- `/etc/ghostfleet/ha.env` contains `LOCAL_UID`, `DATA_DIR` and `TABLE`, one assignment per line. Use the effective K3s data directory (parent of `server/`) and the existing inet table. The instance owner supplies both files. Never derive local UID from a peer or a DNS answer.

```json
[
  {"node_uid":"<local-uid>","node_id":"<local-device-id>","host":"<local-fqdn>","tag":"tag:server"},
  {"node_uid":"<peer-uid>","node_id":"<peer-device-id>","host":"<peer-fqdn>","tag":"tag:server"}
]
```

Example transaction shape for hosts already using return-before-drop semantics on these exact ports. The host owner must adapt handles and preserve existing interface, port and verdict restrictions. Seed only pairs independently checked against current bindings. An empty set denies every HA peer until refreshed. Do not introduce a general established-connection bypass before this check. Keep service mTLS and independent Agent rules.

```nft
add set inet TABLE gf_ha4 { type ipv4_addr . ipv4_addr; flags timeout; timeout 90s; }
replace rule inet TABLE CHAIN handle TCP_HANDLE iifname "tailscale0" ip saddr . ip daddr @gf_ha4 tcp dport { 2379, 2380, 6443 } counter return
replace rule inet TABLE CHAIN handle UDP_HANDLE iifname "tailscale0" ip saddr . ip daddr @gf_ha4 udp dport 8472 counter return
```

Use the following in the existing server unit, **replacing** the all-peer check only. Preserve its local configuration checks. Order after the host firewall and tailscaled. Use a shared host network namespace and shared /run for both callers. Run daemon-reload, start the oneshot, verify its result and enable `ghostfleet-ha.timer` with immediate activation. Check the timer and journals after reboot.

```ini
[Service]
EnvironmentFile=/etc/ghostfleet/ha.env
ExecStartPre=/usr/bin/python3 -I /usr/local/lib/ghostfleet/peer_guard.py --bindings /etc/ghostfleet/ha.json --local-uid ${LOCAL_UID} --data-dir ${DATA_DIR} --table ${TABLE}
```

## English

Opt-in for existing Linux K3s embedded-etcd servers. The guard checks for a nonempty database and WAL. Verify the mounted data directory, original member, runtime addresses and certificate separately. It cannot validate a snapshot or repair a lost database. Never reset, rejoin, rename or replace a voter on a failed check. See [K3s embedded etcd](https://docs.k3s.io/datastore/ha-embedded).

- An invalid profile, untrusted Self, failed local DNS/interface check or missing data blocks local startup. Each remote must independently match its device ID, role, unique name, online network map entry, unique IPv4 ownership and DNS. Conflicts affect each claimant. A missing peer, a reinstalled device with the old name or a failed remote lookup removes that peer alone. Zero trusted peers still permits the original process to start. No network observation establishes a vote.
- A locked oneshot replaces only source/destination pairs in the dedicated set in one nft transaction. Failed observations or updates trigger an empty-set attempt and nonzero exit. If the write fails, confirm actual state independently. Leases expire 90 seconds after the last successful installation, even if the 20-second renewal stops. Monitor failed refreshes. The window starts at installation, not at an upstream change. Provider visibility and DNS freshness still matter.
- Upgrade one host at a time using the transaction and units above. Verify backup recovery, independent access, single ownership, live handles and unchanged rule bodies before applying. Keep unrelated rules and original data. Avoid restarting a second voter while one is down. Three voters tolerate one loss, with possible election delay. A second outage temporarily prevents commits. Keep native restart on failure for survivors that exit during election loss. Reconcile timed-out writes by ID. Check both APIs, original voter IDs, leader, independent write readback and fresh scheduling.
- To roll back, stop the timer and drain the writer. Restore only the previous hooks and two rules, excluding stale or unverified sources. Restore the persistent firewall baseline too. If identity is uncertain, empty the dedicated set and use independent rescue. Reinstalling an all-peer gate during a peer outage can block restart again. Keep a verified partial-recovery path available.

## 隔离测试 / Isolated tests

```sh
python3 -B -m unittest discover -s k3s/ha
# Disposable root Linux VM only, never an enrolled host. Use an approved local binary outside /tmp.
sudo env CHECK_EXPIRY=1 bash k3s/ha/lab.sh /opt/lab/k3s
```

仅使用一次性实验机。额外需要 Bash、curl、util-linux、独立网络及挂载命名空间、veth、bridge、足够内存。实验会创建全新的三成员测试集群。测试使用合成设备、DNS 和工作节点，实际运行 nftables、K3s Server、内嵌 etcd、API 和调度器。检查 Pod 绑定，不运行容器。无真实凭据或生产集群接入。

Use a disposable VM with Bash, curl, util-linux, namespace support, veth, bridge and enough RAM. The optional lab creates a fresh three-voter fixture inside private namespaces. Provider data, DNS and the worker Node are synthetic. nftables, K3s servers, embedded etcd, API and scheduler are real. Each scenario removes a different server, checks single-loss scheduling, stops another, checks failed writes and absence after recovery, and verifies fresh bindings with the original voter IDs. No kubelet, image pull, running container, production service manager or live tailnet is tested.
