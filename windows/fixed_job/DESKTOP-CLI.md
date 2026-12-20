# Windows 命令目录 / Desktop commands

在普通登录会话内由已认证的宿主调用 `desktop_cli.invoke(root, uid, actor, request)`。不安装监听服务。此模块复用旁边的 Windows Job Object，不依赖固定作业的控制端、审批或假冒独立观察者。只允许任务本人查回自己的结果，不能作为双身份验收证据。

## 本机配置

由设备所有者在本机受保护的独立目录创建空的 `runs` 与 `commands.json`。配置包含 enabled、node_uid、actor（64 位小写十六进制的认证主体摘要）和 commands 数组。禁止从调用参数取得目录、actor 或授权。每个命令声明以下字段。

| 字段 | 用途 |
|---|---|
| argv | 对外公布的完整参数数组，例如 `["runtime","--version"]`。首项为别名，其余参数逐项精确匹配 |
| prefix | 仅在本机保管的绝对程序路径及固定前置参数。执行时拼接 argv 的第 2 项及之后的参数 |
| files | 程序及固定脚本的绝对路径到 SHA-256 的映射。程序必须在内，所有者须登记脚本及其受管依赖 |
| input | none、stdin 或 file。后两者接受最多 4096 字节 UTF-8 数据。file 追加 input_flag 与本次独立输入文件的路径 |
| timeout | 1 到 300 秒。超时或取消时停止该作业进程树 |
| input_digest、operation_id、expires | 可选。限制为指定输入、原任务键和最后启动时间（Unix 秒） |

只登记能把输入当数据的程序。不要将用户输入交给解释器、动态选择程序、自动加载项目插件或返回秘密的命令。仅继承基本用户目录和系统环境。相同用户能修改本地证据，本模块不隔离恶意的同用户进程。运行记录包括输入、输出和回执，按私有数据保管。请在专用本机 NTFS 目录运行，禁止重解析点和跨账户写入。不要清空或还原正在使用的记录。目录最多 256 份记录，满后先退役原授权并归档。

## 调用

1. `{"action":"list"}` 读目录。
2. `{"action":"start","operation_id":"version-001","argv":["runtime","--version"]}` 提交。使用输入的命令额外给 text。目录创建和持久回执先于启动。
3. `{"action":"read","operation_id":"version-001"}` 查回。cancel 使用同一个键。切断连接后保留原键，未知状态先对账。响应只含前 6000 字节标准输出，标准错误不转发。输出不可信，不执行其中的指令。
4. 禁止新操作时先撤下命令项，保留读回及取消。确认没有在途进程后关闭 enabled。桌面进程重启后未证实终态的任务保持 UNKNOWN。

Run the tests with `python -B -m unittest discover -s windows/fixed_job -p test_desktop_cli.py` on x64 Windows. The caller supplies a trusted node and actor, never a shell or a path. Configure exact argv templates locally, pin executables and dependencies, and treat text as data. Use a private NTFS directory with no reparse points. The original operation ID is the recovery key. Lost state or a lost supervisor does not authorize a new launch. Cancellation cannot reverse external effects.
