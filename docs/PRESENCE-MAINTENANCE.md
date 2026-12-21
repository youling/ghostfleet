# GhostFleet presence maintenance • Linux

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
   Install the distribution's `gpgv`. Never fetch the verification key from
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

## Failure handling

The updater only fetches from the configured HTTPS origin. Redirects,
expired metadata, bad signatures, local drift, a lower version and different
bytes at the same version all stop activation. The ordinary reporter stays
unprivileged. Its response is never an update instruction. Manual and timed
updates share the local lock and recovery journal. On activation failure the
previous files are restored. If interrupted, the next check handles the
journal before any network request. Stop the update timer before an approved
manual rollback and use the previous pinned reporter with the same UID.
Withdraw the faulty release before resuming updates. Retiring or replacing a
signer requires independent local trust maintenance.

## 中文要点

完整纳管要分别验收管理员通道、节点身份和更新状态。心跳成功仅证明上报成功。
新机、恢复和旧机首次升级需由受信安装流程预置专用发行公钥。已具备更新器的
节点会在开机后及联网恢复后的下一轮检查签名版本，失联期间不缓存管理命令。
旧机从未安装更新器时，必须先按原身份和固定摘要引导一次。升级失败先恢复原文件，
再用原节点的新心跳确认实际版本。此通道只覆盖 Linux 心跳上报器。
