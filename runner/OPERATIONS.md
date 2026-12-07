# Runner 运维 / Runner operations

## 安装和升级

1. 准备独立的 K3s 集群或经批准的隔离环境、Linux amd64 worker、支持 NetworkPolicy 的网络、kubectl 和 Helm。启用 Node authorizer 和 NodeRestriction admission，验证 worker 身份不能改节点准入标签。给批准的 worker 标记 `ghostfleet.node-restriction.kubernetes.io/runner=trusted-ci`。
2. 在 GitHub 配置获准的仓库或组织范围、Runner Group 和工作流权限。仅让受信工作流访问该组，隔离供应链信任边界。在 `ghostfleet-runners` 命名空间准备 ARC GitHub App Secret，使用引用名传入安装命令。组织范围需要通过 `RUNNER_GROUP` 指定获准的组，渲染各节点池时使用 `--runner-group`。按 [ARC 安装说明](https://docs.github.com/en/actions/how-tos/manage-runners/use-actions-runner-controller/deploy-runner-scale-sets)选择相应权限。
3. 先审阅下方渲染结果。实例 owner 建立两个命名空间，并为控制组件和 Runner 编写各自的网络策略。按 Pod 选择器核对覆盖范围。Runner 默认拒绝进出流量。控制命名空间另配默认拒绝及获准出口。允许必要的 DNS 和可信 GitHub 端点，核验当前 Actions 服务和日志、制品所需的存储目标。对需要 DNS 名称策略的场景使用支持该语义的网络实现或出口代理。安装命令检查指定策略与 Secret 是否存在。
4. 使用明确的 kube context 安装。首次安装和升级均从隔离池开始，确认 GitHub 路由、监听器和实际任务，再扩大准入。

```bash
mkdir -p charts
arc=oci://ghcr.io/actions/actions-runner-controller-charts
for name in gha-runner-scale-set-controller gha-runner-scale-set; do
  helm pull "$arc/$name" --version 0.15.1 --destination charts
done

runner/arc/runner2.sh render charts example-owner/example-ci example-app-secret > runner-rendered.yaml
runner/arc/runner2.sh install charts example-owner/example-ci example-app-secret \
  example-lab-context example-runner-egress example-control-egress
```

脚本校验 chart SHA-256，并用摘要固定 Runner 和控制器镜像。升级时同时核对上游 chart、CRD 和镜像的兼容性。保留所用的 chart、镜像、values 和目标 context。按 [ARC 升级说明](https://docs.github.com/en/actions/how-tos/manage-runners/use-actions-runner-controller/deploy-runner-scale-sets#upgrading-arc)处理 CRD 和控制器变更。回退前暂停池并等工作结束，按复验过的兼容矩阵恢复相应版本。

## 容量与回收

- 静态模式按节点硬反亲和，CPU、内存和临时存储仍由 Kubernetes requests/limits 约束。实例可从 [节点参数例子](examples/node-profiles.json)复制私有 profile。用下方命令生成初始为 0/0 的各节点 scale set。在目标站点设置并验证 Runner Group、路由和上限后再开放新池。
- 可选节点插件在每个选定 worker 本地检查内存、临时存储和 CPU/内存 PSI。资源采样缺失或压力过高会收紧新任务准入，已有 Pod 由 K3s 管理。每个 Runner Pod 要请求和限制一个 `ghostfleet.youling.github.io/runner-slot`。插件的单任务预算须覆盖该节点所有拟接入 Runner 容器的最大内存、临时存储上限。给 kubelet 留主机资源，并核对 K3s 实际使用的临时盘、Node allocatable 及设备插件 socket。
- 部署插件前，在 K3s 1.35 Linux 环境根据实例配置核验 [kubelet drop-in](node-slots/99-runner2-host-reserve.conf.example)、[预算环境文件](node-slots/budget.env.example)和 [systemd unit](node-slots/runner2-node-slots.service)。用 Go 1.25 或兼容的较新版本在 `runner/node-slots/` 执行 `CGO_ENABLED=0 go build -trimpath -o runner2-node-slots .`。按 unit 路径在获准节点部署二进制和预算文件，再观察资源上报。每次滚动安装前验证该节点的 PSI 及 kubelet pod-resources 接口可读。
- 保持 K3s 1.35 默认启用的 `KubeletPodResourcesListUseActivePods`。插件依靠该视图跟踪 `ghostfleet-runners` 命名空间内仍在启动的 `runner` 容器，在 kubelet 确认分配或取消的 Pod 从视图消失后对账。
- 将现有静态池切到插件前，先设所有相关池为 0/0 并确认 Runner 命名空间已清空。保留原 scale set JSON，使用 [prepare_slot_pool.py](arc/prepare_slot_pool.py)对最新 pool 与 Pod 清单生成带 `resourceVersion` 前置条件的补丁，并同步更新声明式 Helm values。遇到资源版本变更重新取样。回退使用 `--rollback-from` 和同样的排空步骤。启池之前确认所有目标节点已上报容量。

```bash
python3 -B runner/arc/render_node_pools.py runner/examples/node-profiles.json rendered-pools \
  --helm "$(command -v helm)" --chart charts/gha-runner-scale-set-0.15.1.tgz \
  --scope example-owner/example-ci --secret example-app-secret
```

启用节点 slots 的新池渲染时添加 `--host-load-slots`。参见 [K3s 配置](https://docs.k3s.io/installation/configuration)和 [Kubernetes Device Plugins](https://kubernetes.io/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins/)。

## 验收和异常对账

- 隔离实验先用 [离线验收脚本](arc/verify-offline.py)核对受限 Pod、权限、取消和清理。测试 Job 用 hostname 标签分别选中两个实验节点，由调度器按节点的当前状态判断能否落位。仅在 `ghostfleet-runner-lab` context、专用的 `runner-lab-server` / `runner-lab-agent` 节点以及引用 `runner2-missing-fixture` 的实验 pool 使用。
- 再用 [GitHub 验收工作流](examples/acceptance-workflow.yml)分别检查成功、确定性失败和取消。把仓库、workflow、commit、run、attempt、job、runner 和 Pod 身份对齐。验证平台确实能下载日志，核验制品并观察 Runner、Pod 回收。单独对账队列耗时和任务耗时。用获准的真实任务确认站点适用性。
- 调用超时或回执不全时，用 [reconcile.py](arc/reconcile.py)只读查询确切的一次执行。结合 Pod/Runner 记录确认是否已有外部效果，再决定是否重试。Job terminal、日志可下载和清理完成分别取证。
- 当 Job 已可见却取不到日志或制品时，先看对应 GitHub 回执和 Runner 出口，区分下载链路故障、工作流自身失败和仍排队。保留必要摘要和状态，按站点数据规则处理原始日志。

## English

### Install and upgrade

1. Start with a dedicated or approved isolated K3s cluster, Linux amd64 workers, NetworkPolicy enforcement, kubectl and Helm. Enable the Node authorizer and NodeRestriction and verify that worker identities cannot change the eligibility label. Label only approved workers `ghostfleet.node-restriction.kubernetes.io/runner=trusted-ci`.
2. Configure the approved GitHub scope, Runner Group and workflow permissions. Admit trusted workflows with a shared trust boundary. Provision the ARC GitHub App Secret in `ghostfleet-runners` and pass its name. For organization scope, supply the approved Runner Group via `RUNNER_GROUP`, or `--runner-group` when rendering per-node pools. See the [ARC install guide](https://docs.github.com/en/actions/how-tos/manage-runners/use-actions-runner-controller/deploy-runner-scale-sets).
3. Review the rendered manifests using the commands above. Prepare both namespaces and the site-specific runner and control network policies. Check the selectors. The runner namespace uses default-deny ingress and egress. Manage the equivalent control namespace boundary separately. Allow required DNS and GitHub destinations, including approved endpoints for logs and artifacts. Use a network implementation or egress proxy that actually enforces hostname rules if the policy depends on them. The install script checks the named policies and Secret exist.
4. Install with an explicit kube context. Check listener readiness, routing, job results and cleanup in the isolated pool before enlarging admission. Retain exact chart archives, image digests, values and context. Use the [upstream upgrade guide](https://docs.github.com/en/actions/how-tos/manage-runners/use-actions-runner-controller/deploy-runner-scale-sets#upgrading-arc) for CRD and controller changes. Pause and drain for a version rollback and restore a verified compatible version set.

### Capacity and recovery

- Static scheduling uses hard pod anti-affinity across the same trusted Runner class. Kubernetes enforces pod resource requests and limits. Copy the synthetic node profile into site-owned configuration and render per-node scale sets with the command above. Pools render paused at 0/0. Check Runner Group, route and capacity before enabling a pool.
- The optional host-local plugin uses RAM, scratch-disk space and CPU/memory PSI. Missing samples and high pressure reduce new admissions. K3s manages already-running pods. Each Runner pod requests and limits one `ghostfleet.youling.github.io/runner-slot`. Size the plugin's RAM and storage per-job budget for the highest Runner container limit on that node. Verify actual K3s scratch storage, kubelet reservations, allocatable resources and kubelet sockets.
- Build on Linux with `CGO_ENABLED=0 go build -trimpath -o runner2-node-slots .` from `runner/node-slots/` using Go 1.25 or a compatible later version. Review the linked systemd, environment and K3s 1.35 drop-in examples above for the target environment. Verify PSI and kubelet pod-resources access and check the advertised resource before admitting jobs.
- Keep `KubeletPodResourcesListUseActivePods` enabled, as it is by default in K3s 1.35. The plugin uses this view to track starting `runner` containers in `ghostfleet-runners` and reconcile grants when kubelet confirms them or canceled pods disappear.
- Use `--host-load-slots` to render new adaptive pools. For an existing pool, pause all affected pools at 0/0 and wait for the runner namespace to drain. Save the original scale-set JSON. Use `prepare_slot_pool.py` with fresh pool and pod reads to generate a resource-version-bound patch, and update declarative Helm values. On resource-version conflict, refresh the inputs. Use `--rollback-from` with the retained snapshot only after pausing and draining again.

### Acceptance and reconciliation

- The offline script selects each lab node by its hostname label on the test Job. The scheduler honors current node availability. Run it only against `ghostfleet-runner-lab` with the two named lab nodes and a scale set that references the missing-fixture Secret.
- The acceptance workflow exercises success, expected failure and cancellation. Correlate repository, workflow, commit, run, attempt, job, runner and pod identity. Verify log retrieval, artifact checks and cleanup separately. Measure queue wait separately from execution. Use approved real work for site acceptance.
- After a timeout or partial receipt, use the read-only reconciler and workload records to establish exact provider and pod state before retrying. Keep job result, log retrieval, artifact verification and cleanup as separately verifiable facts. Diagnose any download failure with the matching GitHub receipt and Runner egress policy. Retain operational evidence according to the site's data rules.
