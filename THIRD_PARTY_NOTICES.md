# Third-party components

GhostFleet does not bundle or redistribute the following runtime components. Install them from their official distribution channels and follow their own licenses and terms:

- Cloudflare `cloudflared` / Cloudflare Tunnel / Cloudflare Access
- Tailscale `tailscaled` / `tailscale`
- OpenSSH client and server
- systemd and systemd-journald
- GitHub Actions Runner and Actions Runner Controller, referenced as upstream images, Helm charts and workflow actions under `runner/`
- K3s, Kubernetes and Helm, used as external operator tools and runtime

The Cloudflare Worker bundle uses [jose](https://github.com/panva/jose) to verify Access assertions. It is distributed under the MIT license below.

```text
The MIT License (MIT)

Copyright (c) 2018 Filip Skokan

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

The Runner node-slots plugin resolves Go modules listed in `runner/node-slots/go.mod` and locked by `go.sum`, including the Apache-2.0 kubelet APIs and gRPC. Consult the respective module licenses and notices when distributing built binaries. The source tree contains no vendored Go modules.
