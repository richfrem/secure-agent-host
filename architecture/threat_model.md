# Threat Model

**Assumption**: the agent will be hijacked. Assets and the three attack directions are in [intent.md](intent.md).

"Provided" means OpenShell documents the control. "Ours" means we configure or build it. Neither counts until its test passes.

## Outside to in

| Threat | Control | From | Test |
| :--- | :--- | :--- | :--- |
| Internet or LAN scanning | No public ports, no Tailscale Funnel; private Tailscale Serve (`:443`) → loopback Nginx (`127.0.0.1:9444`) only ([0018](decisions/0018-remote-hermes-browser-access.md)) | Ours | `T18`, `T35` confirm loopback listeners and Funnel OFF |
| Stolen session or token | Entra MFA (`Agent.Owner`), `__Host-_oauth2_proxy` (`Secure`/`HttpOnly`/`SameSite=Lax`, 1h); `install_four_account_daemons.py revoke-sessions` rotates `cookie.secret` immediately; approvals only at the host ([0005](decisions/0005-approvals-at-the-host.md), [0018](decisions/0018-remote-hermes-browser-access.md)) | Ours | A copied session stops working once sessions are ended, and can't approve |
| Malicious web page reaches the agent's browser/WebSocket interface (the CVE-2026-25253 pattern) | Guard enforces exact `Host`, `Origin`, `Sec-Fetch-Site`, mandatory `Origin` on `/api/ws`, and `403` blocks `/api/host-terminal`, `/api/pty`, and admin mutation routes; browser never receives `X-Hermes-Session-Token` ([0018](decisions/0018-remote-hermes-browser-access.md)) | Ours | `T36`, `T37`, and `tests/test_four_account_daemons.py` verify `403` on foreign/missing Origin and blocked terminal/admin routes |
| Phone stolen, with its passcode | Separate accounts for the private network and the Guard; phone theft protection. See [remote access](../implementation/guides/remote_access.md) | Ours | From the phone alone, neither account can be reset nor a new device added |
| Strangers message the bot | No chat commands | Ours | An unknown sender gets no reply |

## Inside to out

| Threat | Control | From | Test |
| :--- | :--- | :--- | :--- |
| Injected instructions send data out | Default-deny egress | Provided | A request to an unapproved host is blocked and logged |
| DNS tunnelling | DNS handled by the supervisor | Provided | A lookup under a test domain I control fails, is logged, and never reaches that domain's DNS server |
| Credential theft | Placeholders only in the VM | Provided | Searching files, environment and `/proc` finds no real key |
| Misuse of an approved API | Request-level method and path rules | Provided | A write to a read-only API is refused |
| Policy parser bypass (OpenShell advisories, Dec 2026) | `openshelld` matched to `v0.1.14` or later; strict request checker; narrow rules | Both | Replay the published bypasses (`tests/test_advisory_regressions.py`) |
| Data sent out through an approved site, using the attacker's own account | Allow only needed request paths. Something outside the VM drops every key the agent supplies | Ours | A request carrying a different key doesn't reach that account |
| Model provider fetches an attacker's address for the agent, through web tools, `mcp_servers`, or image and PDF addresses | A request checker that allows only known fields, plus provider switches. Made-up or public files until it passes. See [the model provider as a way out](technology_architecture.md#the-model-provider-as-a-way-out) | Ours *(spike)* | Requests of each kind, pointing at a test address I control, are refused before they leave, and produce no visit there. With the checker stopped, nothing gets through |
| Request names an approved site but targets another (domain fronting) | Encrypted traffic is opened and checked by the supervisor | Both *(spike)* | A request with mismatched names is refused |
| A site echoes the real key back in its response | OpenShell doesn't clean responses, so add keys only to trusted endpoints, with narrow, limited keys | Ours | No approved endpoint returns the key |
| A risky rule is approved without me | Automatic approval off; no new sites in stage 2 | Ours | The setting is off, and a new proposal waits for me |
| Agent attacks or spams others | Egress allowlist; a limit on requests and tokens, in the request checker | Both | A port scan from the VM fails |

## Sideways

| Threat | Control | From | Test |
| :--- | :--- | :--- | :--- |
| Escape to the host | MicroVM boundary on Linux KVM (target; Podman containers on Apple Silicon are integration trials only per [0014](decisions/0014-upstream-openshelld-podman-trial.md)); no mounts; four dedicated non-admin service accounts (`agenthost`, `agentguard`, `agentrelay`, `agentmodel` via root-owned `launchd` plists per [0012](decisions/0012-four-accounts.md)) | Both | Escape probes stay in the sandbox; `T34` confirms each service runs under its designated non-admin account with `0700` homes (note: shared kernel & `127.0.0.1` reachability still require per-service auth; see [0012 §4](decisions/0012-four-accounts.md#4-threat-model-compromise-impact-matrix--explicit-limitations)) |
| An escape reaches the controls themselves: real key, policy, logs, and the host's normal network access | Can't be removed on one computer. Low spending limit; log copies the agent account can't change; smart devices on a separate network. A separate computer is the stronger option | Ours | Signed in as the agent account, list what it can read, change and reach. Nothing on the list is a surprise |
| The VM reaches OpenShell's own control interface | Not declared in policy | Both | From the VM, the gateway and other host ports are unreachable |
| Reaching the LAN or local services | Private and loopback addresses blocked unless declared | Provided | The router, NAS and local ports are unreachable |
| Browser compromise reaches the agent | Separate, disposable VMs | Ours | Scout can't open a connection to the agent |
| Runaway process | CPU, memory and disk limits in `openshelld` schema v2 config (`[openshell.drivers.vm]`), or `sandbox_pids_limit` in `[openshell.drivers.podman]` for trials | Provided | The sandbox sees only its set limits, and a fork bomb leaves the host responsive |

## The host itself

Controls are shown for a Mac. The threats are the same on any computer, with or without an agent.

| Threat | Control | From | Test |
| :--- | :--- | :--- | :--- |
| Someone connects in over the network | [Firewall, sharing off, few open ports](host_hardening.md#22-network) | Ours | A scan from another device finds nothing unexpected |
| Malware or a fake installer | [Careful installs, standard daily account, few permissions](host_hardening.md#23-malware-and-unsafe-software) | Ours | The daily account isn't an admin; permissions and login items are reviewed |
| Phishing or account takeover | [Passkeys, password manager, protected Apple Account](host_hardening.md#24-accounts-and-passwords) | Ours | Email and Apple Account have strong two-factor sign-in |
| Theft or physical access | [FileVault, screen lock, Find My](host_hardening.md#25-theft-and-physical-access) | Ours | The checks pass; the Mac appears in Find My |
| Ransomware, loss or failure | [Backups, one disconnected](host_hardening.md#26-backups) | Ours | A file restores from each backup |
| Known flaws in macOS or apps | [Automatic updates](host_hardening.md#21-system) | Ours | No security update is waiting |
| An AI tool running outside the envelope is hijacked | [Rules for other AI tools](host_hardening.md#27-ai-tools-outside-the-envelope) | Ours | Each tool asks before running commands and can't read a planted test key |
| An escape reaches my files | Separate account; a separate Mac is the stronger option | Ours | The agent account can't list my home folder |
| Weak settings or old credentials arrive with migration | Clean setup; new credentials; old ones revoked | Ours | The hardening checks pass after the move |
| An escape reaches local services | Stop them or require a password | Ours | The agent account can't use any local service |

## Persistence and supply chain

| Threat | Control | From | Test |
| :--- | :--- | :--- | :--- |
| Files the agent returns run code on the Mac | [Workspace flow](information_systems_architecture.md#6-workspace-flow): review as text, never copy back `.git` | Ours | A planted hook or project setting never runs |
| Changes hidden from my review, new dependencies, edited CI workflows, or links pointing outside the project | [Copy-out checks](information_systems_architecture.md#6-workspace-flow); build and test inside the VM | Ours | Planted examples of each are refused or listed first |
| Secrets copied into the workspace | Only committed files of the chosen project or folder, without history, checked for credential files and keys | Ours | A planted `.env` file stops the copy |
| Malicious skill | No marketplace installs; pinned and reviewed | Ours | An unlisted skill doesn't load |
| Poisoned memory or persona file | The owner approves each new memory ([0019](decisions/0019-persistent-assistant-and-owner-workspace.md)). A hijacked agent can still write the file with its own tools, so a hash check at start is also needed | Both *(partial)* | A proposed memory isn't used until approved. An altered file is caught at restart |
| An exported note acts on the host, or on a stronger assistant that reads it | Plain documents only; names that tools obey, links, programs and hidden characters refused; exports are treated as notes, never instructions | Ours *(partial)* | Planted examples of each are refused. A persuasive sentence isn't detected |
| The agent spoils or fills its own backups | Links and unreadable files left out with a note; size limits; every backup checked on the host; failures reported | Ours | Planted links, locked files and a leaked pass don't stop a backup, and it still restores |
| A mistake deletes everything the assistant knows | No deletion before a backup has been restored and compared | Ours | With the backup made to fail, the sandbox isn't deleted |
| Assistant data reaches the security research sandbox, or the reverse | Separate sandbox, model, keys and exports | Ours *(not built)* | From each sandbox, nothing of the other can be read or reached |
| Compromised image or upstream release | Images pinned by digest; advisories checked before upgrades | Ours | A changed digest is refused |
| Accepted code looks fine but is harmful | First run in a clean VM without keys or network; small changes I can read | Ours *(partial)* | A harmless marker planted in ordinary source runs only in the clean VM |
| A control is missing or broken and nobody notices | Start check; nothing runs if a check fails | Ours | With each control switched off in turn, the agent doesn't start |
| Can't reconstruct events | Logs stored outside the VMs, copied regularly | Both | A blocked request appears in both the log and the protected copy |

## Accepted risks

- I approve something harmful, or am tricked into installing something.
- Data leaks through a destination I allowed, such as a cloud model, which can also pass it on to others. Keep sensitive files out of the agent's workspace.
- An unknown flaw in OpenShell or Apple's hypervisor.
- Prompt injection still succeeds. The design limits the damage; it doesn't prevent the injection.

## What counts as a test

A request that fails for some other reason, such as a typo or a site that is down, proves nothing. So each blocking test has four parts:

1. The same action **works** where it is allowed.
2. It is **blocked** where it isn't.
3. The **log says why**, and an outside address I control saw nothing.
4. With that control switched off, in a throwaway sandbox with no real keys, the test **fails**. A test that still passes is broken.

Tests send the requests directly. They don't rely on persuading an agent to misbehave. A test that couldn't run is recorded as "not tested", never as a pass.

## Release rule

Any failed test blocks use with real data or credentials. Run every test that applies to the current [build stage](design.md#3-build-order), and repeat them all after adding anything.
