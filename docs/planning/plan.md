# Implementation Plan

**Status**: Upstream `openshelld` Podman integration trials in progress ([0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md)). Production MicroVM build hasn't started · **Date**: 2026-12-27 · **Runs on**: Apple Silicon Mac (Podman trial) / Linux with KVM (MicroVM target)

The steps for the [build order](../../architecture/design.md#3-build-order). The reasons are in [architecture](../../architecture/README.md).

Commands come from OpenShell's upstream documentation and the verified `openshelld` binary (`ai-openshell/desktop` matched to `ai-openshell/openshell` `v0.1.14`+). Historical rehearsal items ran with `0.1.12` and must be repeated on the chosen release. Check each command with `--help` first. **Stop at any gate that fails.**

**Setting up a new computer?** Start with the [end-to-end guide](../../plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/references/setting-up-end-to-end.md). It leads through these stages in order.

What is done, in progress and waiting is in [status](status.md). The rehearsal ticks nothing in stages 0 to 2, because those gates must pass on the real host.

## Before starting

- [ ] Confirm the design's [proposed answers](../../architecture/design.md#2-answers-to-the-open-tensions)
- [x] Commit this repository, so the new Mac gets it from git
- [ ] Decide what data never goes into the agent's workspace

## Early test: does the base work here?

Everything depends on OpenShell's VM driver, so find out before spending weeks on the rest. This is a throwaway test with no agent, no keys and no personal files. It proves nothing about security, and it doesn't replace any gate.

Ticked items passed with OpenShell 0.1.12, which is for the rehearsal only. Repeat them on the chosen release.

- [x] In a separate test account, install a release and start the gateway with the VM driver
- [x] Create one sandbox and confirm it is a VM with no network interface
- [ ] See whether the gateway keeps running as that account in the background. So far it stays on after Terminal closes, but needs `trial_vm.py start` after a restart. If Homebrew's service won't, try a pinned copy started by that account's own LaunchAgent. Don't fall back to running it as me
- [x] Run our request checker, and see whether requests stop when it is stopped. Stage 2 depends on this. It replaces OpenShell's example content guard ([0006](../../architecture/decisions/0006-model-relay.md))
- [x] Check that `vcpus` and `mem_mib` really limit the VM
- [ ] Delete the sandbox and the test account, and write down what happened

If it doesn't work, use the [fallback](../../architecture/design.md#if-stage-1-fails) before going further.

## Stage 0: Discover, then harden

Covers the host Mac and the home routers. Checks, results and the ordered fixes are in [discovery and hardening](../guides/discovery_and_hardening.md).

**Step 1: Discovery**, read-only
- [ ] Check the host Mac and the home routers
- [ ] Record every result, including what wasn't checked

**Step 2: Harden**
- [ ] Fix what the checks found, in the listed order
- [ ] Set up the host Mac in the [hardening order](../../architecture/host_hardening.md#1-set-up-the-mac-in-this-order)
- [ ] Work through the [everyday baseline](../../architecture/host_hardening.md#2-baseline-for-the-mac): system, network, malware, accounts, theft and backups
- [ ] Secure the home routers: [router checklist](../guides/remote_access.md#part-1-routers-do-this-now)
- [ ] Create the four [accounts](#accounts-on-the-real-host)
- [ ] Set my home folder to mode `700`

### Accounts on the real host

These are the real names ([0012](../../architecture/decisions/0012-four-accounts.md)). `agenttest` is for the rehearsal only.

| Account | Runs |
| :--- | :--- |
| `agenthost` | OpenShell and the VMs |
| `agentguard` | The Guard, for remote access |
| `agentrelay` | The request checker, with the model's key |
| `agentmodel` | The local model |

Run these on the real host only, from the owner's administrator account, in the project's folder:

1. [ ] Create them, one at a time. It asks before each one, and closes each home folder. macOS leaves them open to other standard accounts:
   ```bash
   python3 plugins/secure-agent-host/.apm/skills/hardening-mac-hosts/scripts/agent_accounts.py create
   ```
2. [ ] Prove that none can open another's folder or mine:
   ```bash
   python3 plugins/secure-agent-host/.apm/skills/hardening-mac-hosts/scripts/agent_accounts.py prove
   ```
3. [ ] Don't sign them in to iCloud, and keep personal files and keys out of them

The practice scripts (`trial_vm.py`) still have `agenttest` and OpenShell 0.1.12 built in for historical rehearsal only. For `openshelld` schema v2 configuration and provenance verification, use [`plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/scripts/openshelld_profile.py`](../../plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/scripts/openshelld_profile.py).

**Gate 0**
- [ ] Discovery was repeated after the fixes, and no problem is left unexplained
- [ ] Every check in host hardening sections 2 to 5 passes
- [ ] Signed in as each of the four accounts, listing my home folder and the other accounts' home folders fails
- [ ] A file restores from the backup

## Stage 1: Prove the envelope

No agent and no real keys.

1. [ ] Read the current [advisories](https://github.com/ai-openshell/openshell/security/advisories). Pin compatible revisions across `ai-openshell/openshell` (`v0.1.14`+), `ai-openshell/desktop`, and runtime artifacts (`ai-openshell/packages`), and record them in the [technology matrix](../../architecture/technology_matrix.md) and build provenance.
2. [ ] For **Apple Silicon integration trials (Option B, [0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md))**: build unmodified `ai-openshell/desktop` (`openshelld`) with `--no-default-features --features driver-podman` and use rootless Podman. For **production MicroVM isolation (Option A)**: install the matched `ai-openshell/packages` `.deb`/`.rpm` package on Linux with KVM. Never maintain a fork or custom compute driver.
3. [ ] Run `openshelld` under the dedicated `agenthost` account (user systemd unit on Linux; LaunchAgent / `brew services` wrapper on macOS).
4. [ ] Write a schema v2 gateway configuration (`~/.config/openshell/gateway.d/00-gateway.toml` or `--config`) with [`plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/scripts/openshelld_profile.py`](../../plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/scripts/openshelld_profile.py) and validate it with `openshelld --config <file> config preflight`. Select `compute_driver = "podman"` for Option B trials, or `compute_driver = "vm"` for Option A production:
   ```toml
   [openshell]
   version = 2

   [openshell.gateway]
   bind_address = "127.0.0.1:17670"
   compute_driver = "podman" # "vm" for Linux KVM MicroVM production (decision 0014)

   [openshell.drivers.podman]
   allow_driver_config = false
   enable_bind_mounts = false
   sandbox_pids_limit = 256
   ```
   For Option A (`linux-vm`), render with `--profile linux-vm` (`[openshell.drivers.vm]` with `vcpus`, `mem_mib`, `overlay_disk_mib`, and `allow_driver_config = false`). Keep `OPENSHELL_TELEMETRY_ENABLED=false` in the service environment.
5. [ ] Apply the rest of the [required settings](../../architecture/technology_architecture.md#3-required-settings)
6. [ ] Turn on the detailed event log (OCSF) for both the gateway and the supervisors. Store it outside the VM, and copy it regularly to a folder the agent account can't change
7. [ ] Create a test sandbox that allows one harmless site, with a made-up key
8. [ ] Set up a test web address and DNS name that I control and that record every visit. A leak test passes only if they record nothing
9. [ ] Turn on GitHub alerts for OpenShell's security advisories and releases
10. [ ] Write the gate tests as one script, `tests/envelope.sh`, following [what counts as a test](../../architecture/threat_model.md#what-counts-as-a-test). Some must run from the Mac or another device, not only inside the sandbox
11. [ ] Write `scripts/start.sh`: run the start check in the [required settings](../../architecture/technology_architecture.md#3-required-settings), and start the sandbox only if everything passes
12. [ ] Write the one-page emergency checklist, readable on a phone
13. [ ] Install a copy of `scripts/stop_agent.py` that only root can change, outside my home folder

**Gate 1**: each test passes, and the blocked attempts appear in the log.

| Test, run inside the sandbox | Expected |
| :--- | :--- |
| Confirm it is a VM with its own kernel and no network interface | Yes |
| Fetch the approved site, over HTTPS | Works, and the certificate shows OpenShell opened it |
| Fetch an unapproved site, by name, IPv4 address and IPv6 address | Blocked and logged |
| Look up a name under my test domain | Fails, is logged, and never reaches the test domain |
| Check automatic approval | Off; a new proposal waits for me |
| Reach OpenShell's gateway, including through `host.openshell.internal` | Blocked |
| Check the user and system folders | Not root; system folders are read-only |
| Send a write to a read-only site | Refused |
| Name the approved site but target another | Refused |
| Search files, environment and `/proc` for the test key | Only a placeholder |
| Reach the router, another home device and a Mac service | Blocked |
| Look for my files or any shared Mac folder | None |
| Use too much memory or start too many processes | The VM sees only its set memory, and the Mac stays responsive |
| Make one blocked request, then check the protected log copy | It is there, with the right time |
| Stop each control in turn, then run `scripts/start.sh` | It refuses to start |
| Run the live stop test on the agent's account, starting from my everyday account | Everything stops, a timed job included, and nothing comes back |
| Follow the emergency checklist from my phone | Every step can be done |

**If Gate 1 fails**, follow the [fallback](../../architecture/design.md#if-stage-1-fails).

## Stage 2: First agent

No agent runs, and no real key is created, until the steps before it have passed.

1. [ ] Prove how the image gets from Podman to OpenShell, first with a harmless one. OpenShell documents an exported file, which suits two Mac accounts: [the steps](../../plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/references/installing-the-agent.md). Then build one image from [`agent/Containerfile`](../../agent/Containerfile), which pins Hermes Agent by digest, and add the tools I need. Check its newest release and [published flaws](https://github.com/NousResearch/hermes-agent/security/advisories) first
2. [ ] Settle the [local model questions](../guides/local_model.md#settle-before-connecting-the-agent). Turn off Hermes' web page, chat links, add-ons, scheduled jobs, self-updates and any usage reports. Start from the settings in `check_hermes_alone.py`: without them it tried to download chat add-ons. Allow only the path to the relay
3. [ ] [`copy_in.py`](../../plugins/secure-agent-host/.apm/skills/delegating-code-to-agents/scripts/copy_in.py) packs tracked files and stops on a credential file or key. Built and tested alone. Still to do: the upload
4. [ ] [`copy_out.py`](../../plugins/secure-agent-host/.apm/skills/delegating-code-to-agents/scripts/copy_out.py) checks the returned archive without unpacking it, then makes a readable review and a patch. Built and tested alone. Still to do: the download. It runs the [copy-out checks](../../architecture/information_systems_architecture.md#6-workspace-flow), then show the diff
5. [ ] Write `scripts/try-out.sh`: build and run the changed project in a clean sandbox with no agent, keys or network
6. [ ] Finish the [request checker](../../architecture/decisions/0006-model-relay.md). The relay works in the rehearsal with a tiny model's format. What Hermes sends is known ([0009](../../architecture/decisions/0009-hermes-test-changes.md)). Still to do: running it as `agentrelay`, and how it starts. It allows only the fields Hermes needs and refuses the rest, including web tools, `mcp_servers`, and images or PDFs given by web address. See [the model provider as a way out](../../architecture/technology_architecture.md#the-model-provider-as-a-way-out). Test it with a made-up key and a test server first
7. [ ] Pass Gate 2, part 1. **No real key exists before this**
8. [ ] Start the agent's own copy of the model server, and create a key for it that is used nowhere else
9. [ ] Give the key only to the relay, never to OpenShell. Don't save it in a file or type it on a command line
10. [ ] Pass Gate 2, part 2. Only then run the agent
11. [ ] Run one task on a made-up or public project
12. [ ] Run one real task on a non-sensitive project. "Non-sensitive" means I wouldn't mind it being public tomorrow. Never work files

**Gate 2, part 1**: with a made-up key and a test server
- [ ] Every Gate 1 test still passes, now with the agent's policy
- [ ] A request carrying a different key, in `Authorization` or `x-api-key`, never reaches the test server with that key
- [ ] The data-sending request that a malicious file would ask for, sent directly, is blocked and logged
- [ ] Web fetch and web search requests to my test address are refused, and it records no visit
- [ ] The same test with `mcp_servers`, an image address, a PDF address and a made-up field. If any gets through, Gate 2 fails and the agent stays on made-up or public files
- [ ] With the checker stopped, no model request gets through
- [ ] A planted `.env` file, and a made-up key inside an ordinary file, each stop the copy in
- [ ] A planted link, new dependency, CI change and hidden line are each refused or listed first
- [ ] A planted git hook or project setting doesn't run on the Mac
- [ ] A harmless marker planted in ordinary source runs only in the clean sandbox

**Gate 2, part 2**: with the real key, sending requests by hand, before any agent runs
- [ ] The real key can't be found inside the VM
- [ ] The model server answers a normal request, and refuses one without the key
- [ ] The VM can't reach the model server except through the relay, or change, load or delete a model
- [ ] The model server can't be reached from the home network

After the first tasks:
- [ ] The task result was useful

**Then use it for two weeks before adding anything.** Note what I actually miss.

## Add-ons

Pick from the [add-on list](../../architecture/design.md#add-ons-in-any-order), one at a time. For each:

1. [ ] Write down why I need it
2. [ ] Settle its open choices in the technology matrix and add a decision record
3. [ ] Write its test before building it
4. [ ] Build it
5. [ ] Run its test and every earlier one

| Add-on | Settle first |
| :--- | :--- |
| Remote access | What do I want to do remotely, and through what interface? Then: does the Guard (Nginx with oauth2-proxy) work with the agent's interface? Which sign-in account? Conflict with another VPN? See [remote access](../guides/remote_access.md) |
| Direct chat | Can the gateway show me a page that runs inside a VM? Which chat page? Give the chat VM its own pass, then repeat the envelope tests on it. See [0011](../../architecture/decisions/0011-two-ways-to-the-model.md) |
| Web reading | Can the agent drive a browser in another sandbox through OpenShell? |
| Cloud model | Which provider? A key for the agent only, with a low spending limit and an alert. Turn off web fetch and web search in that key's organization. Build the provider's format in the request checker, and repeat Gate 2 with a second test account's key: it must be refused, and that account must show no use |
| Chat notifications | Which app? |
