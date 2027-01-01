# Panel receipts / 面板受理账

[Native adapter / 原生适配器](K3S.md)

## 中文

仅无密合成。此模块只装在面板信任域，复用既有鉴权和存储。没有新增网络服务、身份签发、证据采集或业务入口。无需工作站第二账号。本机目录、屏幕、退出码和客户端报告一概不能作为受理依据。

1. 管理员从受保护登记创建下列 Slot。subject 是实际写入主体，cluster 是稳定集群标识，context 只是上下文。三个身份必须是不同的已核规范主体，拒绝别名混用、过期或已撤授权。每次调用按当前登录和原登记解析，禁止请求方指定角色、槽、回调或证据。只有管理端可开户和封账。不要将 Python 函数直接映射为远程调用。
2. 只在新库 provision 一次。各对象 issue 一次，先提交再经受管渠道发原号。不同对象使用不同 UUID，禁止重用同集群同空间对象名。丢响应由管理员按原槽 load 核回，禁止再发。合成宿主可将原号交给 adapter.py submit UUID，使用模拟创建器及合成标准输入。原 client.py 自选原号，不能代替此步骤。必须由服务端独立强制单次、原号、限名和限键，客户端删账可能再次发起。
3. 观察岗从受信成功创建事件核实际写者、请求标签、集群、空间、对象及非空 UID，结合受保护的代次登记与不可变对象、唯一键准入证据构造下列事实。禁止直接合并客户端字段。配额、预演、单独标签、对象存在、本地三文件均不足。缺任一证明不调用 observe，不申请读取内容。后续装载和验证各需独立同对象证据。只有授权读者从面板实时查回才有效。
4. 受管安装根及全部父目录、解释器、依赖、启动器、配置、CA 和工具均须防投递者修改或替换。可写根中的摘要不可自证。原生账库及旁文件只允许面板服务访问。拒绝失联、缓存读、分叉与旧快照。恢复时先与独立受保护的最新代次及撤销记录对账，无法核对则停用。本模块无法发现整个受信库回滚或管理员篡改。封账只使回执失效，不撤集群权限、不删除对象。失败或竞争后查原号，不自动重试投递。

## English

Synthetic only. Import on the trusted panel behind existing authentication. No listener, credential issuer, collector or production input path. No second workstation account required. Never trust client files, output or exit codes.

Resolve the protected slot and canonical, distinct principals on every call. Check current grants, expiry and purpose outside this module. Never expose callbacks, raw evidence, role selection, issue or revoke to clients. Only the owner provisions a fresh database and issues once per object. Release each committed ID through the managed channel. Recover lost replies via owner load, never reissue or reuse an object name. Pass the reserved ID to adapter.py submit UUID with synthetic stdin and mocked creation. The legacy client generates its own ID. Enforce one creation, label, name and key independently at admission even if the local ledger disappears.

Only an authenticated independent observer builds evidence from a successful create event with actual writer, request label, stable cluster, namespace, object and UID, plus protected registration and immutable single-key admission proof. Quota, dry run, existence, labels alone and client claims are insufficient. Without proof skip observe. Do not fetch contents. Require separate evidence for each subsequent step. Only fresh panel reads count.

Protect installation roots, ancestors, runtime, dependencies, launcher, configuration, CA and tools against submitter replacement. A writable manifest cannot attest itself. Restrict database and sidecars to the panel service. Require a single current authority. Disable reads on outage, forks or restore until reconciled against independent protected generation and revocation history. Whole-store rollback or a compromised panel cannot be detected locally. Revoke terminates receipt trust only. Reconcile by ID after failure or contention. Never resubmit automatically.

## Python contract / 调用约定

~~~python
# Internal calls only / 仅限受管端
j = Journal(db)  # dedicated SQLite, isolation_level=None, legacy transaction control
j.provision()  # once on fresh storage / 仅首次建库
slot = Slot(target, subject, generation, context, namespace, secret, key,
            cluster, observer, reader)
rid = j.issue(slot)
# Exact fields from independent evidence / 必须独立取证
fact = dict(target=target, subject=subject, generation=generation, context=context,
            namespace=namespace, secret=secret, key=key, cluster=cluster,
            request_id=rid, uid=uid, state="ACCEPTED")
ok = observe(j.load, j.cas, slot, authenticated_observer, fact)
result = status(j.load, slot, authenticated_reader, rid)
closed = revoke(j.load, j.cas, slot, rid)
~~~

RESERVED (UNKNOWN) → ACCEPTED → LOADED → VERIFIED. Any step / 任意阶段 → REVOKED.
Use SQLite mode=rw after provisioning. Custom stores must atomically insert unique IDs and objects,
load current records and compare the complete old record before committing a transition.
建库后仅打开已有库。替换存储须原子保证原号和对象唯一、读取最新记录并按完整旧记录条件更新。

## Reserved launcher / 预留号启动器

仅供受信宿主导入 reserved_client.py。本轮只做隔离合成。原 client.py 和 adapter.py 字节不变，旧命令仍自行选号，不能作为预约入口。每个预约单独安装。启动器在受保护的解释器隔离模式下只从核过的固定安装根加载模块。先从受管端核对当前授权、未撤销的预约、集群与配置绑定及准入，再选定一项。不得用本机文件、自填参数或聊天代替受管登记。面板在导入前按实际安装字节校验全部代码和配置，包括启动器本身。禁止用户替换根、父级、依赖、账目录或配置。不能保证时不要提示输入。

在既有 receiver.json 的 files 里另钉相邻 reserved_client.py 和 reservation.json 的绝对路径及 SHA256。后者必须恰好为下列九个字符串，原号来自 issue，cluster 为 1 到 160 个 ASCII 字母、数字、点、下划线、冒号或短横线。其余字段须与 k3s.json 一致。当前 Python 解释器路径须与固定 argv 首项一致。原号不可由输入方选择。调用前保存原号用于对账。

~~~python
# Trusted launcher, simulated receiver only / 受信启动器，仅模拟接收
expected = dict(target=target, subject=subject, generation=generation, context=context,
                namespace=namespace, secret=secret, key=key, cluster=cluster, request_id=rid)
result = reserved_client.submit(expected, lambda: client.material("synthetic"), synthetic=True)
# Separately on the panel / 面板独立查证
state = status(j.load, slot, authenticated_reader, rid)
~~~

先核目标与固定文件，再独占创建 reserved-attempt.json，随后最多调用一次 collect()。返回 bytes，原合成模式限 64 位小写十六进制。普通模式下由应用回调调用 client.material("prompt") 隐藏输入一次，与受管映射组成一份 UTF-8 JSON 字节串，遵守更小的现场上限。普通模式仅在双层模拟测试中验证。禁止在现场切换模式绕过合成约束。发送前复核配置。所有本机结果均为 UNKNOWN，包括本地成功、超时和取消。预检失败不附原号。只按受管端原号核对，禁止重投、清账或改号。服务端仍须独立拒绝错号、旧代和重复创建。

Import reserved_client.py only in an isolated trusted launcher. Synthetic exercise only. The original client and adapter are unchanged. Never use the legacy self-generated ID path for reservations. Use one protected installation per reservation. Before importing, verify installed bytes including the launcher, interpreter, dependencies and configuration from outside the install tree. Prevent replacement of ancestors, roots and ledger. Resolve a current authorized reservation independently from the panel and verify cluster, configuration and admission before input. Never derive expected from local files or user arguments. Keep the original ID for reconciliation.

Add absolute paths and SHA256 pins for adjacent reserved_client.py and reservation.json to receiver.json files. The latter contains exactly the nine strings above. Use the issued UUID and a stable cluster identifier matching [A-Za-z0-9._:-]{1,160}. Other fields match k3s.json. Run the same interpreter as the pinned argv.

After validation, exclusive creation of reserved-attempt.json precedes the single collect callback. Return bytes. Synthetic mode requires 64 lowercase hex characters. In standard mode the application can call client.material("prompt") once inside the callback and combine the input with the trusted mapping into one UTF-8 JSON document within site limits. Test this only with mocked transport and API. Never switch a live profile for testing. Pins are rechecked before dispatch. Every local result is UNKNOWN, even success, timeout or cancellation. Failed preflight omits the ID. Query only the original panel reservation. Never retry, erase the attempt or change IDs. Admission must independently enforce the exact ID, generation and single creation.

Offline test / 离线测试 · python -B -m unittest test_reserved_client.LaunchTests.test_single_json_mock_only
