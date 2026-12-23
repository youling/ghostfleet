# Linux 单包升级与恢复 / Linux package upgrades and recovery

研发候选。包版本由 `linux/VERSION` 定义，和心跳协议、上报器版本、节点运行策略各自独立。纳管先暂存软件，再沿原面板配对，最后由独立服务确认切换。

## 构建与职责

- `python3 -B linux/build.py ghostfleet-linux.zip` 从固定文件清单构建。GitHub CI 对同一份输入构建两次，核对字节并保存候选包和 SHA256SUMS。公开包只含通用代码。可由实例发行方通过 `--host` 附加已经审核的独立 Python 应用，身份、配置、凭据及现场回执始终留在包外。第三方系统软件由相应发行方维护。
- `linux/presence/` 分离上报、安装、升级事务、维护、网络检查和旧命令行。通过 `python3 linux/build.py --regenerate` 生成兼容版 `scripts/heartbeat.py`。避免手改生成件。运行中的上报器只含公共函数和采集、报告代码，无安装和更新命令。旧签名发布渠道独立。
- `linux/app.py` 从自身所在版本目录加载组件。systemd 每轮启动新的进程，先读配置再上报。服务指向具体摘要，避免切换中途混用两个版本。独立升级服务按需运行，空闲时无进程，不接收命令。
- 已有 `/etc/ghostfleet` 保存身份。程序解压至 `/opt/ghostfleet/releases/<sha256>/`，`current` 原子切换。保留上版、维护锁及独立的 `guardian.zip`。同版本不同包、降级、切换包类型和修改守护接口均拒绝。未使用的候选暂留，清理时保留 current、上一个版本、待办和守护程序。

## 验收和恢复

新机和重复纳管由面板启动器提供三个已核准的参数。仅在独立验证完整包后，从可信的本机终端执行。

```sh
/usr/bin/python3 -I -B ghostfleet-linux.zip enroll "$APPROVED_SHA256" "$ENROLL_DOMAIN" "$BOOTSTRAP_SHA256"
```

程序先在版本目录核验完整文件，再调用该包中的面板入口。新机从终端读取可见短码，沿原协议下载并核验固定的引导脚本。已登记节点复核来源和最近心跳，不再领取短码。已切换节点丢失身份时停止，进入原身份恢复。退出码 3 表示仍需远端核验，不能当作失败重领票据。遇到旧更新器或未决事务先按原渠道恢复，不并行接管。

1. 在可信发行链中独立验证整个 ZIP 的来源和批准摘要。不能以同一下载位置的校验文件作为发布批准。先在隔离 Linux 验证，不在现役系统直接运行 PR 工件。
2. 经验证后，系统管理员通过 `/usr/bin/python3 -I -B ghostfleet-linux.zip install "$APPROVED_SHA256"` 交给本机 systemd。运行前必须已验证包，因为 Python 在内部复核摘要之前就会加载入口。拒绝未确认归属的服务和旧版上报自动更新器并存，避免两个写入方。不要为试装停用正在工作的签名更新。
3. `pending.json` 表示等待切换，`switch.json` 表示尚未确认。升级服务持锁验证旧版本和配置，在启动前校验新配置，切换后重载 systemd，重启上报服务，核对实际命令、执行时刻、返回码和定时器。失败退回原指向，首次接管失败恢复旧服务。断电后由开机服务处理未决切换。若旧服务也失败，保留未决记录供再次恢复。
4. 检查 `journalctl -u ghostfleet-upgrade.service`、`systemctl show ghostfleet-heartbeat.service` 和控制端独立读回。新包生效只证明本地切换及一次上报。TS、CF、K3s、身份、作业策略、外部可达性和真实授权仍按各自的证据核验。不会自动重启主机、切换集群票或将候选提升为正式版本。
5. 同一包仅在上次确认的配置摘要一致且服务健康时跳过重启。变更配置后首次执行需重新验证。回退遇到启动限速只对原上报器重试一次，验证失败保留未决记录。配置或外部服务的独立变更不随代码回滚。读取当前版本的配置插件应全程持有 `upgrade.lock` 共享锁，并拒绝未决事务。

## 节点被动更新 / Node-initiated updates

首次成功切换后默认启用 `ghostfleet-linux-update.timer`。启动约两分钟后检查一次，以后每轮结束 15 分钟后再检查，另加最多两分钟随机延迟。更新程序只下载已签名索引和指定整包。断网、过期、签名不符保留现版，下轮重试。上报定时器和其他组件的维护不变。重复安装尊重人为暂停。升级期间不需要在线控制端。

安装前通过独立可信渠道在目标主机配置根用户拥有的以下两个文件。配置只接受指定四个字段。签名者使用大写完整主指纹，公钥环摘要为小写 SHA-256。这里使用不可用的示例值。文件缺失显示 `GF_AUTOUPDATE_TRUST_PENDING`，仅有定时器不代表已收到发行。

* `/etc/ghostfleet/linux-release.gpg` 二进制发行公钥环。不得在节点上放置签名私钥。优先使用系统 gpgv，未安装时使用 Debian 的 sqv，验签失败不换工具。
* `/etc/ghostfleet/linux-update.json` 更新来源、灰度或稳定通道、签名者及公钥环摘要。主机身份与上报设置仍保存在 `/etc/ghostfleet/presence.json`。新版本覆盖包内默认行为，保留这些本机文件。

```json
{
  "origin": "https://updates.example.invalid",
  "channel": "canary",
  "signer": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
  "keyring_sha256": "0000000000000000000000000000000000000000000000000000000000000000"
}
```

发行方在隔离 Linux 签名机上使用已审核的 ZIP、独立批准的版本和摘要。公开通用包选 `public`，含私有插件的实例包选 `site` 且只在相应私有发行源提供。节点按已安装类型查找。发布方须在有效期 24 小时内续签，索引严格绑定来源、类型、通道和版本。先上传不可变 ZIP，再一起发布索引和签名，独立读回。每轮签发使用新的输出目录。切到 stable 必须为 stable 重新签发。

```sh
# Release owner only. Publish the three output files under /bootstrap/linux/ between steps.
release() {
  python3 -B linux/publish.py "$1" --policy "$POLICY" --keyring "$RING" \
    --source "$ZIP" --pin "$APPROVED_SHA256" --version "$VERSION" \
    --flavor "$FLAVOR" --directory "$NEW_OUTPUT_DIR"
}
release sign
# Publish through the existing release owner, then verify independently.
release readback
```

本机查回版本、摘要、通道、调度、未决事务和最后一次检查结果。先确认最近一次有 `ACTIVATED` 或 `UNCHANGED` 且版本正确，再沿原通道独立核验心跳。需要暂停时仅停用这个更新定时器，保留恢复服务。待办或回退期间先查日志，勿删事务文件。

```sh
/usr/bin/python3 -I -B /opt/ghostfleet/guardian.zip status
journalctl -u ghostfleet-linux-update.service -u ghostfleet-upgrade.service -n 30
```

The first verified switch schedules a check after two minutes and then every 15 minutes after completion, with up to two minutes of jitter. An operator pause survives reinstall. Provision the binary release keyring and JSON above via an independent trusted path, owned by root. Use the full uppercase primary fingerprint and lowercase SHA-256 of the keyring. Missing trust leaves updates pending. The signing key stays with the release owner. Use the commands above on isolated Linux with GPG and an approved package pin. Publish the immutable ZIP first, then the detached signature and index together, and verify the published bytes. Renew before 24 hours. Use separate signed public and private site feeds, with distinct canary and stable indexes. Failed checks leave the installed version in place and retry on the next interval. Check the last result and timestamp, active digest and independent heartbeat. A pending journal takes precedence over new work. Do not delete it. Keep boot recovery enabled even when pausing the update timer.

When gpgv is absent, hosts can instead use Debian sqv with detached signature support. A verification failure never triggers another verifier.

### 配置与守护程序迁移 / Configuration and guardian migration

1.1.0 将上报服务的启动超时与配置修订号随程序一同下发。管理员可在受保护的 `/etc/ghostfleet/linux-profile.json` 中设置 `node_uid` 与 `units`。后者仅含 `ssh`、`tailscaled`、`cloudflared` 三个服务名。无此文件时保留原映射。重纳管与轮询都校验生效值、重启结果和新心跳。回退恢复原映射，身份和凭据不进入升级日志。远程核验待完成仍返回 3。

从 1.0.x 升级须先独立核验新包签名、新旧摘要及原有服务归属。在空闲时由管理员运行以下命令，保留旧守护后再走正常安装或轮询。普通投递端不能迁移守护。

```sh
/usr/bin/python3 -IB ghostfleet-linux.zip migrate "$APPROVED_SHA256" "$OLD_GUARDIAN_SHA256"
```

Release 1.1.0 manages the reporter start timeout and revision. An optional root-owned profile at the path above binds the existing node UID to three service names. Enrollment and polling check effective settings, restart and heartbeat. Rollback restores the prior mapping. The journal excludes credentials. Remote checks can remain pending with exit 3. For a supervisor change from 1.0.x, independently verify the signature, both digests and existing unit ownership before the owner runs the command above while idle. Retain the backup and complete installation or polling. Delivery alone cannot migrate the guardian.

### 受限网络中的签名投递 / Signed delivery without a new listener

从 1.0.2 起，运行 `/usr/bin/python3 -IB /opt/ghostfleet/current/app.py version` 可在不读身份文件、不联网的情况下区分整包版本和上报器版本。仍用守护程序的 status 验证当前摘要。

From 1.0.2, the command above reports both bundle and reporter versions without reading credentials or contacting the network. Use guardian status to verify the active digest separately.

默认走 HTTPS。只有本机管理员在节点策略中显式加入正整数 `inbox_uid` 才改用本地投递，删除该字段即恢复 HTTPS。两种模式共享签名来源、频道、有效期和防降级检查。切换传输不改变心跳或身份。不要将该字段加到签名机策略中。

在可信系统目录下预建 root 持有的 `/var/lib/ghostfleet-linux-inbox`，禁止组和其他人写入目录。仅让投递用户持有三个预建的 0600 普通文件。依次原位写入 `package.zip`、`public-canary.txt.sig`、`public-canary.txt`，后两项按实际类型和频道命名。逐项核对摘要。不可投递密钥或策略。投递端不运行安装命令。半写、过期、签名或摘要错误保留现役版本，下个周期再查，不自动改走网络。未启用该接口的旧守护须先按独立升级流程迁移。

HTTPS remains the default. Only a positive integer `inbox_uid` in the node's local policy selects staged delivery. Remove it to restore HTTPS. Keep the release owner's policy unchanged. The signed origin, channel, lifetime, package digest and downgrade checks still apply.

Pre-create the root-owned directory above with no group or other write access. Only the three pre-created mode 0600 regular files belong to the delivery user. Write the ZIP, detached signature and index in place in that order, adjusting the metadata names to the configured flavor and channel. Verify each digest. Never deliver trust or policy through this directory. The sender does not install. Partial or invalid transfers leave the active version in place until a later poll. There is no network fallback. Older guardians require separate migration first.

### 复用纳管域名 / Use the existing enrollment origin

只为通用公开包开启。沿现有 `scripts/build-presence.mjs --deployment-config ... --output-config ...` 发行流程，在 Linux 构建机上为每条启用的通道设置四个环境变量。以灰度为例，稳定通道将 CANARY 替换为 STABLE。现有上报器的发行参数保持不变。签名和构建可以在不同机器进行，构建无需签名私钥。

| Variable | 值 / Value |
| --- | --- |
| `GHOSTFLEET_LINUX_CANARY_DIRECTORY` | 签发目录绝对路径 / absolute signed output directory |
| `GHOSTFLEET_LINUX_CANARY_POLICY` | 上述本机策略的绝对路径，来源须为节点域名 / absolute policy path bound to the node origin |
| `GHOSTFLEET_LINUX_CANARY_KEYRING` | 独立固定的公钥环绝对路径 / independently pinned public keyring, absolute path |
| `GHOSTFLEET_LINUX_CANARY_SHA256` | 独立批准的 ZIP 摘要 / independently approved ZIP digest |

构建器只读取和发布匹配的三件文件。原始部署配置保留在发行方，输出配置中的摘要由构建器生成。每次构建都要重新传入需保留的所有通道。使用现有 Worker 发布流程后，按上文执行 readback。不得用公开入口分发实例包、凭据或原始配置。未配置的通道返回 404。

For public bundles only, pass all four variables per enabled channel to the existing Linux deployment build. Replace CANARY with STABLE for stable. Keep the original deployment configuration and existing reporter options. The builder verifies each triple and generates the bindings. Provide every channel to retain on each build. Deploy the generated configuration through the established release process and run readback. Unconfigured feeds return 404. Never publish site bundles or local trust settings here.

## English operations

Build twice with the command above. Keep the compatibility client generated from the presence sources. The public archive contains no site profile or third-party binaries. An instance publisher may supply a pinned host application. Preserve device configuration outside the release tree. Independently authenticate the archive before running any Python entry point. CI artifacts are candidates only.

The enroll command stages the package before invoking the panel client. Supply the approved package digest, enrollment domain and separate bootstrap digest. Enter a visible short code only for initial pairing. The panel protocol still fetches the pinned bootstrap. Repeat runs check the same origin and recent report. Missing identity on an active installation requires recovery. Exit 3 means independent remote checks remain pending. Do not claim again. Installed plugins must hold a shared upgrade lock and refuse pending or interrupted switches.

An unchanged package must restart if the last confirmed configuration digest differs. Rollback retries a rate-limited original reporter once. Unconfirmed recovery preserves the journal. Independent external configuration changes remain outside code rollback.

The root owner uses the install command above on a paired Linux system with exclusive updater ownership. The boot-enabled oneshot supervises the switch, checks the candidate against existing configuration and restarts the exact reporter generation. It requires a fresh successful exit and an enabled running timer. An unconfirmed switch is rolled back after failure or interruption. Consult the service journal and the controller separately. Preserve the previous generation and pending recovery state. A legacy updater, unknown unit, changed configuration or supervisor change requires separate migration. This does not authorize provider operations, change job limits, reboot the host or prove fleet-wide readiness.
