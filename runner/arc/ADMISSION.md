# ARC 接单与回退 / ARC admission and rollback

[admission.py](admission.py) 是离线决策工具。只输出单池 JSON Patch 计划，不读取密钥、不连集群、不运行定时器。外部唯一写者负责核验输入、串行化、落盘、执行、回读和告警。未接入写者之前，计划不会停接或恢复实际任务。

## 输入与执行

1. 用现有站点锁串行处理人工停接、维护、恢复和健康检查。先持久化人工意图，每次授权、身份或停接变化都更换 epoch。输入只能来自受保护的站点记录和可信读回，不能接受工作流提供的授权。绑定原集群身份、GitHub 范围、Secret 引用、池 UID 和已批上限。真实值留在站点。
2. 在锁内取最新池对象与下表证据。时间使用 UTC Unix 秒，健康证据截止取各项最早失效点。凭据保管方提供同一绑定的有效性和下次必须复核时间，上限为凭据实际到期时间。撤销立即置无效。没有证明不能用代理状态、Secret 存在或 Pod Ready 代替。不要提交原始 Secret。
3. 执行下方命令。检查退出码及 reason。应用前重核锁、意图、绑定、截止时间及对象版本。限对原对象应用非空 patch，冲突或丢响应先查回。无效输入或 API 失联时告警，保持停接意图，恢复可写后优先对账。不能把本地计划当成远端已停接。
4. 停接只把上限降至零，不取消原单。记录意图、原因、旧上限、版本和实际读回。只有同代健康故障与首次明确启用可在排空后恢复。原因不明、人工停接、维护、超额漂移或错代均不得自动恢复。只在确认本次健康停接已生效后写入 health_fault，开启后消费该记录。持续调度原有检查，周期须早于证据失效，检查中断需独立告警。
5. 现场按池保留旧版本、授权与配置摘要。切换前暂停并等在途结束。核实零容量下 Listener 能就绪，再切换唯一写者。若站点无法提供该证据，保持零并交回现场裁决。验证正常接单、日志、制品、回收及人工停接跨重启不复开。失败时先持久化维护意图，按最新版本落零并排空，恢复上一兼容版本且保持零。复查旧版本网络依赖，不能自行重建代理或网络限制。重新启用须有当前有效意图。

```sh
python3 -B runner/arc/admission.py pool.json grant.json observation.json
```

| Input | Required fields |
| --- | --- |
| pool | Current AutoscalingRunnerSet JSON, explicit minRunners 0 and maxRunners |
| grant | target {namespace,name,uid}, epoch (nonempty string), intent (run, pause or maintenance), limit (positive approved integer) |
| observation | target, epoch, resourceVersion, clock_ok, binding_ok, credential_ok, api_ready, controller_ready, listener_ready, health_until, credential_until |
| Opening from zero | drained (true only after checking jobs, Pods, runners and desired replicas), cause (approved_start or health_fault from the same durable record) |

Boolean evidence must be literal true. See [synthetic examples](test_admission.py). The installer takes a context as its final argument. Remove the two legacy policy arguments. It leaves existing network objects untouched. Check any outstanding changes to other installation modes separately.

## English

This offline planner emits a single capacity patch. It never contacts the cluster or reads secrets. A trusted site writer must validate the cluster, repository or group, credential reference, pool identity and limit. Never trust job-provided inputs. Keep all site data private. Serialize every change under one lock. Persist operator intent first and rotate the epoch on hold, authorization or identity changes.

Use fresh UTC epoch seconds. Set health_until to the earliest observation expiry and credential_until to the next mandatory credential check or actual expiry, whichever comes first. Require current custody evidence and invalidate on revocation. Proxy state, a Secret name and Pod readiness cannot establish credential validity. Schedule checks before expiry and alert independently on missed checks.

Inspect the exit code and reason. Recheck intent, epoch, identity, deadlines and version before applying a nonempty patch. Read back after each effect or uncertain response. Alert on invalid inputs or loss of API access and reconcile outstanding stops first on recovery. A plan alone cannot stop a remote pool. Drain without cancelling jobs. Persist health_fault only after observing the corresponding same-epoch fault stop. Consume the record on reopening. Never infer permission from zero capacity or recover drift, maintenance, unknown stops or operator holds automatically.

Save previous versions, configuration digests and receipts. Drain before switching writers. Verify Listener readiness at zero capacity or hold for site review. Check assignment, logs, artifacts, cleanup and persistence of manual holds across restart. On failure record maintenance, close with a fresh version, drain, and restore compatible paused values and code. Review old dependencies before reopening. Do not recreate prior network restrictions or enable a second writer.
