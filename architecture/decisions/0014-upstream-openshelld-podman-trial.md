# 0014: Trial upstream openshelld with Podman on Apple Silicon; keep Linux MicroVM as the production target

**Status**: Approved for controlled integration trials · **Date**: 2026-12-27 · **Adds to**: [0002](0002-review-fixes.md), [0006](0006-model-relay.md), [0012](0012-four-accounts.md)

## Context

Starting with OpenShell `v0.1.13`, core releases in `ai-openshell/openshell` no longer publish `.deb`, `.rpm`, `snap`, or the Docker, Podman, and VM compute driver binaries. Those moved to:

- `ai-openshell/desktop` (builds `openshelld`, the unified gateway binary with linked compute drivers)
- `ai-openshell/packages` (Linux `.deb` and `.rpm` packages bundling `openshell`, `openshelld`, guest kernel, sandbox, and supervisor)
- `ai-openshell/sandbox-kernels` (shared Linux LTS guest kernel)

On Apple Silicon macOS, upstream CI builds `openshelld` with `--no-default-features --features driver-docker,driver-podman`. It does **not** build the `libkrun` VM driver for macOS. No published `ai-openshell/desktop` release binary exists yet (only tag `v0.1.14-pre.2` and `main`).

The project needs to move off the legacy `v0.1.12` three-binary download without maintaining a fork, while keeping strong MicroVM isolation as the production requirement.

## Decision

1. **Approved for controlled integration trials (Option B):** Build **unmodified upstream** `ai-openshell/desktop` (`openshelld`) on Apple Silicon with the **Podman driver** (`--no-default-features --features driver-podman`), schema v2 configuration, and supported CLI/service lifecycle interfaces.
   - Use synthetic data, disposable credentials, and isolated test workspaces only.
   - Do **not** fork OpenShell, patch its security supervisor, or maintain a custom compute driver.
2. **Retained production reference architecture (Option A):** Keep **Linux with KVM** running the upstream `ai-openshell/packages` distribution (`openshelld` + `openshell-driver-vm` + pinned guest kernel) as the target architecture for MicroVM-equivalent isolation.
3. **Record provenance for every upstream build:** Capture exact source revisions for `ai-openshell/desktop` and `ai-openshell/openshell`, `Cargo.lock` hashes, toolchain versions, exact build commands, and binary SHA-256 checksums.
4. **Preserve all independent controls:** Separate host accounts ([0012](0012-four-accounts.md)), host-held model keys ([0013](0013-model-server-and-its-key.md)), the request checker and model relay ([0006](0006-model-relay.md)), Tailscale + Nginx + oauth2-proxy + Entra MFA ([0003](0003-guard.md)), controlled file transfers, and the emergency stop script remain unchanged and mandatory.
5. **No permanent weakening of production requirements:** Passing Podman integration trials proves API, lifecycle, policy, and relay integration—**never** MicroVM-equivalent isolation.

## Isolation differences (Podman trial vs. MicroVM target)

| Property | Podman trial on Apple Silicon (Option B) | MicroVM target on Linux KVM (Option A) |
| :--- | :--- | :--- |
| Guest kernel | Shared kernel inside the Podman machine Linux VM | Dedicated guest kernel per sandbox MicroVM |
| Sandbox boundary | Linux containers (namespaces, seccomp, Landlock, `network=none`) inside Podman machine | Hardware-virtualized MicroVM (`libkrun` + KVM) |
| Supervisor separation | Companion container joined to workload user namespace only | Host process over `virtio-vsock` mutual TLS |
| Runtime API surface | Podman Unix socket accessible to `openshelld` account | No container daemon socket required |
| Host OS requirement | Apple Silicon macOS with Podman machine (`applehv`) | Dedicated Linux host or VM with KVM |

## Outstanding upstream dependencies

- Published release artifacts on `ai-openshell/desktop` (matching stable `ai-openshell/openshell` tags).
- Upstream macOS `libkrun` MicroVM driver build and packaging (if Apple Silicon MicroVM hosting is desired later).
- Stable `ai-openshell/packages` release (beyond the current `prereleases` tag).
- Upstream advisory metadata (`first_patched_version`) for `GHSA-g344-x5pr-jph6` and `GHSA-3wpq-8cfx-pc7f` (both still report `null` despite strict-parsing fixes in `v0.1.13`/`v0.1.14`).
- Validated Homebrew tap URL (`install.sh` references a missing `nvidia/openshell` tap).

## Mandatory production acceptance gates

Before moving any real credentials, sensitive files, or unrestricted remote access onto this host:

1. Dedicated MicroVM isolation passes Stage 1 envelope tests on an upstream-supported build (Option A on Linux KVM, or a future patched macOS MicroVM release).
2. Deterministic MCP and GraphQL advisory regression tests (`GHSA-g344-x5pr-jph6`, `GHSA-3wpq-8cfx-pc7f`) pass against the exact running binary.
3. Podman socket / runtime API access, cross-sandbox isolation, credential isolation, relay bypass prevention, and failure-closed behavior all pass and are recorded in `implementation/rehearsal/test-log.jsonl`.
4. Owner explicitly confirms decision [0002](0002-review-fixes.md), the Entra MFA enforcement tier, and go-live approval.

## Options not chosen

- **Continuing on OpenShell `v0.1.12`:** Rehearsal-only; carries two critical `<= 0.1.12` policy-bypass advisories.
- **Native macOS App Sandbox driver (`driver-macos-appsandbox`):** Prerelease, pinned to an older upstream revision, shares the host kernel and network stack, and requires a root LaunchDaemon helper with Full Disk Access and a private SBPL entitlement.
- **Forking OpenShell or building a custom VM driver:** Explicitly rejected to avoid maintaining security-critical supervisor code.

## Consequences

- We can immediately validate end-to-end `openshelld` lifecycle, schema v2 configuration, Hermes, local inference, relay enforcement, Guard/Tailscale, file transfers, and emergency stop on Apple Silicon.
- Podman trial results must always be labelled as container-backed integration trials, never as MicroVM-equivalent security proof.
- Any real-use deployment waits on Option A (Linux KVM) or an upstream macOS MicroVM release.
