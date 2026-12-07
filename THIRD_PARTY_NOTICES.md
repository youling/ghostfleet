# Third-party components

GhostFleet does not bundle or redistribute the following runtime components. Install them from their official distribution channels and follow their own licenses and terms:

- Cloudflare `cloudflared` / Cloudflare Tunnel / Cloudflare Access
- Tailscale `tailscaled` / `tailscale`
- OpenSSH client and server
- systemd and systemd-journald
- GitHub Actions Runner and Actions Runner Controller, referenced as upstream images, Helm charts and workflow actions under `runner/`
- K3s, Kubernetes and Helm, used as external operator tools and runtime

The Runner node-slots plugin resolves Go modules listed in `runner/node-slots/go.mod` and locked by `go.sum`, including the Apache-2.0 kubelet APIs and gRPC. Consult the respective module licenses and notices when distributing built binaries. The source tree contains no vendored Go modules.
