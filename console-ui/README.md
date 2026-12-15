# Console enrollment / 控制台首次纳管

这是同一 Console 的构建源码。唯一运行入口仍是 `console/index.html`。操作员点击“添加节点”进入完全纳管引导，另选“仅心跳”才会使用原有上报器安装流程。配对后核对终端显示的请求末 12 位，在原终端输入短码。主机与上报器阶段不证明 SSH 或网络接入已通过。

This source builds the enrollment section of the existing Console. Add node starts the managed flow. Heartbeat-only installation is explicit. Match the last 12 characters on the target, then type the one-time code in that terminal. Host and reporter evidence does not establish SSH or network access.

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
