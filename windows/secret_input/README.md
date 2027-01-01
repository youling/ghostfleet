# 本机独立输入 / Local private input

## 中文

Windows，Python 3.11+。仅在自己信任的本机终端执行。每个安装目录只对应一个经批准的业务、目标、用途和代次。运行前核对面板发布的安装位置与目标名。当前仅做合成验收，仓库没有分发任何业务接收权限。

```powershell
python -I -B client.py demo-v1 synthetic
python -I -B client.py demo-v1 <上次的请求号>
```

首行 PREPARED 只说明本地已分配编号。记录它。结果未知、超时、命令被中断时，第二条只查原号。不要重新提交。若未取得编号，请平台按原身份和目标核账。第二代由平台另行登记，旧端清退后复验。仅在已独立获准且关闭合成模式的部署中，第三个参数才可用 prompt（隐藏输入一行，UTF-8）或 file（本机选择受保护文件，保留全部字节，需要 Tk）。限制 1–65536 字节。不要将值放进对话、命令行、重定向、环境、剪贴板历史或日志。源文件权限、备份和销毁归保管人管理。进程内存不保证擦除。

### 面板安装合同

在项目用户无权修改的本机目录安装 client.py 及相邻 receiver.json。固定解释器、全部接收代码、依赖、父目录、工作目录和运行环境，禁用调试及内容记录。面板从可信发布件独立核对文件摘要。禁止解释命令、批处理和由项目指定路径。示意配置中的标记必须换成核准的本机值。勿提交实际配置。

```json
{
  "target":"demo-v1",
  "synthetic":true,
  "argv":["C:\\Managed\\python.exe","-I","-B","C:\\Managed\\receive.py"],
  "files":{"C:\\Managed\\python.exe":"<sha256>","C:\\Managed\\receive.py":"<sha256>"}
}
```

客户端把 submit 或 status 和 UUIDv4 作为最后两个参数。submit 仅从标准输入给原始字节到 EOF，synthetic 在本机随机生成 64 个小写十六进制字符。status 无内容。适配器 90 秒内退出，标准输出仅允许最多 512 字节 UTF-8 JSON，禁止打印值、内容摘要、原始错误或管理材料。接收器必须自行限制子进程和诊断输出。

```json
{"request_id":"<original-uuid>","state":"ACCEPTED"}
```

| 状态 | 证据 |
|---|---|
| ACCEPTED | 平台已持久接收，目标对象身份可查 |
| LOADED | 指定新 Pod 已从只读挂载实际装载 |
| VERIFIED | 已完成指定消费验收，合成件仅代表合成验收 |
| REJECTED | 明确拒绝且未投递 |
| REVOKED | 已停用并核清旧端与副本 |
| UNKNOWN | 结果无法确定，按原号核账 |

返回码 0 表示前三种状态之一，2 表示本地未发出，3 表示未知，4 表示拒绝或已撤销。用状态区分，不凭退出码宣告业务成功。

**授权必须在受信接收端执行。** 本地摘要只检测已登记文件的变化，不能授予权限。操作人无权直接指定集群、命名空间、键、挂载路径或容器。接收端对提交和查询都核身份、当前范围、期限及撤销，以原主体、固定目标、代次和请求号对账。先持久预留再创建，冲突、旧代不符或未知禁止重发。集群侧用受限身份和准入约束固定不可变 Secret，核对象 UID、实际工作负载和 Pod UID。应用无须读取 Secret API。只回非敏状态，保留对象和消费证据在私域。撤销须验证旧 Pod 退出与下游失效，单删对象不能证明撤销。此工具不持有集群管理材料，不创建凭据库，不验证接收端的业务断言。

## English

Install one protected profile per approved consumer and generation on Windows with Python 3.11+. The example above uses synthetic input only. An operator must protect the directory, interpreter, dependencies, environment and fixed adapter. File hashes detect drift. Enforce identity, scope, expiry, revocation and target restrictions at the receiver for every submission and lookup. Never accept caller-selected endpoints or commands.

Use the commands above. Keep the PREPARED UUID. Supply that UUID as the second client argument for read-only reconciliation after any interrupted or unknown result. Never resubmit on ambiguity. Separately approved non-synthetic profiles support prompt (hidden UTF-8 line) or file (protected local file via Tk, exact bytes). Keep input out of command lines, chats and logs. Input size is 1–65536 bytes. Memory erasure and file permissions remain outside this client.

The fixed adapter receives submit or status followed by a UUIDv4. Read raw stdin to EOF for submit, empty for status. Return only the two JSON fields above within 90 seconds and 512 bytes. Reserve the request durably before creating a scoped immutable Secret. Bind the original principal, generation and object UID. Require actual read-only consumption by the intended Pod for LOADED and a separate application check for VERIFIED. ACCEPTED indicates platform receipt alone. Verify retirement of prior consumers before REVOKED. Exit 2 means not sent, 3 UNKNOWN, 4 REJECTED or REVOKED. Exit 0 requires inspecting the specific state. Private deployment owns evidence, native transport and Kubernetes admission.

Offline test from the repository root / 仓库根目录离线测试

```powershell
python -B -W error::ResourceWarning -m unittest discover -s windows/secret_input -v
```

[K3s 受限创建与原号对账 / Scoped creation and reconciliation](K3S.md)
