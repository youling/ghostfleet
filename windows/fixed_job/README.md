# Windows 单个固定作业 / Single fixed Windows job

离线候选。无远程入口、安装器、队列、提权或常驻服务。使用普通用户的 Windows x64 CPython 3.14 标准库。在仓库根执行 `python -B -W error::ResourceWarning -m unittest discover -s windows/fixed_job -v`。测试只运行临时目录的合成脚本，包含真实 Windows Job Object 子进程树。

## 传输适配 / Transport adapter

受信端单独保存 `Binding(root, node_uid, operation_id, spec_digest, generation)`。规格绑定 Work、原提交者、独立观察者、会话代次和输入。每次 `authenticate()` 以调用者自己的身份核对用途、原受理对象、目标、动作、有效期与撤销状态，从受保护记录解析原绑定，返回 `adapter.Grant(actor, target, frozenset(actions), binding)`。不确定就返回 `None`。禁止按请求构造授权，禁止用观察者重算提交键或让其冒认提交者。仅有句柄或旧三元组不能证明对象授权，旧回调须迁移。传输层负责认证及授权记录的保管。

`adapter.discover(binding, authenticate)` 只返回协议与当前动作，空集或无法核验时返回 `None`，上层应省略该条目。提交者最多见 `start/cancel`，观察者最多见 `status/read`。动作还受本次授权、各自期限和停派开关约束。相同视图应供节点列表、工具目录和能力提示使用，不缓存为凭证。`adapter.exchange(binding, authenticate, body)` 每次重新验证。请求仍限 1024 字节 UTF-8 JSON，不新增网络入口。

无原绑定、主体不符或跨对象请求返回 `DENIED`，不表明先前的请求未执行。有效绑定下回执遗失或代次不符返回 `UNKNOWN`，禁止重投。丢响应后，独立观察者在原绑定上用相同操作与摘要调用 `status` 再 `read`。仅成功的 `read` 返回结果引用和摘要。停派后连重复的 `start` 也拒绝，查回沿观察通道。

Persist the original `Binding(root, node_uid, operation_id, spec_digest, generation)` outside the request. The specification binds the work, submitter, observer, session generation and input. On every call the trusted channel authenticates the actual caller and checks purpose, original object, target, actions, expiry and revocation. Resolve the original slot from protected records and return `adapter.Grant(actor, target, frozenset(actions), binding)` or `None`. Never recompute the key as the observer or accept a claimed actor. A handle or the legacy three-tuple cannot authorize a slot. Migrate old callbacks.

`adapter.discover(binding, authenticate)` returns just the protocol and current actions. Omit the entry on `None`. Intersect grants with role and deadlines. Only the submitter can start or cancel. Only the observer can check status or read. Use the same view for node lists, tool lists and capability hints. Each `adapter.exchange(binding, authenticate, body)` rechecks access independently. The UTF-8 JSON frame remains limited to 1024 bytes.

Missing or mismatched grants yield `DENIED`, which says nothing about previous attempts. A missing or stale receipt for an authorized slot yields `UNKNOWN`. Reconcile without resubmitting. After a lost response the observer checks the original operation and digest with status then read. Only a successful read returns the result reference and digest. Disabling dispatch also denies repeat starts. Socket-pair tests use synthetic grants. No listener, real authentication, grant store, model budget enforcement or session continuity is provided.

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

### 取消期限与宿主生命周期 / Cancellation and host lifetime

可选整数 cancel_until 为预约时显式批准的 Unix 秒截止值，纳入规格摘要，满足 submit_until ≤ cancel_until ≤ observe_until。未提供时保留原提交截止值。仅原提交主体在取消期内可取消原代次，停派后不能新开任务。若需覆盖全部运行时间，签发时给取消与观察预留足够时间。已签规格不可原地续期。

外部请求与实际执行宿主应分离。监控继承请求进程的外层 Windows Job 时，宿主关闭可能终止整棵进程树。此时只读查回 UNKNOWN，不重派，不表示会话续接。上线前以实际宿主验证断开客户端仍可查回，并分别验证宿主终止。不得通过脱离系统 Job 绕过管理。

The optional integer cancel_until is a digest-bound Unix deadline between the submission and observation deadlines, inclusive. Omission keeps the original submission deadline. Only the original submitter may cancel before that deadline. Allow time for cancellation and observation when provisioning. Never extend an existing reservation in place.

The execution host must outlive the request. An outer Windows Job can stop an inherited monitor and its children. Reconcile UNKNOWN without resubmission. Test client loss and host loss separately on the actual transport. Do not break away from host supervision.
