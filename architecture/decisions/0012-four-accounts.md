# 0012: Four separate accounts on the real host

**Status**: Chosen by the owner. Not built or tested · **Date**: 2026-12-26 · **Adds to**: [0005](0005-approvals-at-the-host.md), [0006](0006-model-relay.md) and [0011](0011-two-ways-to-the-model.md)

## Context

The design already gave the agent's VMs and the Guard an account each. It left open which accounts run the request checker and the model server.

## Decision

Four accounts, apart from my own. None is an administrator, and each has its own password.

| Account | Runs | Zone |
| :--- | :--- | :--- |
| `agenthost` | OpenShell's gateway and supervisors, which start the VMs | 2, Management |
| `agentguard` | The Guard: Nginx and oauth2-proxy | 2, Management |
| `agentrelay` | The request checker. It holds the model's real key | 2, Management |
| `agentmodel` | The local model server | 1, Restricted |

The rehearsal's `agenttest` is never used for the real setup. It runs an OpenShell version with critical flaws.

## Why

If one part is broken into, the attacker gets that part's files and keys. The others' stay closed, and so do mine.

## Options not chosen

- **One account for everything.** Simpler, but an escape from a VM could then read the model's key and the Guard's secrets.
- **The model server in my own account.** A flaw in it would open my files.

## Consequences

- Four passwords to keep, and four accounts to check after each macOS update.
- Accounts share one kernel, and each can reach services on `localhost`. So the model server and the gateway must still ask for a key or sign-in.
- **To prove first:** that each part starts and keeps running in its own account.
