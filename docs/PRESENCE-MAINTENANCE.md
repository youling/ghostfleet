# GhostFleet presence maintenance • Linux

## Release downloads / 发行下载

From 1.1.7 the updater identifies itself as GhostFleet-Reporter/1 on all three
downloads. It sends no heartbeat credentials. UPDATE_{INDEX,SIGNATURE,ARTIFACT}_HTTP_{403,404}
identifies the failed GET. Check delivery policy for 403 and published paths for 404.
Neither status permits installing an unsigned file. Keep the previous version in place.

从 1.1.7 起，索引、分离签名和程序下载均使用心跳相同的应用标识，不发送心跳凭据。
错误码区分下载阶段。403 先核访问策略，404 复核已发布的路径和版本。两者均保留原版本，
不得跳过签名。旧版如无法获取更新，沿原身份使用经独立核验的固定摘要升级流程。

## Provisioning and recovery

For a reinstalled host, use the [rejoin checks](REINSTALL.md) to reconcile the
original identity, transports and optional Kubernetes membership separately.

For a fully managed node, require a separate administrator access check. The
managed bootstrap uses the bundled read-only SSH profile checker. Even a
successful local profile check leaves the Owner binding and independent
remote proof pending. Record the authenticated controller, immutable node UID,
host identity and actual execution privilege in the deployment's private
inventory. Neither a successful heartbeat nor an SSH profile creates a grant.
Do not add login keys or alter sudo or SSH policy from this installer.

The signed updater covers the presence reporter only. It does not update SSH,
privileged helpers, providers or workloads. Keep the existing enrollment and
recovery channel. Windows needs a separate native rollout.

1. Provision a reviewed, dedicated **public** binary OpenPGP release keyring
   at `/etc/ghostfleet/presence-release.gpg` through trusted host provisioning.
   The file must belong to root and must not allow group or other writes.
   Use the distribution's `gpgv`. Starting with 1.1.8, hosts without gpgv
   can use the Debian 13 `/usr/bin/sqv` verifier with the same keyring and
   detached signature. Verification failure never triggers a second verifier.
   The release builder still uses gpgv. Never fetch the verification key from
   a heartbeat response or the release server.
2. Initial managed install, restore, repair and manual pinned upgrade attempt
   local timer setup. `GF_UPDATE_PENDING` requires follow-up. On an older node,
   first install the reviewed reporter through its existing UID- and
   digest-pinned upgrade path. Repeating a short code only checks registration.
3. With the current reporter and keyring in place, `enable-updates` can
   reconcile the two fixed units. Check `ghostfleet-presence-update.timer`
   and the journal of its matching service. The first check is scheduled
   two minutes after boot and then 15 minutes after each run, plus up to
   two minutes of jitter. A failed fetch leaves the installed version intact.
4. Independently check that a fresh heartbeat reports the expected version
   for the same UID. Timer activation alone does not prove a successful pull.

## Publication

Use canonical LF bytes of `scripts/heartbeat.py`. Sign exactly one ASCII line
ending in LF with a detached OpenPGP signature, in a separate release process.

```text
ghostfleet-presence/v1 stable <major.minor.patch> <lowercase-sha256> <issued-unix> <expires-unix>
```

Set `GHOSTFLEET_PRESENCE_INDEX` to the local index path and put its signature at
the same path with `.sig` appended. Set `GHOSTFLEET_PRESENCE_KEYRING` to the
absolute path of the approved public keyring. Build the existing deployment
release with `scripts/build-presence.mjs` and `gpgv` available. The builder checks
the signature, version, digest and validity period. Renew the signed index
before expiry (maximum lifetime 24 hours), even for unchanged bytes. Without
a current index there is no automatic promotion. Use independent HTTPS
readback of the two stable metadata paths and the content-addressed payload.

### Same-version renewal / 同版续签

Run `scripts/release_presence.py` on the release owner's isolated Linux signer.
Use the approved, immutable source checkout, version, canonical LF program hash,
uppercase primary OpenPGP fingerprint and independent binary public keyring hash.
Pin these values in the release owner's settings. Never derive them from the
download service or a moving branch. The existing signer must be able to sign
without prompting. Do not copy private material to CI, Workers or nodes.

```bash
set -eu
common=(--version "$APPROVED_VERSION" --sha256 "$APPROVED_SHA256"
        --source scripts/heartbeat.py --signer "$PRIMARY_FINGERPRINT"
        --keyring "$PUBLIC_RING" --keyring-sha256 "$APPROVED_RING_SHA256"
        --directory "$NEW_STAGING_DIRECTORY")
python3 -IB scripts/release_presence.py renew "${common[@]}"
```

On success, pass only the new pair and public verification inputs to the
existing builder above. Set `GHOSTFLEET_PRESENCE_INDEX` to the new directory's
`stable.txt`. Use the normal release deployment. Run the following independently
from the same pinned checkout and public inputs, with a copy of the expected pair.

```bash
python3 -IB scripts/release_presence.py readback "${common[@]}" --origin "$NODE_ORIGIN"
```

Schedule the renewal, existing build, publication and readback together in
the approved release pipeline, for example every 12 hours. The CLI alone does
not schedule or deploy. Use a new directory per run. Stop on nonzero exit and
alert the custodian before expiry. Readback compares the exact pair, signer,
time window and payload. A fresh signature for the wrong release, or an older
still-valid index, fails. Check node timers and subsequent heartbeats separately.

在独立签名环境固定版本、LF 文件摘要、主公钥指纹和独立公钥环摘要。每次使用新目录，
可按 12 小时一次安排同版续签、原构建发布与独立读回。有效期 24 小时。任一步失败应
在到期前通知保管人。工具本身不排程、不部署、不向节点下发信任根。仅将签名双件和
公开验签材料交给构建方。读回会拒绝仍有效但非本轮的旧索引。继续核对节点定时器和新心跳。

## Failure handling

The updater only fetches from the configured HTTPS origin. Redirects,
expired metadata, bad signatures, local drift, a lower version and different
bytes at the same version all stop activation. The ordinary reporter stays
unprivileged. Its response is never an update instruction. Manual and timed
updates share the local lock and recovery journal. On activation failure the
previous files are restored. Version 1.1.6 provisions a separate root-only
`/etc/ghostfleet/presence-recovery.py` copy from the verified installation.
The systemd ExecCondition uses it to restore an interrupted upgrade before
the next check, even when the replaced script cannot load. Recovery skips
that check cycle. The guard and the updater share the same maintenance lock
as pairing. A pending journal blocks a new claim. If the recovery copy or
unit itself is missing, use the independently pinned manual upgrade route.
Never overwrite an unfamiliar unit or an older trial timer in place.
Disable and stop the update timer before an approved manual rollback and
use the previous pinned reporter with the same UID. A stopped or disabled
timer stays paused across maintenance. Check the timer after reboot and
use explicit `enable-updates` only when resuming is safe.
Withdraw the faulty release before resuming updates. Retiring or replacing a
signer requires independent local trust maintenance.

## 中文要点

完整纳管要分别验收管理员通道、节点身份和更新状态。心跳成功仅证明上报成功。
1.1.8 起，节点优先使用系统 gpgv，未安装时可使用 Debian 13 自带的 sqv。
两者均只读独立预置的发行公钥和分离签名。验签失败不会更换工具重试，构建端仍需 gpgv。
新机、恢复和旧机首次升级需由受信安装流程预置专用发行公钥。已具备更新器的
节点会在开机后及联网恢复后的下一轮检查签名版本，失联期间不缓存管理命令。
旧机从未安装更新器时，必须先按原身份和固定摘要引导一次。升级失败先恢复原文件，
再用原节点的新心跳确认实际版本。此通道只覆盖 Linux 心跳上报器。

1.1.6 首次启用更新时从已核版本建立独立的离线恢复副本。定时器先核对未决记录，
发生中断时先还原并跳过此轮下载。重新配对与维护共用同一把锁。恢复文件或原单元
本身损坏时走原身份和独立固定摘要的人工救援。回退前禁用并停止自动更新定时器，
撤下故障版本后显式启用并独立读回。旧试验单元有差异时暂停，按原归属处理。
