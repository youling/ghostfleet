# Third-party components

GhostFleet does not bundle or redistribute the following runtime components. Install them from their official distribution channels and follow their own licenses and terms:

- Cloudflare `cloudflared` / Cloudflare Tunnel / Cloudflare Access
- Tailscale `tailscaled` / `tailscale`
- OpenSSH client and server
- systemd and systemd-journald
- GitHub Actions Runner and Actions Runner Controller, referenced as upstream images, Helm charts and workflow actions under `runner/`
- K3s, Kubernetes and Helm, used as external operator tools and runtime
- [TraceScalpel](https://github.com/youling/TraceScalpel) for the optional Windows pilot. The adapter consumes the upstream executable via its documented Agent API. See [upstream license](https://github.com/youling/TraceScalpel/blob/be57c14c29ff655a67ac5beb8408512be031ff3e/LICENSE) (PolyForm Noncommercial 1.0.0) and notices in the upstream package. [Version pins](windows/tracescalpel.lock.json) identify both source revisions and the SHA-256 values for the archives and executables. No upstream source or binaries are shipped here.

The Runner node-slots plugin resolves Go modules listed in `runner/node-slots/go.mod` and locked by `go.sum`, including the Apache-2.0 kubelet APIs and gRPC. Consult the respective module licenses and notices when distributing built binaries. The source tree contains no vendored Go modules.
