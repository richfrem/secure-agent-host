# Common Practices

How this design compares with what others recommend for running agents safely. Most sources are vendor documents or individual write-ups, not formal standards.

## Where we match

| Practice | Recommended by | Ours |
| :--- | :--- | :--- |
| Small VM per agent, with its own kernel | [1], [2], [4] | OpenShell MicroVM (`openshelld` + `openshell-driver-vm` on Linux KVM; Podman driver for Apple Silicon integration trials only, [0014](decisions/0014-upstream-openshelld-podman-trial.md)) |
| No network in the VM; a proxy outside is the only way out | [1], [2] | OpenShell supervisor |
| Block by default, short allowlist | [1], [2], [3] | Exact hostnames |
| Real keys added outside the sandbox | [1], [2], [3], [4] | OpenShell providers |
| Policy stored where the agent can't change it, and versioned | [2] | Policy files in git |
| Log allowed and blocked requests | [1], [2], [3] | OpenShell logs |
| Narrow, short-lived keys | [3] | One limited key per agent |

## What we adopted from others

| Practice | Why | Where it is now |
| :--- | :--- | :--- |
| Work on a copy; review changes before accepting them | Stops a hijacked agent changing real files | [Workspace flow](information_systems_architecture.md#6-workspace-flow) |
| Keep credential files out of the copy | Even read access exposes keys | [Workspace flow](information_systems_architecture.md#6-workspace-flow) |
| Treat returned files as hostile | Projects can contain settings and hooks that run on opening | [Workspace flow](information_systems_architecture.md#6-workspace-flow) |
| Limit requests, not just sites | An approved site can still be used to send data out | [Required settings](technology_architecture.md#3-required-settings) |
| Recreate sandboxes often | Clears anything planted, and temporary approvals | [Required settings](technology_architecture.md#3-required-settings) |
| Make the safe way easy | In a small survey, people gave up on sandboxes over networking, setup and file sharing [4] | [Build order](design.md#3-build-order): one prepared image and two short scripts |

## Where we differ on purpose

| Common choice | Ours | Why |
| :--- | :--- | :--- |
| Share the project folder with the VM [4] | Copy in, copy out | OpenShell warns that a compromised VM could reach other files through a share |
| Log first, block later [2] | Block from the start | The first agent needs only one site, so there is little to discover |
| Alerts sent to a monitoring system [2] | Read the log | One user. Revisit for always-on use |
| Broad access with frequent prompts | Free inside the VM, approval to leave it | Too many prompts train me to click yes |

## Products left out

| Product | Why |
| :--- | :--- |
| Podman or Docker as the production sandbox | All containers share one Linux VM kernel on a Mac. Podman is approved only for controlled Apple Silicon integration trials ([0014](decisions/0014-upstream-openshelld-podman-trial.md)) |
| NemoClaw | Its docs pin OpenShell 0.1.12, which has two critical flaws. Recheck when that moves |
| Agent Zero | Brain, browser and terminal share one container |
| Nginx alone | It needs an add-on for modern sign-in. That add-on is oauth2-proxy, and the Guard uses both |
| Keycloak | Capable, but a lot to run and patch for one user |
| Squid, Dnsmasq, CoreDNS | OpenShell covers them |
| OPA or Cedar, separate AI and tool gateways | Add only if a test shows OpenShell leaves a gap |
| Antigravity CLI (`agy`) inside the envelope | OpenShell has no credential profile for it. Fine for my own work outside, under the [rules for other AI tools](host_hardening.md#27-ai-tools-outside-the-envelope) |

## Sources

1. [Anthropic: Securely deploying AI agents](https://code.claude.com/docs/en/agent-sdk/secure-deployment)
2. [Blaxel: Zero-trust architecture for AI agents](https://blaxel.ai/blog/zero-trust-ai-agents-architecture)
3. [Zujkowski: The sandbox doesn't isolate the secret](https://williamzujkowski.github.io/posts/2026-07-02-agentic-ai-sandbox-secret-proxying-gap/)
4. [SideKernel: a microVM sandbox for coding agents on macOS](https://arxiv.org/html/2610.02456)
