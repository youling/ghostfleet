# K3s · 一代一次 / One creation per generation

[本机入口 / Local input](README.md)

## 中文

面板管理员按原有受信流程安装。在项目不可改的独立目录内放置 client.py、adapter.py、k3s.json 与 receiver.json。每个主体、目标、集群和代次独占一个目录和一个全新空账目录。禁止复制、清空或复用旧账。只允许受管投递身份写入预约和受理记录，观察记录由独立观察方控制，业务用户不得改写账或替换其目录项。不能隔离写者时只做隔离合成演练，不能据此给业务授权。

示意 k3s.json（十键，值均为字符串，示例路径不含任何材料）：

```json
{
  "target": "demo-v1",
  "subject": "demo-writer",
  "generation": "v1",
  "context": "demo-cluster",
  "namespace": "demo-scope",
  "secret": "sample-v1",
  "key": "input",
  "kubectl": "C:\\Managed\\kubectl.exe",
  "kubeconfig": "C:\\Protected\\scoped-config",
  "ledger": "C:\\Protected\\receipts\\demo-v1"
}
```

- receiver.json 沿用本机入口四键。target 一致，argv 固定为解释器、-I、-B、adapter.py。files 固定解释器、client.py、adapter.py、k3s.json、kubectl.exe 等非敏文件的规范绝对路径及原始 SHA-256。不要收录身份材料或其指纹。使用本地固定盘及非重解析路径。不要把实际配置放进仓库。
- 本机标签不证明调用者身份。面板在受信环境核主体、有效期、目标和代次，预置独立的受限原生上下文，验证 API 地址、CA、集群和命名空间 UID。禁止使用管理员配置、任意插件、调试追踪或记录请求体。服务端只给指定命名空间的 create 权限，准入另限唯一对象名、键、类型、不可变性和 request 标签，拒绝覆盖与越权。先独立验证约束。账号与受信运行环境、适配器的生命周期由面板负责。
- 适配器只用 kubectl create -f -，标准输入传不可变 Opaque Secret，标签 request 为原 UUID。只消费返回的 metadata.uid。没有 get/list Secret 权限需求。合成模式只接受 64 字节小写十六进制格式，格式本身不证明来源。使用 client.py 的 synthetic 模式独立生成。
- 先独占创建 claim.json 再派发。缺输入、合成格式错误或缺发行配置可返回 REJECTED。重复提交、异常退出、超时、身份拒绝以及无法核准的结果保守返回 UNKNOWN。即使同号也不要再发。原请求号查询不访问集群。账或回执不全时保留现场，交受信观察方按原号查清。安装及固定文件保持完整时，移除发行配置后仍可查回。
- claim.json 只有 target、subject、generation、context、namespace、secret、key、request_id。accepted.json 另有 uid（对象 UID）和 state（ACCEPTED）。面板独立核集群、命名空间、原请求标签、对象 UID 与消费证据后，在同账目录原子发布同十键 observed.json。只允许 ACCEPTED、LOADED、VERIFIED、REVOKED，禁止状态倒退。若创建响应丢失须独立核清原对象，未知仍留 UNKNOWN。观察方不可只凭配额、文件存在或客户端声明证明装载。输出只反映最近受信记录，不保证实时性。
- 先停派并核在途，再撤写、清退消费者和旧对象、核下游失效。观察方记录 REVOKED，查原号并保留脱敏审计后才退役配置。退役后不再能经该客户端查询。第二代另装，旧代禁止复活。服务端拒绝和错位写入应在独立合成范围中验证。

## English

Use the example above with the fixed receiver profile in the local guide. Protect each installation and ledger per principal, scope and generation. Pin all non-sensitive code, the CLI and the ten-field plan. Never hash or distribute the access material. Require a scoped native context, verified TLS, authenticated identity, verified cluster and namespace UIDs, create-only RBAC and admission restricted to the intended name, key, immutable Opaque type and request UUID. Disable body logging. Local names do not authorize a caller. If separate writer and observer controls are unavailable, restrict use to isolated simulations.

The adapter reserves claim.json exclusively before one kubectl create from stdin. No Secret read, automatic retry or second generation in the same ledger. Treat process errors and lost replies as UNKNOWN. Look up the original UUID only. Protect against deletion and rollback of records. The observer verifies the original request and object independently before atomically publishing observed.json. Copy the eight claim fields plus uid and state, matching accepted.json when present. Only the observer can attest loading, application verification and revocation. Status is local last-known evidence. Keep the installation intact through reconciliation. Stop new work, reconcile in-flight operations, revoke write access, verify consumer removal and downstream invalidation, then confirm REVOKED before retiring the installation.

[Panel-only synthetic receipts / 面板侧合成受理账](PANEL.md)
