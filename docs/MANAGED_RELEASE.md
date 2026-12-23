# 受管组件复核 / Managed release verification

[Linux 单包升级与恢复 / Linux bundle and recovery](LINUX_BUNDLE.md)

仅在已授权的控制端运行。节点的上报脚本不安装执行器、不代办授权。首次登记或重装后，按原节点已批准的组件清单复核。没有选用的组件不计作缺失。更新前保留完整生效策略及其摘要，包含实例覆盖。实例构建器逐节点生成 plan，before 和 after 为切换前后规范化 JSON 的 SHA-256，rejoin_id 为本次服务端签发的恢复标识，初次登记为 null。不要从心跳重建目标权限。

Run on the authorized controller. Keep the reporter independent of runtime installation and permissions. Reconcile only selected components. The instance builder must use the complete effective policy including overlays, emit before and after fingerprints over canonical JSON and bind the server-issued rejoin_id (null on first enrollment). Never derive desired grants from heartbeat data.

```sh
python3 scripts/verify_rejoin.py --runtime controller.json < evidence.json
```

controller.json contains plan (managed-release/v1, see scripts/managed_release.py) and boot_id from the trusted operator. Supply directory, receipt, policy_digest and probes via separate authenticated readers. The directory is the current node listing. The receipt records the release fingerprint, node, boot, ordinary account, observation time in Unix seconds and each component's SHA-256, service and timer checks. Each probe must correspond to that exact release, node, boot, component and effective policy and have a successful independent outcome after the local observation. Input files are trusted adapter outputs. This comparison does not authenticate files or dispatch operations.

控制端文件包含 plan 和 boot_id。输入分别取自目录、受信采集的本地回执、实际生效策略摘要和逐项远程探针。探针须晚于或同秒于本地观测，绑定同一节点、启动、发布与策略。比较器本身不验证文件来源。不要使用节点自报或模拟探针作生产证据。

Exit 0 verifies selected components only. Exit 3 indicates pending evidence or identity checks, exit 2 inconclusive input. Keep original receipts and re-run only pending checks after recovery. Continue to check Owner, transport, provider identity and cluster membership independently.

退出 0 仅证明选定的组件，3 表示仍有待核对项，2 表示输入无法确认。保留回执并按缺项补验。管理员、传输、提供商身份和集群成员仍单独验收。
