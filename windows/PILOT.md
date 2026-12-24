# Windows 桌面试点 / Windows desktop pilot

在已登录的普通用户下运行。要求 x64 Windows 10 或 11、x64 PowerShell 7.4 以上、允许执行的可信脚本。缺少运行环境时使用组织认可的安装渠道，签名策略不允许时停止。不要修改执行策略。构建端使用 Python 3。目标机的固定桌面测试不需要 Python、SSH 或可见显示器。

从审定提交执行 `python -B windows/build.py GhostFleet-Windows.ps1`，或取得相同提交的 windows-pilot 制品。用管理方独立提供的 SHA-256 核对，再运行。单个文件包含基线模块、普通桌面、固定作业和命令目录源码，未配置任何业务命令。可选[诊断适配器](README.md)单独维护，包里没有该工具、安装器或部署凭据。

```powershell
if ((Get-FileHash .\GhostFleet-Windows.ps1 -Algorithm SHA256).Hash -ine $ApprovedSha256) { throw 'WRONG_PACKAGE' }
pwsh -NoProfile -File .\GhostFleet-Windows.ps1 -Action Check
pwsh -NoProfile -File .\GhostFleet-Windows.ps1 -Action TestDesktop
```

Check 临时展开并核对文件。TestDesktop 用当前会话号运行固定探针，核对身份、权限和结果后清理临时任务。无登录会话、多会话错配、超时或结果未知时必须先核对任务状态，禁止盲目重试。详见[桌面边界](DESKTOP.md)。此入口不接收外部脚本，不读取应用内容。

## 绑定和切换 / Binding and activation

设备管理方单独确认原 Fleet UID 及 Tailscale 设备 ID，传入后者原样 UTF-8 字节的 SHA-256 小写十六进制。不得凭主机名、IP 或本机自报授予权限。Tailscale 须在线并已开启自动更新。桌面包不会启用服务、写防火墙、改动网络或注册控制面。

```powershell
$binding = @{NodeUid=$ApprovedNodeUid; DeviceSha256=$ApprovedDeviceDigest}
& .\GhostFleet-Windows.ps1 -Action Install @binding
& .\GhostFleet-Windows.ps1 -Action Status @binding
# Verify each package independently before either transition.
& .\Next.ps1 -Action Install @binding -ExpectedCurrent $ApprovedSha256
& .\GhostFleet-Windows.ps1 -Action Rollback @binding -ExpectedCurrent $NextSha256
```

程序在当前用户 LocalAppData 下的 GhostFleet/WindowsPilot 维护独立代次。使用同一用户串行执行，核对回执中的 package、active、changed。首次中断后核实现场，再用原包、原身份继续。切换前复核目标文件、桌面和设备，失败保留原指针。若切换后丢失回执，先用目标包执行 Status。目录漂移、指针损坏或身份冲突应停下复核，保留原始证据。相同用户能修改本地文件，回执仅作本地验证。远程认证、短码签发、被动更新、[固定作业](fixed_job/README.md)及[命令目录](fixed_job/DESKTOP-CLI.md)的启用均需独立交付。

## English

Use x64 Windows 10 or 11 and PowerShell 7.4+ as the signed-in, non-elevated desktop user. Respect local signing policy. Build with Python 3 or use the exact commit's CI artifact. Compare the script to an independently approved SHA-256 before running any action. Check validates the embedded files in temporary storage. TestDesktop runs a fixed, short probe in the same interactive session. It needs no Python, display, SSH or business application on the target.

Supply the independently approved Fleet UID and lowercase SHA-256 of the exact UTF-8 Tailscale device ID. Require an online client with automatic updates enabled. Install verifies the device and desktop before selecting the staged generation. Status verifies the selected files. Changes require the expected current package digest. Rollback uses the independently verified previous package. After interruption, check Status and the task outcome first. Resume initial installation with the original package and identity only. Preserve unexpected files for investigation.

Local files and receipts share the user's trust boundary. No remote access, service, task loop, application command or network policy is enabled. Remote authentication, enrollment tickets and automatic desktop upgrades need separate validation.
