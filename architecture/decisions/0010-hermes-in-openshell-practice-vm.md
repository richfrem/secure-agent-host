# 0010: One-time test of Hermes inside the OpenShell 0.1.12 practice VM

**Status**: Approved by the owner for this rehearsal only · **Date**: 2026-12-25 · **Extends**: [0008](0008-hermes-compatibility-test.md) and [0009](0009-hermes-test-changes.md)

## Context

Real Hermes has passed alone inside a sealed Podman container through our request checker to the local model (`check_hermes_alone.py`). The full pipeline—copy in, VM, supervisor, request checker, local model, copy out—has passed with a small stand-in script (`check_everything_together.py`). What has not been tested is the **real Hermes agent running inside the OpenShell MicroVM**, including the image hand-over from Podman to OpenShell using `--from` and a `.tar` archive.

No OpenShell release from 0.1.13 onward publishes a Mac VM driver yet. OpenShell 0.1.12 has two critical flaws (MCP and GraphQL rule bypasses) and must never become the real host.

## Decision

Run a **one-time rehearsal** of the real Hermes agent (`agent/Containerfile`, pinned by fingerprint) inside the OpenShell 0.1.12 practice VM under the separate `agenttest` account.

### Limits (every one must hold)

1. **Made-up files only.** No personal files, no real keys, no cloud models.
2. **No MCP and no GraphQL rules.** Neither flaw in OpenShell 0.1.12 is used or relied upon.
3. **Separate Podman machine (`hermes-test`)** sharing no host folders (`--volume ""`). Never touch `podman-machine-default`.
4. **Checksum-checked `.tar` hand-over.** Prove `--from` with a harmless image first, then with Hermes.
5. **Prove egress before Hermes starts.** Before running Hermes inside the new VM, prove that the VM has no network interface and can reach only our relay / request checker (and nothing else on the Mac or internet).
6. **Same off-switches as `check_hermes_alone.py`.** Disable lazy installs, updates, catalog checks, plugin auto-updates, background review, title generation, memory, and telemetry.
7. **Do not loosen `request_checker.py`** just to make a test pass. Any new refused field must be understood and approved by the owner first.
8. **Not a security approval.** A pass here never counts towards Gate 1 or Gate 2, and OpenShell 0.1.12 must never hold real keys, real files, or run as the real host.

## Consequences

- We learn early whether Hermes works inside the OpenShell MicroVM (memory limits, rootfs `.tar` hand-over, missing start command/settings, `/sandbox` layout, and `host.openshell.internal` path through the relay).
- Stage 1 and Stage 2 on the real host still wait for a fixed OpenShell release with a Mac VM driver (or the fallback in [design.md](../design.md#if-stage-1-fails)).
