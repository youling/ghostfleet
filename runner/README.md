# GhostFleet Runner

GhostFleet 的可选 GitHub Actions 计算组件。ARC 接 GitHub Jobs，K3s 执行 Pod 调度。适用于由实例 owner 审核过的 Linux amd64 CI 工作流。GhostFleet 的节点登记和 SSH 安装与 Runner 部署有各自的入口。

- [ARC 与 K3s 运维](OPERATIONS.md)涵盖安装、容量、升级、验收和异常对账。
- [跨集群接单](arc/HA.md)说明怎样在共享控制面失去多数票时保留独立的 CI 执行能力。
- [小文件交接](file-handoff/README.md)提供 Windows/Linux 通用打包、校验、暂存和清理。
- [验证示例](examples/)包含合成节点参数、隔离验收和任务文件往返模板。工作流需由实例 owner 复制到获准的消费仓库后才会启用。

ARC chart 固定在 0.15.1，Runner 镜像按摘要固定，对应 2.339.1。节点容量插件是可选项，常规静态池每节点至多接一个 Runner Pod。实际节点、GitHub 准入与工作流、凭据、网络规则及运维记录由实例 owner 管理。

## English

An optional GhostFleet compute component for GitHub Actions. ARC connects GitHub jobs to K3s, which schedules the pods. It is intended for owner-approved Linux amd64 CI workloads. GhostFleet node enrollment, SSH setup and Runner deployment each have their own entry point.

- [ARC and K3s operations](OPERATIONS.md#english) covers installation, capacity, upgrades, acceptance and reconciliation.
- [Cross-cluster routing](arc/HA.md#english) covers independent CI capacity during loss of quorum.
- [Small file handoff](file-handoff/README.md#english) provides portable packaging, verification, staging and cleanup.
- [Examples](examples/) contain synthetic node profiles and workflow templates for isolated acceptance and a file handoff smoke. The instance owner enables a template by copying it into an approved consumer repository.

The ARC charts are locked at 0.15.1 and the image digest corresponds to Runner 2.339.1. The node slots plugin is optional. The static pool schedules up to one Runner pod per worker. The instance owner manages nodes, GitHub admission and workflows, credentials, network rules and operational records.
