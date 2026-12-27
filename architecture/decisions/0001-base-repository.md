# 0001: Start from OpenShell, not from an agent

**Status**: Chosen, subject to the spike in [design.md](../design.md#3-build-order) · **Date**: 2026-12-23

## Context

The project assumed OpenClaw or Agent Zero as its starting repository. But the product is the envelope, and the agent is replaceable (see [vision.md](../vision.md)). So the base should be an envelope project.

## Decision

Use **[OpenShell](https://github.com/ai-openshell/openshell)** as the base, with its **MicroVM** driver, at **0.1.13 or later**. Run the agent inside it as replaceable cargo.

## Why

OpenShell already provides most of what the earlier designs planned to assemble from separate parts:

| We need | OpenShell documents |
| :--- | :--- |
| Enforcement outside the agent | A supervisor outside the workload checks every connection |
| One way out | Default-deny egress; VM sandboxes have no network interface |
| No real secrets in the agent | The agent gets placeholders; real credentials are added only for approved endpoints |
| Hypervisor isolation on a Mac | MicroVM driver on Apple Hypervisor |
| Policy the agent can't edit | Declarative policy, with a prover that flags risky changes |
| A maintained project | Apache-2.0, a CNCF project, weekly stable releases |

## Options compared

GitHub data read on 2026-12-23. "Advisories" counts those published on GitHub (the query stopped at 100). A low count can mean less reporting, not fewer bugs.

| Project | Kind | Latest release | Advisories | Verdict |
| :--- | :--- | :--- | :--- | :--- |
| **OpenShell** | Envelope | 0.1.14, Dec 22 | 5 | **Base** |
| NemoClaw | OpenShell plus agent deployment | 0.1.2, Dec 23 | 0 | Not yet: its docs pin OpenShell 0.1.12, which has two critical policy bypasses |
| **NanoClaw** | Agent with containers and a credential gateway | 2026.11.0, Nov 20 | 11 | **Fallback**: closest ready-made product, but isolation is a container, not a VM |
| Hermes Agent | Agent | 1.1.0, Dec 23 | 4 | Cargo candidate |
| OpenClaw | Agent | 2026.12.19, Dec 23 | 100 or more | Cargo candidate |
| IronClaw | Security-focused agent | 1.4.1, Sep 29 | 0 | Watch: last push was Nov 9 |
| Agent Zero | Agent | 2.16, Nov 17 | 0 | Not the base: brain, browser and terminal share one container |
| Apple `container`, microsandbox | Sandbox runtime only | Dec 15, Dec 19 | 10, 17 | We would have to build policy, credentials and egress |

ZeroClaw, nanobot, PicoClaw, Goose and OpenHands are also agents, not envelopes. They were checked for activity only.

## Consequences

- **OpenShell is young.** 0.1.x had two critical policy bypasses fixed in 0.1.13 this month. Pin versions, watch advisories and upgrade promptly.
- **Don't mount host folders into the VM.** OpenShell's docs warn that a compromised guest kernel could reach other host files the gateway user can access. Run the gateway as a dedicated macOS user, and move files in and out by copying.
- **OpenShell doesn't cover everything.** Owner access, chat, memory review and the Red Agent are still ours.
- **Changing agent is cheap.** Changing base is not, which is why the spike comes first.

## Sources

- [OpenShell runtimes](https://docs.nvidia.com/openshell/latest/how-it-works/sandboxes/runtimes), [support matrix](https://docs.nvidia.com/openshell/latest/about/support-matrix) and [advisories](https://github.com/ai-openshell/openshell/security/advisories)
- [NemoClaw prerequisites](https://github.com/NVIDIA/NemoClaw/blob/main/docs/get-started/prerequisites.md)
- [NanoClaw security model](https://github.com/nanocoai/nanoclaw/blob/main/docs/SECURITY.md)

Based on documentation. Nothing has been installed or tested yet.
