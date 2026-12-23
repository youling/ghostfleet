# Linux 单包升级与恢复 / Linux package upgrades and recovery

研发候选。包版本由 `linux/VERSION` 定义，和心跳协议、上报器版本、节点运行策略各自独立。首次登记仍走已固定的纳管入口。先取得原节点的有效登记，再切换到单包，不用心跳来判断远程权限。

## 构建与职责

- `python3 -B linux/build.py ghostfleet-linux.zip` 从固定文件清单构建。GitHub CI 对同一份输入构建两次，核对字节并保存候选包和 SHA256SUMS。公开包只含通用代码。可由实例发行方通过 `--host` 附加已经审核的独立 Python 应用，身份、配置、凭据及现场回执始终留在包外。第三方系统软件由相应发行方维护。
- `linux/presence/` 分离上报、安装、升级事务、维护、网络检查和旧命令行。通过 `python3 linux/build.py --regenerate` 生成兼容版 `scripts/heartbeat.py`。避免手改生成件。运行中的上报器只含公共函数和采集、报告代码，无安装和更新命令。旧签名发布渠道独立。
- `linux/app.py` 从自身所在版本目录加载组件。systemd 每轮启动新的进程，先读配置再上报。服务指向具体摘要，避免切换中途混用两个版本。独立升级服务按需运行，空闲时无进程，不接收命令。
- 已有 `/etc/ghostfleet` 保存身份。程序解压至 `/opt/ghostfleet/releases/<sha256>/`，`current` 原子切换。保留上版、维护锁及独立的 `guardian.zip`。同版本不同包、降级、切换包类型和修改守护接口均拒绝。未使用的候选暂留，清理时保留 current、上一个版本、待办和守护程序。

## 验收和恢复

1. 在可信发行链中独立验证整个 ZIP 的来源和批准摘要。不能以同一下载位置的校验文件作为发布批准。先在隔离 Linux 验证，不在现役系统直接运行 PR 工件。
2. 经验证后，系统管理员通过 `/usr/bin/python3 -I -B ghostfleet-linux.zip install "$APPROVED_SHA256"` 交给本机 systemd。运行前必须已验证包，因为 Python 在内部复核摘要之前就会加载入口。拒绝未确认归属的服务和旧版上报自动更新器并存，避免两个写入方。不要为试装停用正在工作的签名更新。
3. `pending.json` 表示等待切换，`switch.json` 表示尚未确认。升级服务持锁验证旧版本和配置，在启动前校验新配置，切换后重载 systemd，重启上报服务，核对实际命令、执行时刻、返回码和定时器。失败退回原指向，首次接管失败恢复旧服务。断电后由开机服务处理未决切换。若旧服务也失败，保留未决记录供再次恢复。
4. 检查 `journalctl -u ghostfleet-upgrade.service`、`systemctl show ghostfleet-heartbeat.service` 和控制端独立读回。新包生效只证明本地切换及一次上报。TS、CF、K3s、身份、作业策略、外部可达性和真实授权仍按各自的证据核验。不会自动重启主机、切换集群票或将候选提升为正式版本。

## English operations

Build twice with the command above. Keep the compatibility client generated from the presence sources. The public archive contains no site profile or third-party binaries. An instance publisher may supply a pinned host application. Preserve device configuration outside the release tree. Pair first and use a trusted, independently authenticated archive before running any Python entry point. CI artifacts are candidates only.

The root owner uses the install command above on a paired Linux system with exclusive updater ownership. The boot-enabled oneshot supervises the switch, checks the candidate against existing configuration and restarts the exact reporter generation. It requires a fresh successful exit and an enabled running timer. An unconfirmed switch is rolled back after failure or interruption. Consult the service journal and the controller separately. Preserve the previous generation and pending recovery state. A legacy updater, unknown unit, changed configuration or supervisor change requires separate migration. This does not authorize provider operations, change job limits, reboot the host or prove fleet-wide readiness.
