# 跨集群接单 / Cross-cluster routing

三个投票成员中任意两个健康且互通，共享 K3s 可继续调度。只剩一个成员时，原 etcd 保持多数票约束。为了让任意一台合格宿主单独存活时还能接 CI，给每台宿主准备独立、隔离的 Runner 执行环境，例如使用本地存储的单节点 K3s 虚拟机。各自运行 ARC，由 GitHub 分配同一路由的任务。原集群继续承载其他业务。安装器只配置已存在的执行环境。

使用 [GitHub ARC 双活](https://docs.github.com/en/actions/how-tos/manage-runners/use-actions-runner-controller/deploy-runner-scale-sets#high-availability-and-automatic-failover)。各池平时都能接单，分配顺序由 GitHub 决定。故障期间无需改工作流、重新派发或改投票名单。已认领或正在执行的任务仍按原 Run、attempt、Job 和业务效果对账。双活不提供在途迁移。

1. 按[安装前提](../OPERATIONS.md)逐站核对独立电源故障域、启动、控制面、本地存储、DNS、凭据续签、受限出口、日志与制品回传。不能依赖共享集群、另一台宿主的代理或开发工作站。虚拟机与原集群的反亲和规则相互不可见，按物理机合并核算预算，切换前排空同一宿主上的旧槽。
2. 将[合成配置](../examples/ha-pools.json)复制到私有运维区。每个站点指定唯一 Helm release、节点 hostname 标签和目标集群 kube-system 命名空间 UID。用 kubectl --context CONTEXT get namespace kube-system -o jsonpath='{.metadata.uid}' 读取。检查该节点已获准且可调度。不同 UID 只能排除重复目标，仍需确认物理隔离。
3. 组织优先使用 shared-name，同一 runnerScaleSetName 对应不同 Runner Group。每组核对相同的私仓准入边界。工作流只指定公共路由，固定单组会限制回退。仓库级配置使用 owner/repository、移除各站点 group、改用 shared-label。该模式用不同的池名和公共[附加标签](https://docs.github.com/en/actions/how-tos/manage-runners/use-actions-runner-controller/use-arc-in-a-workflow)，需单独验证多池匹配。避免与其他池或托管标签重名。
4. HA 入口需要 Python 3 与 PyYAML。逐站渲染并核对，各站点只引用当地 Secret。获准后逐站安装，控制器和池均使用原版本锁。每站点按需 0–1 个 Runner。安装拒绝 HELM_KUBE 开头的环境覆盖，使用本机受保护的临时目录保存所选上下文的配置快照，退出时清理。安装前检查集群 UID、策略、Secret 引用和渲染字段。网络与 GitHub 准入需独立验收。

    bash runner/arc/runner2.sh render-ha charts private-plan.json ci-a
    bash runner/arc/runner2.sh install-ha charts private-plan.json ci-a context-a runner-egress control-egress

5. 在隔离环境轮换每个站点作为唯一可用站点，停用其他站点及共享控制面依赖，验收原路由真实新任务、唯一分配、日志、制品、回收及恢复后的并发上限。保留 GitHub 回执。回退时先将目标池 minRunners/maxRunners 均设为 0，排空并确认注销，再按原 context 卸载本次池，保留共用资源。

### 按任务需求分配

可在计划顶层加 `"tiers": {"ci-build": {"cpu_millis": 4000, "memory_mib": 12288, "storage_mib": 32768}}`。站点的三项上限都达到门槛才会添加该标签。普通任务使用公共路由，构建使用 `runs-on: ci-build`。先验证各站实际余量、标签匹配和独立出口。上限不保证可用量。没有合格站点时构建等待，禁止自动降档。

## English

An optional top-level `tiers` map (example above) adds a capability label only when all three site limits meet its floors. Use the common route for ordinary jobs and `runs-on: ci-build` for builds. Verify headroom, routing and independent egress at each site. Limits do not reserve capacity. Builds wait when no eligible site survives.

Two connected voters can sustain a three-member control plane. Keep etcd quorum intact when one remains. To keep CI available on any surviving eligible host, provision a separate local execution environment on each, for example an isolated single-node K3s VM with local storage. The installer targets existing clusters. GitHub assigns jobs across active ARC pools without a preferred order. Reconcile claimed work by run, attempt, job and effects before retrying. Running processes cannot migrate.

1. Follow the [installation prerequisites](../OPERATIONS.md#english) at every site. Test independent boot, storage, DNS, credentials, renewal, restricted egress, logs and artifacts with the workstation, shared cluster and other hosts unavailable. Budget across clusters on each physical host and drain overlapping old slots before cutover.
2. Copy the [example](../examples/ha-pools.json) into private operations storage. Bind a unique release, eligible hostname label and kube-system namespace UID per cluster. Confirm independent physical placement and schedulability separately.
3. For GitHub's documented active-active configuration use shared-name with distinct groups granting the same approved repositories. Target the common route without pinning a group. Repository scope uses owner/repository, no group fields and shared-label with distinct names. Validate label matching separately and avoid collisions with unrelated routes.
4. Use the commands above per site with Python 3 and PyYAML. Review rendered manifests before approved installation. Each site scales from zero to one runner. Remove HELM_KUBE overrides and use protected local temporary storage for the selected context snapshot, removed on exit. Cluster UID, policy, Secret reference and typed manifest checks precede changes. Verify effective network and GitHub access independently.
5. In isolation, leave each site as sole survivor in turn. Verify a real new job, single assignment, logs, artifacts, cleanup and capacity after recovery. To withdraw a site, set both limits to zero, drain and verify deregistration, then uninstall only that pool in its original context. Preserve shared resources.
