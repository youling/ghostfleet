# 工作流路由与恢复核验

仓库获得 Runner 组访问权后，每个 Job 仍由 `runs-on` 选择机器。先检查默认分支，再按实际运行的提交和 Job 核对。一个工作流可以同时使用多种机器。

```mermaid
flowchart TD
    A[非公开仓库清单] --> B{默认分支有工作流吗}
    B -->|无| C[仅记录准入需求]
    B -->|有| D{逐个解析 Job}
    D -->|目标池| E[查 Job 与 Runner 名称]
    D -->|托管标签| F[核对平台和工具依赖]
    D -->|矩阵或复用| G[按实际展开的 Job 复核]
    E --> H[关联 Pod 创建与退出]
    H --> I[核对注销、Pod 和 JIT 删除及终结器]
```

## 检查入口

在已有仓库元数据和源码只读访问的维护环境中使用 Python 3.10+、PyYAML 和已登录的 GitHub CLI。从仓库根目录运行以下命令。示例名称均为占位符。

```sh
python3 runner/arc/audit_routes.py example-org example-ci
python3 runner/arc/audit_routes.py example-owner 'personal-{id}' --personal
```

每次查询重新枚举当前身份可见的私有及内部仓库，固定默认分支提交，按 Git 树读取工作流。输出只留在实例域。退出 0 表示可见工作流中没有待复核项，1 表示存在托管、动态、其他池或复用路由，2 表示读数不完整。空工作流单列。可见范围需对照仓库台账，结果不能证明组准入、在线或执行通过。清单按 Job 定义计数，矩阵按实际任务另查。将命令接入实例现有巡检时，只比较新增或变化项，保留读取失败提示。

## 安装、升级与故障

1. 记录镜像摘要、控制器版本、池名称与仓库范围。重装后读回实际版本，保留宿主预留、每机预算和人工停接状态。
2. 对照真实工作流保存运行时版本、锁文件和离线物料摘要。新镜像要验证 Python 实链、编译器、浏览器、字体、包管理器和临时目录。Windows、容器构建和带发布身份的任务分别验证。保留原测试和失败语义。
3. 独立观察控制面、续租、Listener、池上限、已分配任务和 Pod。短时读取失败不能延长租约。恢复前核对原意图、同代身份、健康、排空、容量和维护记录。超额漂移优先闭锁。
4. 正常缩零时可没有注册 Runner。排队、单机失联、托管计费拦截、检出超时、未知状态和人工停接均不触发云端重派。仅在可信观测覆盖全部合格节点且全部离线、原单无在途、目标环境与计费获准时，才考虑为后续任务切换路由。此检查器只读，不能切换或重派。
5. 保存首次失败和后续成功的独立证据。原始检出清理步骤与控制器资源回收分别核对。回退使用上一个审查通过的工作流与对应物料，保留人工停接和现场原始数据。

## English

Runner-group access and job routing are independent. Run the commands above with Python 3.10+, PyYAML and an authenticated read-only GitHub CLI. Each scan enumerates visible non-public repositories and pins their default branch commits. Keep output private. Exit 0 means no route needs review, 1 flags hosted, dynamic, other-pool or reusable jobs, and 2 means the inventory is incomplete. Check visibility against the intended inventory and inspect actual matrix jobs. Empty workflows prove no execution.

On rebuild, verify the deployed image digest, controller, capacity, maintenance intent and toolchain against each job's lockfiles. Verify Windows, image builds and publication identities separately. Never renew on a failed observation. Check generation, health, drain and capacity before recovery. Preserve manual stops and unexpected capacity changes. Zero idle registrations, pending jobs, checkout errors and billing failures cannot prove a fleet outage. Consider hosted execution only after independent confirmation that all eligible nodes are offline, no duplicate job is outstanding and the execution environment and billing are authorized. This scanner never reroutes jobs. Reconcile registration removal, Pod and JIT deletion and finalizers separately from checkout cleanup. Roll back the workflow together with matching inputs.
