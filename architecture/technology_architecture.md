# Technology Architecture

The machines, networks and products that run the applications in [information_systems_architecture.md](information_systems_architecture.md).

The worked example is a Mac with Apple silicon. For other systems, see [section 6](#6-using-another-platform).

Product behaviour comes from vendor documentation. Items marked *(spike)* must be proven on the real host first.

## 1. Topology

The whole design on one page, showing one VM ([source](diagrams/overview.svg)):

![Overview](diagrams/overview.png)

All the VMs:

![Technology topology](diagrams/technology_topology.png)

[Diagram source](diagrams/technology_topology.mermaid)

**OpenShell hosts the agent.** It runs in a separate macOS account that isn't an administrator, and starts a small Linux VM with Hermes inside. The local model runs on the host, outside the VM, in an approved authenticated model server selected by host capability profile ([0015](decisions/0015-authenticated-inference-profiles.md)): **Splash** on Apple M3+ Macs, or **`llama-server`** (`llama.cpp`) on earlier Apple Silicon Macs (dev) and Linux hosts. Plain Ollama is not approved.

**The chat VM** is for using the model without the agent. It holds only a chat page, and can reach only the request checker ([0011](decisions/0011-two-ways-to-the-model.md)). Whether the gateway can show me a page from inside a VM must be proven first *(spike)*.

**There is no container host in the production target.** The outer boundary is the host OS running `openshelld` (from `ai-openshell/desktop` / `ai-openshell/packages`). With the **MicroVM driver on Linux with KVM** (production reference architecture), each sandbox is its own Linux VM with its own kernel, so a kernel escape in one doesn't land beside the others. Container images are still used to package what runs in each VM, so Podman builds them. On **Apple Silicon macOS**, upstream CI builds `openshelld` with Docker and Podman drivers only, not the `libkrun` VM driver; rootless Podman is approved **for controlled integration trials only** ([0014](decisions/0014-upstream-openshelld-podman-trial.md)), because all containers share one Linux VM kernel.

The trusted controls run on macOS, outside every VM. They are several controls but **not several independent layers**: policy, keys, filtering and logs all depend on OpenShell and one macOS account, so one escape or one OpenShell flaw can defeat them together. If the Mac itself is compromised, the envelope fails, so it has its own [hardening baseline](host_hardening.md), which also covers everyday threats such as malware, phishing and theft.

The VMs have no network interface. Their only path out is an OpenShell supervisor running outside the VM.

### One task, end to end

![One task from my phone to the LLM and back](diagrams/flow_end_to_end.png)

[Diagram source](diagrams/flow_end_to_end.mermaid). This is the design. The parts have been rehearsed separately or in small groups, but the whole path hasn't been run yet. The sign-in steps are shown in more detail under [the Guard](#the-guard).

### How the agent gets into its VM

![How Hermes is pinned, built and loaded into a new VM](diagrams/flow_agent_install.png)

[Diagram source](diagrams/flow_agent_install.mermaid)

The agent is never installed inside a running VM. It is packed into an image first, and OpenShell makes a new VM's disk from it.

1. **Pin.** [`agent/Containerfile`](../agent/Containerfile) names one exact release by version and fingerprint. The fingerprint decides what is fetched, even if someone moves the version name.
2. **Build.** Podman fetches that release on the Mac and adds the tools I need. No key or personal file goes into the image.
3. **Hand over.** The image is exported to one file with a checksum. I keep the file: the agent's Mac account can read it but not change it, and never gets access to my Podman. *(spike)*
4. **Start.** OpenShell makes the disk from the file and starts a new VM with the rules on. *(spike)*
5. **Test.** Every envelope test runs before the VM does real work.

An update repeats all five with a new VM. The agent can't update itself: its rules allow no download site. Dependabot only proposes a new release, and I approve it. The detailed steps are in the skill's [installing guide](../plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/references/installing-the-agent.md).

## 2. Products

See the [technology matrix](technology_matrix.md). Why OpenShell: [decision 0001](decisions/0001-base-repository.md). Why Nginx with oauth2-proxy as the Guard: [decision 0003](decisions/0003-guard.md). Other choices for each outside product, with pros and cons: [options](../plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/references/options.md).

## 3. Required settings

Most of these apply on any platform. The macOS user is the Mac version of a separate, unprivileged account.

- Upstream `openshelld` (`ai-openshell/desktop`) matched to `ai-openshell/openshell` `v0.1.14` or later, built unmodified with recorded provenance.
- Schema v2 configuration (`[openshell] version = 2`), validated by `openshelld config preflight` and `plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/scripts/openshelld_profile.py check`.
- Explicit driver selection: `compute_driver = "vm"` on Linux with KVM for production MicroVM isolation, or `compute_driver = "podman"` on Apple Silicon for controlled integration trials only ([0014](decisions/0014-upstream-openshelld-podman-trial.md)). Never auto-selected.
- No host folder mounts (`enable_bind_mounts = false` for Podman). Copy files in and out.
- Loopback-only gateway listener (`127.0.0.1:17670`), never `0.0.0.0`.
- `allow_driver_config = false` by default.
- Set `sandbox_pids_limit` on Podman trials, and `vcpus`, `mem_mib`, and `overlay_disk_mib` in `[openshell.drivers.vm]` on Linux KVM MicroVMs.
- Gateway runs as a dedicated, non-admin host user (`agenthost`).
- The gateway requires sign-in, even from the same computer. Without it, any account on the Mac can control the VMs.
- Policy in `enforce` mode, not `audit`. Filesystem policy set to `hard_requirement`.
- Exact hostnames only, with request-level rules on every API endpoint.
- Allow only the request paths the agent needs, such as the model's message endpoint. A whole approved site is too much.
- Block the agent's usage-report (telemetry) sites, even when an example profile allows them. Shared services like these can be used to send data out.
- Keep encrypted-traffic inspection on. Never set `tls: skip` on a site that receives a credential.
- Set CPU, memory and disk limits in `gateway.toml`. The VM driver ignores limits set for one sandbox.
- Recreate the sandbox for each project, and at least weekly. This also clears destinations approved while it was running.
- Add recurring destinations to the policy file, not through repeated approvals.
- Detailed event log (OCSF) on, stored outside the VM. The normal log leaves out most details, so it isn't an audit record.
- The gateway and the supervisors have separate settings for that log. Turn on both. OpenShell calls its delivery "best-effort", so copy it regularly to a folder the agent account can't change.
- Automatic approval of policy proposals stays off, which is the default. In stage 2, approve no new sites at all: the agent needs only its model provider.
- Nothing starts unless a short start check passes: right OpenShell version, policy loaded, checker answering, logs being written and copied. If a check can't run, that counts as a failure.
- Before adding a hostname to the policy file, check that it doesn't lead to a home-network address. OpenShell 0.1.12 allows an exact hostname to do that. A site can also change its address later, so test on the chosen version that an approved name can't lead to the home network, the Mac itself or Tailscale.
- Telemetry off (`OPENSHELL_TELEMETRY_ENABLED=false`).

### The Guard

The Guard is two programs on the host. **Nginx** is the front door: it receives every request. **oauth2-proxy** is the sign-in checker: it sends me to the sign-in service, then tells Nginx yes or no. Nginx passes a request to the OpenShell gateway only after a yes. The gateway never sees anyone else.

![How the Guard signs me in](diagrams/flow_guard_sign_in.png)

[Diagram source](diagrams/flow_guard_sign_in.mermaid). The steps are the same with one computer or two. OIDC is the part that proves who I am. OAuth 2.0 is the exchange it is built on.

- Set the sign-in check for the whole server, so a new page is closed unless it is opened on purpose. Only the sign-in start, return and sign-out pages are open.
- Allow only the `Agent.Owner` role. oauth2-proxy reads the token's `roles` as groups. Being assigned to the app isn't enough, because directory administrators get past that.
- Turn on oauth2-proxy's nonce check (`insecure-oidc-skip-nonce=false`). It is off by default. Without it, a sign-in token from another visit could be reused.
- Identify me by Entra's permanent user ID (`oid`), not by email, which can change or be missing.
- Both programs listen only on the host itself. The private network passes port 443 to Nginx, and nothing else.
- Nginx overwrites every forwarded header, and oauth2-proxy trusts only Nginx.
- Pass the gateway a short fixed list of headers. The session cookie and any identity a browser makes up stop at Nginx.
- Refuse requests that come from another website (the `Origin` check), and any change request that doesn't say where it came from.
- Never use oauth2-proxy's settings for skipping sign-in, trusting addresses or recognising health checks. Most of its critical flaws in 2026 were there.
- Refuse requests that use any other host name.
- Keep sessions short. The rehearsal uses one hour. Signing out clears only that browser. To end every session, including a copied one, change the cookie secret and restart oauth2-proxy.
- Nothing sent through the Guard can approve anything. Approvals happen only at the host ([0005](decisions/0005-approvals-at-the-host.md)).
- Run both programs in the Guard's own standard Mac account, not mine or the agent's. Connect them through a private socket file. Not built.
- Entra must enforce MFA. oauth2-proxy has no documented setting that checks for it, and Entra's token mentions it only if the app asks.
- The client secret and cookie secret are real keys. Keep them outside the repository and the VMs, readable only by the account that runs the Guard.
- If either program stops, nobody gets in.
- Use Nginx 1.31.11 and oauth2-proxy 7.15.6 or later. Update both promptly, then rerun the Guard test.

*(spike)* Still to prove: MFA at every sign-in, a certificate the phone accepts, passing the private network's port to Nginx, and the link to the gateway. That link isn't designed yet: OpenShell's gateway has no web page, so choose the interface first, and decide how Nginx proves itself to it without holding a key to everything. On one computer, another account could try to reach oauth2-proxy or the gateway directly and go around Nginx, so the gateway must also require its own sign-in.

### The model provider as a way out

This applies when a cloud model is added. The first agent uses a local model ([0007](decisions/0007-local-model-and-hermes.md)), and the same checker stands in front of it.

An approved model provider is not a dead end. With Anthropic, an ordinary message request can make Anthropic's servers contact another address, through web fetch, web search, a remote tool server (`mcp_servers`), or an image or PDF given by web address. A hijacked agent writes its own requests, so it could hide data in such an address. Limiting the request path doesn't stop this.

| Control | Covers | Status |
| :--- | :--- | :--- |
| Turn off web fetch and web search on the provider's Capabilities page, in an organization used only by the agent if I need them myself | Those two tools | Before a cloud model is added |
| Only non-sensitive files in the workspace | Limits what any leak can contain | Stage 2 |
| A request checker outside the VM: our own relay, the only way to the model ([0006](decisions/0006-model-relay.md)) | Everything listed | **Required to pass Gate 2**. Works in the rehearsal with a local model and Hermes. No cloud provider's format is built, and the relay has no account of its own yet |

How the checker works:

- It allows only the request fields the agent needs and refuses anything it doesn't recognise. A list of known bad fields would miss the next feature the provider adds.
- It also limits the model name, the request size, and the request rate and daily allowance (`DEFAULT_LIMITS`: 20 requests/minute, 500/day, 400,000 reply tokens/day, 8,000,000 bytes/day; a verified `http://127.0.0.1` local model started with `--local-model` may use `LOCAL_LIMITS`: 20/minute, 2,000/day, 8,200,000 reply tokens/day, 100,000,000 bytes/day per [0028](decisions/0028-local-model-request-limits.md), proposed, failing closed to `DEFAULT_LIMITS` for any `https://` or unclear provider).
- **A key the agent brings itself never gets through.** The sandbox has no rule to reach the model server directly. It reaches only the request checker, which wants its own pass and drops every header the agent sent.
- **OpenShell never holds the provider's key.** Its store holds only the relay's pass, which is useless anywhere else. The relay runs in an account the agent's VM doesn't use.
- If it stops, requests stop, because there is no other way to the model. Tested.
- It isn't a second way out: it sends to one fixed address, and never follows a redirect.

Until the checker works, the agent gets made-up or public files only. The checker doesn't make the provider private: it still sees everything the agent sends. Check any other provider for the same features.

## 4. Network architecture

![Network architecture](diagrams/network_architecture.png)

[Diagram source](diagrams/network_architecture.mermaid)

Solid lines are the only allowed paths. Dotted lines are blocked.

Rows for the VM, supervisor and gateway follow OpenShell's [architecture page for 0.1.12](https://github.com/ai-openshell/openshell/blob/v0.1.12/docs/about/architecture.mdx), read 2026-12-25. Check them again for the version you install.

| # | Path | Protocol | Rule |
| :--- | :--- | :--- | :--- |
| 1 | My devices to Guard (Nginx) | HTTPS inside the private network (Tailscale), port 443 | My devices only, then sign-in with MFA and the owner role |
| | Guard (oauth2-proxy) to the sign-in service | HTTPS | To check who I am. My browser is sent there too |
| 2 | Guard to agent | Through the OpenShell gateway, then the supervisor's channel into the VM *(spike)* | Signed-in owner only |
| 3 | VM to supervisor | An encrypted private channel between the VM and the host (vsock), not a network | The only way out of a VM |
| | Gateway and supervisor | The supervisor connects to the gateway | It receives rules, keys and the owner's commands, and sends back logs. The agent's requests to sites and models don't pass through the gateway |
| 4 | Supervisor to request checker, then to local model | HTTP to `host.openshell.internal`, then HTTP inside the Mac | One exception, for the request checker's chat path only. No VM reaches the model itself. OpenShell always blocks `localhost`, but in a rehearsal with 0.1.12 this name reached a relay that listened only inside the Mac. Repeat the test on the chosen version. Requests must name the port, or OpenShell refuses them |
| 5 | Supervisor to internet | HTTPS, port 443 | Approved hostnames and request rules |
| | Agent to Scout or Exec | Through the supervisor *(spike)* | One direction; not drawn |
| | Internet or home network to Mac | None | Blocked, no router port forwarding |
| | Work in and out | OpenShell upload and download, through the gateway and supervisor | Started by the owner |
| | VM to home network or other Mac services | None | Blocked and logged |
| | DNS from a VM | Through the supervisor | Approved names only |

The private network works through one or more home routers without opening a port. Incoming IPv6 must be blocked separately, because devices can have public IPv6 addresses. See [remote access](../docs/guides/remote_access.md).

**Two limits to know**
- The allowlist covers the VMs, not the Mac. My own apps still use the network normally, so the Mac needs its [own hardening](host_hardening.md).
- The home network is treated as untrusted. Being on my Wi-Fi gives no access to the Guard.

## 5. Capacity

Estimates, to be measured in the spike. Add up the parts you plan to run.

| Item | Memory |
| :--- | :--- |
| Each VM: agent, then chat, Scout and Exec if used | Up to the limit in the [plan](../docs/planning/plan.md), 4 GB to start. Lower it once measured |
| Local model | Its own size plus working space. This is usually the largest item |
| Operating system, control services and apps | The rest. Leave enough that nothing swaps |

With a cloud model, the envelope itself is small. If memory is tight, choose a smaller local model or a cloud one. The envelope doesn't depend on either.

## 6. Using another platform

The roles, data zones, flows, threats and tests stay the same. These parts change:

| Part | Mac (worked example) | Linux | Windows |
| :--- | :--- | :--- | :--- |
| Sandbox runtime | `openshelld` Podman driver (integration trials only, [0014](decisions/0014-upstream-openshelld-podman-trial.md)); waits for upstream macOS MicroVM driver | `openshelld` VM driver (`openshell-driver-vm`) on KVM via `ai-openshell/packages` (production target) | Not the same driver. OpenShell has a separate native Windows runtime (MXC) on its own branch, and lists WSL 2 with Docker as experimental |
| Owner's keys | Keychain | The desktop's secret store or a password manager | Credential Manager, DPAPI or a password manager |
| Disk encryption | FileVault | LUKS | BitLocker or device encryption |
| Incoming firewall | Built-in firewall | nftables, through a tool such as ufw or firewalld | Windows Defender Firewall |
| Separate agent account | Standard macOS user | Unprivileged user | Standard user |
| Hardening guide | [host_hardening.md](host_hardening.md) | Needs its own | Needs its own |

- **Linux** is the closest match, because the VM boundary works the same way. OpenShell's support matrix covers Debian and Ubuntu.
- **Windows** needs its own isolation decision first. Don't assume the VM claims in these documents hold there.
- Only the Mac has been rehearsed, one part at a time, with made-up data. Every [gate test](../docs/planning/plan.md) must pass on the platform actually used.

Source, read 2026-12-24: OpenShell's [support matrix](https://docs.nvidia.com/openshell/latest/about/support-matrix) and [runtimes](https://docs.nvidia.com/openshell/latest/how-it-works/sandboxes/runtimes).
