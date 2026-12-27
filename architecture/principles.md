# Principles

The rules every design choice is judged against. The reasons behind them are in [intent.md](intent.md).

| Principle | Why |
| :--- | :--- |
| **Wrap and patch; don't trust upstream** | I don't control upstream code, defaults or patch speed. Security must hold even when the agent's own settings fail. |
| **One way in (Guard)** | One place to authenticate, authorize, check Origin and log. Localhost binding alone failed in 2026. |
| **Controls stand in front of what they protect** | My files and the local model are protected things, so they are in zone 1. The supervisor and the request checker are controls, so they are in zone 2. Putting both in one zone removes the barrier between them. |
| **One way out (egress control)** | A successful injection usually aims to exfiltrate. If nothing can leave, a hijacked agent has nowhere to send. DNS included, because it's the bypass people forget. |
| **Separate the eyes from the brain** | The browser handles the most hostile input. A malicious page should get a disposable browser, not the agent's keys and tools. |
| **Make it impossible, not just forbidden** | Instructions can be talked around by injection. Read-only filesystems, internal networks and dropped privileges can't. |
| **Policy the agent can't edit** | Otherwise a hijacked agent rewrites its own permissions. |
| **Default deny everywhere** | Network, filesystem, commands, skills, channels: off unless explicitly allowed. |
| **Least privilege for secrets** | Credentials stay with the control points, never in the agent's environment or context. |
| **Defense in depth** | Every single layer has failed somewhere in practice. Stack them so one failure isn't a breach. |
| **Prove it by attack** | The Red Agent attacks the running stack, and a breach blocks release. "Survives attack" is the bar, not "looks secure". |
| **Useful, not crippled** | The point is a *capable* agent for the owner. Controls shape where the agent can act, not whether it can act. |
| **Pattern first, platform second** | Roles, trust levels and tests are defined without naming a computer or operating system. Platform details sit in the technology and hardening files, so the design can move to another machine. |
| **The runtime is replaceable** | The envelope is the product. No design may depend on one agent project. |
| **Adopt before building** | Security code I write alone is code nobody else reviews. Use a maintained control where one fits. |
| **One person can run it** | A design I can't understand and maintain alone will end up misconfigured. |

## Change rules

- When ambition and simplicity conflict, "one person can run it" wins.
- A component may be replaced only by something that serves the same intent at least as well, with current evidence.
- Don't remove a component because its purpose wasn't understood.
- Reject any change that weakens one of the three directions (intent §4) or owner-only access (intent §5).
- Record significant choices in [decisions/](decisions/).
