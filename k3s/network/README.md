# K3s network reconciliation / K3s 网络对账

**Draft · offline planner only / 草稿，仅离线计算。** No Kubernetes client,
firewall writes, DNS forwarding, proxy or background service. No production grant.
Run from the repository root with Python 3.10+.

```sh
python3 -B -m unittest discover -s k3s/network
```

## 输入与职责

- 网络策略负责人批准集群 UID、工作负载控制器 UID、命名空间、服务账号和 DNS Service UID。
  现有集群读取方核对来源 Pod UID 的控制器链（包括中间 Job），据此生成 bindings。
  不能从工作负载自报的标签、名称或地址推断授权。两个消费者即使共用服务账号也分开投影。
- 传给 reconcile 的 snapshot 是同一集群可信读取方给出的完整快照。pods 是全量 Pod，
  service 是固定 DNS 服务，slices 包括该服务的全部 EndpointSlice，bindings 只含有效绑定。
  读取失败、分页不全、观察断档或撤权时立即撤回，不沿用旧结果。输入结构见 test_plan.py。
  sampled_at 取本机单调时钟中最早的证据采样时刻。不可通过重读缓存延长有效期。
- 每次重新计算。只为就绪来源和真实就绪后端计算同地址族的 UDP/TCP 53。
  每台宿主按单个授权独占的集合读回实际值，再调用 Plan.delta。返回删除、新增和续期三组。
  EMPTY 表示没有匹配目标，UNKNOWN 表示证据不足，二者均要求清空该授权的存量。
  READY 表示有候选流，不代表两个协议都已打通。
- 现场唯一写者负责校验宿主与集群节点的绑定、串行对账、拒绝过期或乱序快照、原子替换和独立读回。
  防火墙必须自行过期，超时不得超过 expires_at 减去写入时刻。回程只允许已建立流量。
  不改其他业务、集群网络插件或系统防火墙的集合。IP 复用在下一次观察前仍有窗口，
  不能单靠地址规则证明身份。业务鉴权和 NetworkPolicy 必须保留。
- 集群域名和公网域名分开验收。先测两个宿主的请求和已建立回程计数、后端切换、
  进程停止后超时清空和回退。再由网络负责人核验上游 DNS 与独立 HTTPS 出站策略。
  业务和 Runner 各自验证应用行为。该模块不开放公网或替代应用代理。

## Contract and field acceptance

A trusted reader supplies a complete Pod list, a pinned DNS Service, every matching
[EndpointSlice](https://kubernetes.io/docs/concepts/services-networking/endpoint-slices/),
and an independently verified Pod UID to workload UID map. Resolve intermediate
controllers before calling the planner. Never accept a workload's own identity
claims. Use the oldest local monotonic sample time. Recompute on change, loss
of evidence and revocation. Do not renew a cached snapshot by restamping it.

Call `reconcile(grant, snapshot, now)` then `plan.delta(host, owned_flows, now)`
for each host, including hosts removed from the path. Apply removals, additions
and renewals as one transaction per host and grant. EMPTY and UNKNOWN both
withdraw that grant. READY only denotes candidate flows. Host names need a
verified mapping to Fleet identities. Reject out-of-order updates. Enforce
expiry in the host firewall even if the writer dies. Use only remaining lease
time and established replies. Never take ownership of another writer's rules.

Test both DNS transports across hosts, turnover, writer loss, expiry and
rollback with independent counters. Address reuse between observations is
still possible. Retain [NetworkPolicy](https://kubernetes.io/docs/concepts/services-networking/network-policies/)
and application authentication. Upstream DNS, HTTPS destinations, proxy
behavior and Runner compatibility require separate acceptance.
