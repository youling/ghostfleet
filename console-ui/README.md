# Console enrollment / 控制台首次纳管

这是同一 Console 的构建源码。唯一运行入口仍是 `console/index.html`。新建节点时，操作员点“添加节点”，选择下位机身份和期望组件，填写名称后直接签发短码。默认流程不需要预先在目标机发起配对。面板在签发前后均提供同一条短命令。

The existing Console uses panel-first enrollment by default. Choose **Add node**, select the identity and desired components, enter a name and issue the code. No prior request from the target is required. The same short command is available before and after issue.

在目标机的 Linux root 交互终端运行面板显示的命令，域名自动带入，只按提示输入一次性短码 `XXXX-XXXXXX`。复制的命令不含短码。请在不含同名文件的目录执行。以下示例使用保留域名，实际命令以当前受保护面板为准。

Run the command from the protected panel in an interactive Linux root terminal in a directory with no existing `enroll.sh`. The domain is supplied automatically. Enter only the one-time code `XXXX-XXXXXX` at the prompt. The copied command contains no code. Examples use a reserved domain.

```sh
wget -O enroll.sh https://node.example.invalid/enroll.sh && sh enroll.sh
# Alternative
curl -fsS https://node.example.invalid/enroll.sh -o enroll.sh && sh enroll.sh
```

“高级方式”保留目标机先配对路径。已有节点重发或升级必须从原节点行操作，核对请求末 12 位，在原终端输入六位短码。旧部署未提供短入口时可继续用高级方式。仅心跳安装需单独选择。签发结果不明时点“核对票据”，沿用原请求，不重复建节点。

Advanced pairing retains the target-first flow. For reissue or upgrade use the existing node row, match the final 12 request characters and enter the six-character code in that terminal. Advanced pairing also works with deployments lacking the short entry. Heartbeat-only installation remains explicit. If the response was lost, **Check ticket** reconciles the original request without duplicating the node.

## Identity and progress / 身份与进度

按操作系统区分设备。此入口仅纳管 Linux 下位机，Windows 工作站为主控端。上报器、SSH、Tailscale、自动更新必选。Cloudflare Tunnel 默认勾选，K3s Agent 默认不勾选，两项可独立选择。旧配置仅在保存时转换，保留已有可选项。当前引导只安装心跳上报器。已领取节点可从节点名下方打开“配置身份和组件”，保存期望配置，无须重领票据。遇到版本冲突时关闭编辑并重新打开该节点。选择不会授予控制权限。

签发后，面板按节点 UID 和本次票据跟踪领取与首报。清除短码不影响进度，确认领取后自动清除短码。等待期间每 5 秒刷新，其他情况按常规 30 秒刷新。可从节点名下方重新打开“纳管进度”。实际服务状态只来自领取后的心跳，未接入的组件没有安装回执。

This entry manages Linux nodes only. The Windows workstation is the controller. Reporter, SSH, Tailscale and automatic updates are mandatory. Cloudflare Tunnel defaults on and K3s Agent defaults off. Both are independent options. Editing legacy preferences preserves optional choices on save. Bootstrap installs only the reporter. After claim, use **Configure identity and components** under the node name to save preferences without a new ticket. Reopen the node after a revision conflict. Preferences grant no controller authority.

Progress matches the node UID and current ticket. Clearing delivery keeps progress visible. A confirmed claim clears the code. Polling runs every five seconds while waiting and normally every thirty seconds otherwise. Reopen **Enrollment progress** under the node name. Only post-claim heartbeats supply observed service states. Unintegrated components have no installation receipt.

## Build and verify / 构建与验证

在仓库根目录运行，使用 Node 22+。浏览器测试用本地 Chromium，可将 `CHROMIUM_PATH` 指向现有可执行文件，或使用与锁定 Playwright 版本匹配的已安装浏览器。可选 `GF_SCREENSHOT_DIR` 指向现有目录，保存合成界面截图。测试拦截所有请求，仅以合成材料调用仓内 HTTP 与状态处理函数，不运行引导命令。

Run from the repository root with Node 22+. Set `CHROMIUM_PATH` to an installed Chromium executable or use the matching Playwright browser cache. Optionally set `GF_SCREENSHOT_DIR` to an existing directory. The browser test intercepts all requests, exercising the repository's HTTP and state handlers with synthetic inputs. It never executes the bootstrap command.

```sh
npm ci
npm --prefix console-ui ci --ignore-scripts --no-audit --no-fund
npm --prefix console-ui run build
npm --prefix console-ui test
node --test test/panel-access-ui.test.mjs
npm run check:publication
```

## Integration and licenses / 接入和许可

- `console/app.js` retains access control, polling, writes, recovery and short-code delivery. TanStack Query loads only the operator guide and cancels on unmount. The [API contract](../api/enrollment.openapi.yaml) defines the fields. No parallel router, API service, package runtime or CDN is needed.
- 原生面板保留登录、轮询、写入、恢复和短码展示。TanStack Query 只读取操作员引导，离开时取消请求。构建只向 `console/` 生成 `enrollment.js` 与 `enrollment.css`，不发布依赖目录。
- `src/ui/button.jsx` adapts shadcn/ui `new-york-v4/ui/button.tsx` with Radix Slot and class-variance-authority. [MIT license](LICENSE.shadcn). Scoped enterprise tokens map to the existing light and dark themes, with a 44 px touch target. Icons use lucide-react. Runtime dependency notices are included in the generated JavaScript.
- 按企业 Web 规范将 shadcn/ui 的 Button 适配为局部样式，复用原控制台明暗主题、焦点和状态语义。组件许可见上，运行依赖许可随生成的脚本分发。
