# Windows 登录桌面 / Signed-in desktop

远程 Agent 用已授权的 Windows OpenSSH 和本机 CLI。设备身份、完整 MagicDNS 名与主机密钥按[原生远控](../docs/REMOTE_ACCESS.md)核验。普通命令直接执行。只有工具依赖当前登录桌面时才用本目录脚本。浏览器调试端口仅限本机，连接前核验进程、用户、配置目录与端口归属。诊断工具沿用其原有安装、授权和输入边界。

## 使用

在可信的 Windows 本地目录准备已审核的短任务脚本。用桌面用户本人的非提升权限，核对当前登录会话号，使用本机安装的 PowerShell 7.4+。不要从 SSH 进程的会话号推断桌面会话。原生 SSH 登录若获得管理令牌，此入口会拒绝运行。

Run normal commands over existing authorized OpenSSH. Use this optional script only for a trusted, short local PowerShell script that needs the same user's interactive token. Verify the signed-in session independently. Supply the verified session number and the local file path as PowerShell variables on the host.

~~~powershell
pwsh.exe -NoProfile -NonInteractive -File .\windows\Invoke-InDesktop.ps1 -ScriptPath $localScript -SessionId $verifiedSession
~~~

通过系统任务计划程序按需执行一次。没有监听端口、后台服务、周期触发器、保存密码或自动重试。仅适用于本来就获准在该账户执行代码的主体。进入交互会话可能获得桌面应用的登录状态，需要单独授权。脚本与所在目录必须由受信者控制。输出限少量非敏感 UTF-8 文本，运行期间会暂存到用户本地目录。脚本应显式返回退出码。

The caller must already be trusted for code execution and access to the interactive user's application state. No network listener, credential storage, new account, elevation or recurring trigger. Keep the script and directory private. Return small non-sensitive UTF-8 streams and an explicit exit code. Local temporary files are readable by the same user. This is not a sandbox.

超时、断线或进程异常退出时结果未知，先核对副作用。停止任务无法保证所有子进程都结束。正常退出时撤销任务并移除临时目录。调用方被强制终止时，核实任务和对应同名目录归属后再清理。回退只需停用此调用。

On timeout or disconnect verify the outcome before retrying. A stop request cannot guarantee termination of descendants. If the caller was killed, inspect the matching GhostFleet-Desktop- task and same-named local application data folder before manual cleanup. To roll back, stop using this entry point.

## 本机验收 / Local test

~~~powershell
pwsh.exe -NoProfile -File .\windows\Test-InDesktop.ps1
~~~

在已登录的普通权限桌面测试会话错配、中文读回、标准错误、退出码和超时。Local checks do not establish SSH, cloud-agent or MCP reachability.

退出回执由包装任务先写临时文件，再同目录原子改名。包装任务非零退出、标记缺失或损坏返回 DESKTOP_OUTCOME_UNKNOWN。运行 Test-DesktopExit.ps1 可离线验证。按需启动不依赖计划任务的 ExecutionTimeLimit 保证终止。需要可靠查回或子树清理时，不得把此短任务入口用作持久工头宿主。

The wrapper atomically publishes a complete exit marker. Missing, damaged or unsuccessful wrapper evidence means an unknown outcome. Run Test-DesktopExit.ps1 offline. Do not rely on ExecutionTimeLimit for on-demand tasks or use this short-task helper as a durable worker host.
