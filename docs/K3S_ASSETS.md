# K3s 下载前检查 / Pre-download checks

适用于首次纳管、重装与同版修复。系统 APT、独立发行附件与容器仓库分别选源。
本入口只读检查 Linux amd64 版 K3s 二进制和压缩离线镜像。它不自动发现机器、
修改系统源、下载、安装、调整权限或更改集群成员。当前为操作者调用的独立步骤。

1. 按已批准的目标平台、版本与独立核验的发行记录固定资产。使用原发行方的
   release JSON 或由保管方事先审核的同字段快照。不要从缓存目录读取校验依据，
   也不要用最新版本代替原计划。元数据须有 tag_name、draft、prerelease，以及
   assets 内的 name、size、state 和带 sha256 前缀的 digest。
2. 在目标机的已知暂存目录先执行检查。同一主机上的多个已批准目录按就近顺序
   逐个给出。若缺件，在维护工作站使用同一份可信计划和本机已登记的目录再查。
   只传目标缺失且缓存命中的文件。两处都没有的部分走已经批准的上游或备用来源。
3. 用原有受信传输送到独立暂存目录。按同一计划在目标上只指定最终暂存目录重验，
   通过后才交给原安装器。文件可能在核验后变化，安装器仍需自行校验。现役文件
   保持原样。中断后从核对目标开始，不重放安装、注册或成员变更。

```sh
python3 -I -B scripts/k3s_assets.py --version "$APPROVED_VERSION" \
  --platform linux/amd64 --cache "$PRIMARY_DIR" --cache "$SECONDARY_DIR" \
  < "$APPROVED_RELEASE_JSON"
```

The caller supplies the trusted release record independently of the caches.
The script does not authenticate the record. Use it for first enrollment and
recovery on **Linux amd64 targets**. Pass existing local staging directories
in order, omitting the second flag when verifying a single final directory.
The same inspector can run on the operator workstation. Reuse native transport
for missing items. Verify at the destination before activation.

- Exit 0 means every required asset matched somewhere on this machine.
  `selected` is the zero-based index of the first matching directory per file.
  It does not prove remote delivery, installation, or admission.
- Exit 3 means incomplete. `null` identifies each unresolved asset. Inspect
  `checks` in order. Reconcile unreadable or changing files before proceeding.
  Never overwrite a live file on a cache miss.
- Exit 2 means the input or platform needs review. Stop before any transfer.
  Do not substitute an unpinned release or relax verification.
