# 重装后的同身份恢复 / Rejoining after reinstall

## 操作顺序

| 什么时候 | 独立读回 | 不符合时 |
|---|---|---|
| 重装前 | 原 Fleet UID、硬件证据、完整 MagicDNS 名、设备与隧道绑定、各 SSH 入口指纹、原服务名、恢复材料和离机控制台 | 补齐私有记录，禁止将凭据或业务数据写入工单 |
| 首次启动 | 核对硬件与本次 boot ID。重装可能改变系统 ID 和主机密钥 | 名字或地址相同不足以认领。先通过独立控制台确认变化，再按原流程重绑 |
| 恢复登记 | 用原 UID 的恢复票据，确认同一 UID、最新心跳与本次启动一致 | 回执丢失先查原记录。禁止重复建节点或自动信任新主机密钥 |
| 恢复传输 | 分别验证 Tailscale、Cloudflare、普通 Job、Owner 和已登记的专用操作。逐口验证见 [UPLINKS](UPLINKS.md) | 使用真实 systemd 单元名。某一路成功不能证明其他入口的密钥、账号和策略仍在 |
| 恢复维护 | 验证[签名更新](PRESENCE-MAINTENANCE.md)公钥、定时器、实际执行结果和同 UID 新版本读回 | 只有心跳时按固定摘要引导一次，禁止直接信任远端最新脚本 |
| 原节点承担 K3s 角色 | 读原集群身份、Node、Lease 和服务角色。额外核实 Server 的投票、追平及多数 | 见下方分流。不能把主机上线、进程活动或 Agent Ready 计为恢复一票 |
| 恢复业务 | 检查独立调用者、命名空间、存储和落点，再做受限预演和运行验收 | 缺部署入口走平台接入。不要因缺少工作负载身份就退回主机管理员 |

## 按原登记恢复入口 / Reconcile original access

所有节点共用同一规则。原 UID 是索引。设备同名、地址相同、上报成功均不能
代替提供方身份和主机密钥核验。仅有普通入口的主机不会自动获得管理权限。

1. 控制端保存重装前的完整入口清单。用原 UID 完成恢复或重新配对。
   只有成功兑换才创建新的 `rejoin.id`。重新出票不使旧回执失效，成功换代后旧回执失效。
   `join.sh --restore-node` 返回零只表示上报器安装成功。看到
   `GF_REJOIN_PENDING` 或面板提示时继续在控制端验收。不要重领短码。
2. 从已认证的 `GET /v0/nodes` 读当前代次。等待 `CHECK_ORIGINAL_ACCESS`。
   独立确认物理设备、本次启动、完整设备身份和原隧道。新主机指纹只能来自
   独立可信渠道。旧设备离线且原域名对应另一设备时，先核实提供方绑定。
3. 运行下面的只读预检，或由私有控制端在原授权内调用同一模块。
   `APPROVED_PIN_UPDATE_REQUIRED` 后列出待更新的入口。
   `LIVE_PROBES_REQUIRED` 表示仍需逐路取证。两者退出码均为 3。
   新版上线前的历史重装没有代次，禁止用旧心跳合成代次。

```sh
python3 -I -B scripts/verify_rejoin.py --access private-plan.json < private-snapshot.json
```

The trusted controller supplies JSON documents in its own private environment.
Never send them to the node. The CLI prints status codes and lane names only.

| Document | Required fields |
|---|---|
| Plan | `node_uid`, independently verified `boot_id`, `rejoin_id`, timezone-aware `approved_at` and `expires_at`, `providers`, `original`, `approved_pins`, `actors` |
| Snapshot | `node_uid`, authenticated `directory` response, independently read `providers` and `bindings` |
| Providers | Verified Tailscale stable device ID under `tailscale` and, when selected, the original tunnel ID under `cloudflare`. Require the tunnel for direct tunnel routes. |
| Lane maps | Same keys in original, bindings, approved pins and actors. Include `ordinary` and every registered `job`, `session`, `privileged` and `owner_ssh` lane. Each binding has username, transport_mode, ssh_host_key_algorithm and ssh_host_key_sha256. Pins and actor references are strings keyed by lane. |

The Python entry point `reconcile_access` accepts authenticated directory,
provider, binding and probe callbacks. The caller validates the private plan,
its authority and revocation, and returns provider IDs only for verified live
endpoints. An optional private writer must atomically compare the entire old
map, authorization, device IDs, boot and claim against current records. It
can only replace approved pins. Read back before proceeding. On lost replies
stop if the new map cannot be confirmed. Never replay the install on timeout.
Rollback uses the original retained map after independent identity verification.

The probe adapter must obtain fresh, authenticated receipts for the same
node, actor, lane, binding, boot and claim. It must use read-only operations.
Linux administrator lanes additionally require effective UID 0. A helper
probe proves only that helper. Operator login, a missing helper installation,
role changes, and workload access are separate steps. The presence service
has no binding writer or administrator credentials. See
[synthetic fixtures](../test/test_managed_access_rejoin.py) for the complete
adapter contract. These checks do not require Kubernetes.

## 检查当前启动 / Check the current boot

控制端使用可信私有计划和现有只读 Kubernetes 上下文。对应字段取自原资产记录、
已独立验证的本次主机启动和原集群。禁止用待验证对象自行填充预期值。
以下仅为合成占位，实际值留在私域。

```json
{
  "node_uid": "<original Fleet node UID>",
  "node_name": "host-a",
  "boot_id": "<current Linux boot UUID read over verified host access>",
  "cluster_uid": "<original kube-system Namespace UID>",
  "role": "server",
  "context": "approved-reader"
}
```

Feed a fresh authenticated presence response from `GET /v0/nodes` on stdin.
Use the original Fleet node UID, an independently observed Linux boot ID
from `/proc/sys/kernel/random/boot_id`, and role `server` or `agent`.
Keep both files private. Never feed the installer a cluster credential.

```sh
python3 -I -B scripts/verify_rejoin.py private-plan.json < private-presence.json
```

The CLI reads the named kube-system Namespace, Node and kube-node-lease
Lease using the explicit kubectl context. It repeats Node and Namespace
reads to reject replacements during the check. After checking the expected
boot it polls the same Lease up to three times, five seconds apart. A fresh
but unchanged renewal timestamp is insufficient. The Lease must refer to the
same Node UID, have the expected holder and be fresh within the smaller of
its own duration and 180 seconds. The Fleet heartbeat and Kubernetes boot
ID must match the independently observed boot. A stale or conflicting
observation exits 3. Missing fields or unreadable inputs exit 2. Both
require reconciliation, never a blind replacement. Exit 0 covers current
Linux registration and readiness only. It neither asserts voting membership
nor grants scheduling or application access. No API write is performed.

核对当前启动后，最多间隔五秒复查三次同一个 Lease，必须观察到续租时间推进。
即使旧租约尚未到期，时间未推进时也保留未验状态。

## 缺票与旧数据 / Missing votes and old data

- 原盘数据完好时先核对原成员身份和挂载，防止把未挂载当成空盘。新系统无旧数据时，
  原 Kubernetes Node 和 etcd 席位可能继续存在。两者分开核实。
- 三票只剩两票时，不能再停任一健康投票者。确认同一集群、可恢复快照与配套恢复材料、
  两端健康、独立救援、替补就绪及明确的成员变更授权。失主或证据冲突先暂停。
- 只由集群原负责人按托管流程更替确切失效席位。新成员追平后，逐端核对成员表、
  leader、非 learner 投票状态、健康与续租。不能以重置生产集群作为默认回退。
- 只读核验和业务验收分别留证。预演不能证明卷已绑定、Pod 已调度或媒体已加载。

Retain stable Fleet and provider references in private custody. Reconcile
each SSH principal independently after a host-key rotation. A missing mount
can look like a fresh installation. For embedded etcd, preserve surviving
voters, verify backups including the separately protected matching server
token and confirm a recovery path before changing membership. Defer changes
during leadership instability. The original operator verifies the exact
obsolete member, replacement catch-up, voter set and health. Never reset a
live cluster to clear stale registration. Keep workload admission separate.

Consult the upstream manuals for the installed versions, specifically
Kubernetes *Leases*, K3s *Backup and Restore*, and etcd *Runtime
reconfiguration*.

[受管组件复核 / Verify selected managed components](MANAGED_RELEASE.md)
