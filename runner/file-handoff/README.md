# CI 小文件交接 / CI small file handoff

`file_handoff.py` 用 Python 3.11+ 标准库在 Windows、Linux 打包和接收任务文件。只用于获准的 CI 输入与结果。接收方在工作区外的 Job 临时目录暂存，核对任务、方向、有效期、归档的 SHA-256 和每个文件的 SHA-256。归档只接受平铺的普通文件。一个包最多 32 个文件，解压总量上限 1 GiB，有效期上限 24 小时。行内形式的 Base64 上限为 45,000 字符，只用于无敏感的很小样本。实际平台和站点限制可能更低。

```text
python runner/file-handoff/file_handoff.py pack --direction input --task ci-check bundle.zip fixture.txt
python runner/file-handoff/file_handoff.py receive --bundle bundle.zip --direction input --task ci-check --sha256 HEX_FROM_APPROVED_RECEIPT --job-temp JOB_TEMP_DIR
```

替换示例里的哈希和临时目录。双方经独立的获准回执交换摘要，用 GitHub run ID 和 artifact ID 选择准确的包。接收方验证后再交给任务，结果以同一任务标识和 `output` 方向另打一包。任务结束后回收临时目录，按批准的保留期或权限回收 GitHub 制品。

[往返 smoke](../examples/file-handoff-smoke.yml)供实例 owner 在私有消费仓库默认分支验收，支持同仓前序 Run 的精确制品或行内样本。复制时保持辅助脚本路径一致，审核 Runner 路由、工作流写权限和 `actions: read`。测试结果回执提供哈希，工作流上传独立的结果制品。在输出标识和摘要的回执得到核验之后，再接收下载的结果包。业务数据沿各自获准的业务接口处理。

## English

The standard-library CLI works on Python 3.11+ on Windows and Linux. Use it for approved CI inputs and outputs. The receiver stages files in the job's temporary directory outside the checkout and verifies the task, direction, expiry, archive SHA-256 and each file's SHA-256. A bundle contains up to 32 regular files with flat portable names, up to 1 GiB unpacked, and lasts at most 24 hours. Inline input is capped at 45,000 Base64 characters. Reserve it for small non-sensitive fixtures. Provider and site limits may be lower.

In the example above, replace the digest and use a private job temp directory. Obtain the expected digest through an approved receipt and select the precise archive by GitHub run and artifact IDs. Stage files only after validation. Package results with the same task coordinate and the `output` direction. Clean up the job's temporary directory and expire or remove the artifact per site policy.

The [round-trip smoke](../examples/file-handoff-smoke.yml) is intended for the approved default branch of a private consumer repository. The operator can provide either an exact prior run/artifact pair from the same repository or a tiny inline fixture. Keep the helper path aligned and review Runner routing, workflow modification rights and `actions: read` access. The workflow records the result digest and uploads a separate result artifact. Verify its identities and digest before accepting the downloaded result. Business data uses its approved application interfaces.
