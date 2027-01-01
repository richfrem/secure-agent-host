# Technology Matrix

What each part does, and the product that does it. This is the only list of products in this architecture, so change it here first.

- **Built and tested so far:** [status board](../docs/planning/status.md)
- **Why a product was chosen:** [decisions](decisions/)
- **Cost, pros and cons of each outside product:** [options](../plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/references/options.md)

## Core

| Role | What it does | Technology | Fallback |
| :--- | :--- | :--- | :--- |
| **Host** | | | |
| Computer | Runs everything, with one VM for each sandbox | A Mac with Apple silicon ([other platforms](technology_architecture.md#6-using-another-platform)) | Linux with KVM |
| Firewall | Blocks connections coming in | macOS firewall, with stealth mode | None |
| Four separate accounts | Separates local model, relay/web gateway, Guard, and OpenShell/Podman from the owner's files and each other | Four non-admin macOS accounts (`agentmodel`, `agentrelay`, `agentguard`, `agenthost`) with `0700` homes, launched by root-owned `launchd` System Daemons ([0012](decisions/0012-four-accounts.md)) | None |
| **Envelope** | | | |
| Gateway | Starts and stops the sandboxes, keeps the rules and keys, and tunnels authenticated browser ingress (`openshell forward service`, `127.0.0.1:18772`) | `openshelld` (`ai-openshell/desktop` matched to `ai-openshell/openshell` `v0.1.14`+, schema v2) + `com.secureagenthost.hermes-ingress` ([0018](decisions/0018-remote-hermes-browser-access.md)) | [See the fallback](design.md#if-stage-1-fails) |
| Sandbox runtime | Locks the agent in | **Production target:** OpenShell MicroVM driver (`openshell-driver-vm`) on Linux with KVM (`ai-openshell/packages` + `sandbox-kernels`). **Integration trial only:** Podman driver (`openshell-driver-podman`) on Apple Silicon ([0014](decisions/0014-upstream-openshelld-podman-trial.md)) | Wait for upstream macOS MicroVM driver |
| Supervisor | The only way out of a VM. Filters sites and name lookups, and blocks everything not listed | OpenShell supervisor | None |
| Rules | Say what the agent may reach. The agent can't change them | OpenShell policy files | None |
| Key store | Keeps keys outside the VM. The agent sees only a stand-in | OpenShell providers | None |
| Log | Records each decision, outside the VMs | OpenShell event log (OCSF) | None |
| **Agent and model** | | | |
| Agent | Does the work and serves the native browser chat app (`dist-webapp` on `127.0.0.1:9120`). Untrusted and replaceable | Hermes Agent `v1.1.1` ([0007](decisions/0007-local-model-and-hermes.md), [0018](decisions/0018-remote-hermes-browser-access.md)) | Goose, or [another that passes](../plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/references/choosing-an-agent.md) |
| Local model | Answers the agent, without the internet | To be chosen. First candidate: Qwen4-35B-A3B ([what it must do](../docs/guides/local_model.md)) | Cloud model |
| Model server | The program that runs the local model: loads its file and answers requests. Requires a key and local-only binding (`architecture/baseline.json`, no automatic fallback) | **Splash** on Apple M3+ Macs (preferred); **`llama-server`** (`llama.cpp`) on earlier Apple Silicon Macs (dev) and Linux hosts ([0013](decisions/0013-model-server-and-its-key.md), [0015](decisions/0015-authenticated-inference-profiles.md)). Plain Ollama is not approved | Another locally authenticated server approved by ADR |
| Request checker | The only way to the model. Refuses content it doesn't recognise and enforces rate/daily limits (`DEFAULT_LIMITS` 20/min, 500/day, 400,000 tokens/day, 8,000,000 bytes/day; `--local-model` loopback `LOCAL_LIMITS` 20/min, 2,000/day, 8,200,000 tokens/day, 100,000,000 bytes/day) | Our own relay, in Python ([0006](decisions/0006-model-relay.md), [0028](decisions/0028-local-model-request-limits.md) proposed) | Made-up or public files only |
| Controlled web gateway | Read-only public HTTPS fetch & single-provider Parallel keyless search (`mcp.parallel.ai/mcp`) in Zone 2 (enabled by default on startup, `--offline` override, SSRF/redirect/deadline/quota-capped; direct internet stays denied) | `scripts/web_gateway.py` ([0016](decisions/0016-controlled-read-only-web-gateway.md), [0017](decisions/0017-controlled-web-search-parallel-keyless.md)) | Isolated Scout MicroVM |
| Image building | Makes the agent's VM image. Used only while building, never to run the agent | Podman | None |
| Agent updates | Proposes each new release for me to test and approve | Release pinned in `agent/Containerfile`, watched by Dependabot ([how](../plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/references/looking-after.md#updating-the-agent)) | Check releases by hand |
| **Owner's controls** | | | |
| Work in and out | Copies files in, and shows me changes before I accept them | OpenShell upload and download, with our own scripts | By hand |
| Documents out | Fetches the agent's notes on a timer. Plain documents only; never overwrites the owner's edits | `plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/hermes_workspace_sync.py`, run by macOS `launchd` as the owner ([0019](decisions/0019-persistent-assistant-and-owner-workspace.md)) | By hand |
| Backup and restore | Keeps the assistant's data, and proves a backup restores before a sandbox is deleted | Hermes's own `backup` and `import`, through `plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/hermes_backup.py` ([0019](decisions/0019-persistent-assistant-and-owner-workspace.md)) | None |
| Stop script | Stops everything at once | Our own script | Stop the processes by hand |
| Red Agent | Attacks the envelope to prove it holds | Our own scripted tests | None |

## Add-ons

| Role | What it does | Technology | Fallback |
| :--- | :--- | :--- | :--- |
| Private network | Lets only my own devices reach the host with browser-trusted HTTPS (`Tailscale Serve`, Funnel strictly OFF, no open router ports) | Tailscale Serve (`https://<host>.ts.net` → `127.0.0.1:9444`, [0018](decisions/0018-remote-hermes-browser-access.md)) | WireGuard |
| Guard | The front door. Checks Entra MFA + `Agent.Owner` on every HTTP & WebSocket request, blocks `/api/host-terminal` & admin routes (`403`), strips cookies, injects Hermes token | Nginx with `oauth2-proxy` `7.15.6` (`agentguard`, [0003](decisions/0003-guard.md), [0018](decisions/0018-remote-hermes-browser-access.md)) | Pomerium |
| Sign-in | Says who I am and which role I have | Microsoft Entra ID, a personal tenant and never a work account | Pocket ID, self-hosted |
| MFA | Proves it's really me | Passkey in Microsoft Authenticator | None |
| Direct chat | Lets me use the local model without the agent, from a chat page in its own VM ([0011](decisions/0011-two-ways-to-the-model.md)) | To be chosen | Through the agent only |
| Scout | Reads web pages in its own VM, then is thrown away | Chromium | No browsing |
| Exec | Runs code in its own VM, then is thrown away | OpenShell base image | Run inside the agent's VM |
| Assistant features | Exact idea capture, project matching, research notes, briefings, handovers | Our own small Hermes plugin, `agent/hermes_owner_workspace_plugin/` ([0019](decisions/0019-persistent-assistant-and-owner-workspace.md)) | Plain chat |
| Memory approval | Each new memory waits for the owner | Hermes `memory.write_approval` ([limits](decisions/0019-persistent-assistant-and-owner-workspace.md#limits)) | Memory off |
| Skill and memory checks | Catch a changed file before it is used | Our own hash check and review | None |
| Cloud model | Harder work than the local model can do. The provider sees everything the agent reads | Anthropic, with a separate key and a spending limit | Local model only |
| Alerts for outgoing connections | Show which apps on the host connect out | LuLu. Check its [open macOS 27.3 install issue](https://github.com/objective-see/LuLu/issues/984) first | Little Snitch, paid |

Chat apps aren't used, because they would be a second way in.

How the pieces work together: [one task, end to end](diagrams/flow_end_to_end.png), and [signing in through the Guard](diagrams/flow_guard_sign_in.png).

## Upkeep

- Pin exact versions when installing.
- Get OpenShell's security alerts and releases by email (GitHub: Watch, Custom). Apply critical fixes before using the agent again.
- Check advisories monthly for everything else, and before every upgrade.
- When a "to be chosen" row is settled, record it in [decisions/](decisions/).

## Digital brain

The [SQLite design](decisions/0023-digital-brain-storage.md) applies only to the owner library. The host and agent can run without it.

| Role | Technology | Fallback |
| --- | --- | --- |
| Shared knowledge engine (`scripts/`, [0027](decisions/0027-save-and-embed-in-one-step.md) proposed) | One shared set of Python modules in `scripts/` taking explicit DB paths (zero `~/DigitalBrain` or Mac-only assumptions) for SQLite record handling, embeddings, and `keyword`, strict `phrase`, `semantic`, and `hybrid` search across Mac CLI, Mac web viewer, and Hermes's own sandbox DB | Preserve plain-text exports (`ideas.jsonl`, `research/*.md`) so any SQLite store can be rebuilt |
| Owner workflow and auto-ingest | `managing-digital-brain` in the `secure-agent-host` plugin, local Python with SQLite through `sqlite3`, macOS `launchd` `WatchPaths` watcher on host `latest-receipt.json` | Preserve the export and report incomplete import |
| Owner records, lookup and read-only viewer | Two local SQLite files (`personal`, `research`), 4-mode search (`keyword`, strict `phrase`, `semantic`, `hybrid`), CSP-hash-locked HTML template (`render.py`), and loopback-only read-only Research viewer (`brain_web.py`, `127.0.0.1`; phone Guard + Tailscale access proposed in [0024](decisions/0024-owner-remote-digital-brain-viewer.md) and not wired) | Restore a verified database backup if damaged; use local CLI / static `view.html` |
| Vector storage backend | Per-partition rebuildable SQLite vector store (`<partition>/recall/vectors.sqlite`, incremental row-updates, exact cosine ranking, [0025](decisions/0025-sqlite-vector-backend.md)); replaces batch NPZ and avoids ChromaDB | Authorized SQL + keyword/phrase lookup with active retrieval mode stated |
| Embedding model and runtime | Local `FastEmbed` (`fastembed`) with `BAAI/bge-small-en-v1.5` (384-dim ONNX, in-process, zero cloud calls, locked in `requirements.in`/`requirements.txt`, [0026](decisions/0026-local-fastembed-embedding-model.md)) | Graceful fallback to keyword/phrase SQLite search if `fastembed` is not installed |
| In-sandbox skill authoring | `authoring-hermes-skills` in the `secure-agent-host` plugin (guides `/sandbox/hermes-data/skills/` formatting, templates, and `/sandbox/work` search without touching Zone 1) | Plain `/idea`, `/research`, `/tonight`, and `/handover` commands |
| Deferred research-only evidence visualization | `agent-ontology` structured handoff and offline HTML for one selected topic | Linked local page |
