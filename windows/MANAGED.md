# Windows 设备级纳管 / Windows machine enrollment

Windows 10/11 x64，需系统级 PowerShell 7.4+、Tailscale 在线、允许自动更新。先在目标机运行 Read-Device.ps1。通过独立资产记录核对设备摘要，不能单凭主机名绑定。独立核验 Manage.ps1 和设备策略摘要后，管理员在本机执行。首次本地投递可带 -InitialOffer，后续只读配置指定的 HTTPS 地址或系统收件箱。

Use Windows 10/11 x64 with machine-wide PowerShell 7.4+, online Tailscale and automatic updates. Run Read-Device.ps1 locally and verify the digest against an independent inventory. A name match is insufficient. Verify the guardian and policy digests independently before running as administrator. Only a new inbox can use the initial seed.

```powershell
./Manage.ps1 -Action Enroll -PolicyPath ./owner.json -PolicySha256 $approved -InitialOffer ./latest.json
& "$env:ProgramFiles\GhostFleet\guardian\Manage.ps1" -Action Status
Get-ScheduledTaskInfo -TaskName GhostFleet-Windows-Update
```

策略为 UTF-8 JSON，含 node、device、channel、key、source。依次为已核验 UID、设备 SHA-256、canary 或 stable、Base64 RSA 公钥 SPKI 和 inbox 或完整 HTTPS URL。不得包含凭据。发行端加载 Publish.ps1 并调用 New-WindowsOffer。先独立审核包摘要，再使用独立保管的 RSA 3072 位或更长密钥签发。每次内容变更递增修订号，程序变化还须递增版本。到期前续签。将单个签名 JSON 原子发布到指定地址或 ProgramData 下 GhostFleet/inbox/latest.json，不在节点放签发私钥。

The UTF-8 owner policy contains node (verified UID), device (SHA-256), channel (canary or stable), key (Base64 RSA SPKI) and source (inbox or full HTTPS URL). Keep secrets out. Dot-source Publish.ps1 on the release host. New-WindowsOffer -Root ./windows returns the canonical package digest. Supply the reviewed PackageSha256, Policy, Signer (independently held RSA 3072+), Revision, Version, Desktop and Timeout to issue a 24-hour envelope. Increase revision for changes and version for new bytes. Renew before expiry. Atomically publish at the configured endpoint or deliver to ProgramData/GhostFleet/inbox/latest.json. No private key is installed.

系统任务开机及约每 15 分钟运行。收件箱需要独立投递方。签发和上传不属于节点任务。网络或签名失败保留现状，检查上次成功时间、有效期和任务结果。任务被禁用或删除、守护程序损坏时用已核验的纳管包重跑。身份丢失、绑定冲突、权限异常须先人工恢复。守护程序单独升级。程序和配置同代切换，读取失败回退。旧代保留。普通用户另行执行 Desktop，验证固定桌面探针。更换中的结果记为未确认。此版本不提供远程桌面授权、心跳注册或 SSH、Cloudflare、K3s 配置。

The system task runs on boot and approximately every 15 minutes. Signing and delivery are external. Network or signature failure leaves the active pointer intact. Check lastSuccess, expiry and the task result. Repair a missing task or guardian using the trusted installer. Identity conflicts and unsafe permissions need owner recovery. The guardian is maintained separately. Program and settings activate together with readback and rollback. Old generations are retained. Use Desktop separately as a limited signed-in user. A concurrent switch yields an unconfirmed result. This does not enroll remote desktop, heartbeat, SSH, Cloudflare or K3s.
