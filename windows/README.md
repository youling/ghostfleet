# Windows x64 · TraceScalpel

> **逆向分析工具，审慎使用。** 安装前请阅读[控制端安全与责任限制](../SECURITY.md)。仅在自有或已获得明确授权的设备上，按批准的用途和数据范围使用。无法保证控制端可信时，请勿启用。保护控制端、发布渠道、运维身份和凭据是部署方的责任。在法律允许范围内，作者及维护者不对控制端失陷、凭据泄露或滥用造成的损失承担责任。
>
> **Reverse-engineering tool. Use with care.** Read the [security and liability notice](../SECURITY.md) before installation. Use only on systems you own or are expressly authorized to manage, within the approved purpose and data scope. Leave disabled if controller trust is uncertain. Operators are responsible for protecting controllers, release channels, identities and credentials. To the extent permitted by law, authors and maintainers disclaim liability for losses arising from controller compromise, credential exposure or misuse.

## 范围与安装

本地试验组件。Windows x64，PowerShell 7.4+，普通非提升账户。独立安装于当前用户的 `%LOCALAPPDATA%\GhostFleet\TraceScalpel`。使用受信的代码、版本锁和该用户独占的目录。未安装时保持关闭。不要将目录、版本锁、压缩包路径或脚本参数交给远程用户自由指定。

[TraceScalpel](https://github.com/youling/TraceScalpel) 用于 Windows 逆向分析、行为观测和故障诊断。完整工具可记录敏感信息。GhostFleet 按[上游接口](https://github.com/youling/TraceScalpel/blob/be57c14c29ff655a67ac5beb8408512be031ff3e/docs/AGENT-API.md) 调用普通入口，仅提供能力查询和合成自检。不会安装管理员采集入口、发起目标录制、上报观测原文、启动常驻服务或开放远程端口。已有系统账户的独立权限不受适配器限制。详情见[第三方声明](../THIRD_PARTY_NOTICES.md)。

从仓库根目录按需运行。安装默认采用 [0.1.1 预发行版](https://github.com/youling/TraceScalpel/releases/tag/v0.1.1)。0.1.0 仅作兼容和回退试验。风险提示写入标准错误，成功时标准输出为一条 JSON。

```powershell
./windows/TraceScalpel.ps1 Status
./windows/TraceScalpel.ps1 Install
./windows/TraceScalpel.ps1 Check
./windows/TraceScalpel.ps1 SelfTest
```

- `Status` 仅读取版本指针。用 `Check` 重新核验可执行文件摘要并运行能力发现。只有 `checked=true` 代表本次核验成功。
- `SelfTest` 仅运行上游自有合成活动，包括回环通信与临时文件。成功返回 `fixtureEvents=5`。它不能证明远程对话、管理员权限、真实采集或重启恢复已通过。
- `Install` 可重复执行。离线时加 `-Archive <本地发行包路径>`。默认从 GitHub 获取固定包，核对 ZIP 和普通程序的 SHA-256，核对版本、平台、普通令牌与 API 合同后原子切换。版本锁在[此处](tracescalpel.lock.json)，摘要用于与已评审版本比对，不提供独立发布者签名。升级须审查目标提交、包、许可和锁文件，保留可回退版本。没有自动跟随最新预发行版。
- `Rollback` 重新验证并切换到上一个已装版本。首次安装没有前一版本。坏包或核验失败不会晋升版本。若当前文件已损坏，使用 `Install -Version <已固定版本>` 修复或回退。超时结果未知，先核对原进程状态。并发占用时报错，等先前操作结束后用 `Check` 复核。
- `Disable` 清除活动指针并保留缓存。恢复时重新运行 `Install`。禁用后适配器不再调用程序，不撤销操作系统权限，不删除已有文件。怀疑控制端失陷时按安全说明处置。
- `./windows/Test-Contract.ps1` 用合成响应验证合同。`./windows/Test-TraceScalpel.ps1` 在独立临时目录测试两个固定发行包，可传 `-PackageDirectory` 指定离线目录。

## Installation and recovery

Local pilot for Windows x64 and PowerShell 7.4+ under a non-elevated account. Use trusted scripts, pins and a private per-user directory. The default is `%LOCALAPPDATA%\GhostFleet\TraceScalpel`. Do not expose paths, release pins or script arguments as remote inputs. The upstream diagnostic suite can collect sensitive data. This adapter installs only the regular executable. It supports discovery and a synthetic fixture via stdio. It installs no privileged capture helper, listener or resident service. It cannot constrain other software running as the same user.

Run the commands above from the repository root. Installation warnings go to stderr. Success returns one JSON response on stdout.

- `Status` reads the pointer. `Check` verifies the executable and API. `SelfTest` returns a count of five synthetic events including loopback and temporary file activity. These local checks do not verify remote access, target recording or restart recovery.
- `Install` selects pinned prerelease 0.1.1. Pass `-Archive` for offline use. The archive and regular executable must match reviewed SHA-256 pins. Version, platform, privilege and contract checks precede atomic activation. Pins are not publisher signatures. Review releases, licenses and hashes before changing the lock, retaining the fallback entry. No unattended upgrades.
- `Rollback` rechecks the previous installed version before switching. The first install has no fallback. If damaged, repair with `Install -Version <pinned-version>`. A failed update does not promote a candidate. Reconcile timeouts before retrying. Check again after any competing writer exits.
- `Disable` clears the active pointer. Cached files and OS permissions remain. Run `Install` to enable again. Follow the security notice for suspected compromise.
- Run `Test-Contract.ps1` for synthetic contract checks and `Test-TraceScalpel.ps1` for isolated Windows lifecycle tests. Optionally supply both official ZIPs via `-PackageDirectory`.

### 指针与退役 / Pointer retirement

查看 active_pin 和 previous_pin。NONE 表示没有指针，LEGACY 表示旧格式缺少摘要，RETIRED 表示锁表已移除该版本，CHANGED 表示记录的摘要与当前锁表不符，PINNED 表示指针摘要和当前锁表一致。Status 不执行程序，无法证明文件完整。旧指针可用当前获准的版本显式 Install 迁移。未获准或摘要变更的指针不能直接 Check、自检或 Rollback。核验后显式安装获准制品方可切换。Disable 不依赖旧锁条目。超时尝试停止进程树并等待主进程，结果仍未知，重试前须另验子进程和副作用。

Inspect active_pin and previous_pin. NONE means absent, LEGACY has no recorded digest, RETIRED has no current pin, CHANGED disagrees with the pin, and PINNED matches the recorded digest only. Status does not check the file. Explicit Install verifies the reviewed build and records its digest. Retired or mismatched pointers cannot be executed by Check, SelfTest or Rollback. Disable needs no old pin. A timeout attempts tree cleanup and waits briefly for the parent. Reconcile descendants and effects before retrying.
