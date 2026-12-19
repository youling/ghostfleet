# Windows 单个固定作业 / Single fixed Windows job

离线候选。无远程入口、安装器、队列、提权或常驻服务。使用普通用户的 Windows x64 CPython 3.14 标准库。在仓库根执行 `python -B -W error::ResourceWarning -m unittest discover -s windows/fixed_job -v`。测试只运行临时目录的合成脚本，包含真实 Windows Job Object 子进程树。

## 本地接口与信任边界

- 唯一保管方按一个 Work、一个目标、一个操作预置独占的本机 NTFS 目录。一次性调用 `prepare(root)` 建立 state 和代次并返回规格摘要。同键始终映射到同一目录。不得按用户输入拼路径、复制状态、回放旧快照或丢失回执后重新初始化。
- 参照 test_fixed.py 的 setup_slot。profile.json 固定 Work、node_uid、operation_id、会话代次、两个独立主体、执行账户 SID 的 SHA-256、启动器及输入 SHA-256、路由和预算引用、运行秒数和两道 Unix 秒截止时间。规格摘要是除 dispatch_enabled 外所有字段按键排序、紧凑 ASCII JSON 的 SHA-256。用原子替换关闭 dispatch_enabled，禁止新启动。正在执行的任务需要另行取消。观察窗口应覆盖执行和取证时间。
- 仅受信适配器调用 `invoke(root, principal, request)`。前两项由现有认证和绑定提供。请求严格只有 protocol=fleet-fixed-job/v1、action、operation_id、spec_digest。复用固定作业预约语义，read 只返回查验过的结果摘要和逻辑引用，不提供日志游标。提交者仅 start/cancel，观察者仅 status/read。调用方不能选择命令、账号、目录或模型。
- 固定的受信 launcher.py 接收 input.bin 和 state/result.bin 两个绝对路径。脚本、输入及结果分别最多 1 MiB。结果引用按代次指向本地文件，观察时重新校验。标准输出及错误丢弃。只允许经审核的合作式启动器，不能运行任意不可信代码。受管路由、预算实际执行、结果保管及外部副作用由启动器和实例负责。

## 失联与回退

先写 RESERVED，再启动单次监督进程。子进程进入 Job Object、写入 RUNNING 后才允许执行脚本。重复请求只查原件。客户端退出后以原键及摘要查回。取消先记录请求，确认树为空后才签发执行中取消的终态。超时同理。监督进程消失时内核关闭其唯一作业句柄。失联、回执丢失或结果不匹配时返回 UNKNOWN，禁止重投。租约只证明本机锁仍被持有，不证明应用有进展。保留现场，独立核对原代次、结果和外部效果。回退先停止准入、在授权期内取消并核验终态，再撤销入口并保留证据。

未提供身份认证、ACL 配置或安全沙箱。实际接入前须核对唯一映射、凭据隔离、受保护且无重解析点的代码与输入路径、私有状态及只读观察边界。测试的主体为模拟绑定，同一账户有文件写权限即能改变证据。未证明远端会话断开、宿主重启、存储回滚或外部进程恢复。Harness 会话始终 UNVERIFIED。

## English

Offline candidate for one trusted launcher on non-elevated Windows x64 CPython 3.14. Run the unittest command above from the repository root. No listener, installation, elevation or scheduler. Use the synthetic setup_slot fixture as the profile reference. The owner alone calls `prepare(root)` once on local NTFS. Persist the returned digest and unique mapping. Never recreate or roll back a slot after losing evidence.

A trusted adapter supplies the protected directory and authenticated principal to `invoke(root, principal, request)`. Only protocol, action, operation_id and spec_digest are request fields. The submitter starts or cancels. A different observer checks status or reads terminal evidence without modifying it. The digest covers the sorted compact ASCII JSON profile except dispatch_enabled. Pin the executor SID digest, session generation, route and budget references, launcher and input hashes. Allow sufficient time for cancellation and observation. The trusted launcher receives the input and result paths. Each file is limited to 1 MiB. Read returns a logical result reference and verified digest, without raw logs.

A durable reservation precedes the one-shot monitor. The gate waits for job assignment and a running receipt. Reconnect to the original operation and digest. A missing owner yields UNKNOWN, never an automatic retry. Cancellation or timeout of a running tree requires verified zero active processes. A lease does not prove application progress. To withdraw, atomically disable dispatch, cancel within the original window, verify effects and retain evidence before removing access.

Live use requires authenticated distinct subjects, owner-protected files without reparse points, isolated credentials, private state, read-only evidence access and an approved launcher enforcing route and budget. This library does not sandbox a malicious same-account process. Verify disconnect behavior in the actual transport. External effects, reboot recovery and Harness continuity require independent evidence.
