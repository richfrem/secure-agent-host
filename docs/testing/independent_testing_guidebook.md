# Independent Testing Guidebook — Secure Agent Host

An **automation-first**, owner-operated verification manual for `secure-agent-host`. Routine startup, daily Hermes use, and repeatable acceptance testing run through two lightweight Python standard-library scripts backed by a single shared test inventory ([test-inventory.json](test-inventory.json)). Detailed manual commands are preserved in Reference Sections A–D for independent spot-checking, troubleshooting, and reviewing the automated runner itself.

> **Safety rule:** Never print real credentials, `Authorization` headers, secret files, or full process environments (`ps -E` / `env`) into shared logs or chat. Use deliberately invalid credentials for negative tests.

---

## 1. Normal Owner Workflow (Automation-First, 6 Steps)

Every command below uses tested, existing scripts in `scripts/`. One-time provisioning (installing `llama.cpp` or `splash`, downloading weights, building `openshelld`, creating `hermes-test` / `hermes-dev`) is strictly separate — routine startup **never** installs software, downloads models, or modifies security policies.

### Step 1 — Open Terminal 1: Start & Verify Infrastructure + Live Logs
```bash
cd ~/Projects/hobby-projects/secure-agent-host
APPROVED_SHA="7753b80cb1d28880069e09c339eff2cc03e9329fb00c305c97e7d417dd56bedf"
python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --profile mac-apple-silicon-dev \
  --expected-sha256 "$APPROVED_SHA" --follow-logs
```
- **Idempotent:** Reuses verified running services without duplicates, fails closed on unexpected runtimes or missing prerequisites (`BLOCKED`), and saves a timestamped startup report under `temp/startup-reports/`.
- **Safe `Ctrl+C`:** Pressing `Ctrl+C` stops only log watching — it never stops Hermes, OpenShell, Podman, the relay, or `llama-server`.

### Step 2 — Observe Readiness & Live Logs in Terminal 1
Confirm the 13-component readiness table shows `READY` for active dev-trial components and explicitly notes `NOT_VERIFIED` (service-account isolation) and `NOT_CONFIGURED` (Guard). Operational `READY` is **not** security acceptance.

### Step 3 — Open Terminal 2: Run Automated Acceptance Suite (or Use Hermes)
```bash
cd ~/Projects/hobby-projects/secure-agent-host
APPROVED_SHA="7753b80cb1d28880069e09c339eff2cc03e9329fb00c305c97e7d417dd56bedf"

# Guided owner acceptance session (deterministic checks + guided Hermes T03/T17):
python3 scripts/owner_acceptance_test.py --profile mac-apple-silicon-dev --expected-sha256 "$APPROVED_SHA"

# Or deterministic checks only (T03/T17 recorded as NOT_TESTED, never PASS):
python3 scripts/owner_acceptance_test.py --non-interactive --profile mac-apple-silicon-dev --expected-sha256 "$APPROVED_SHA"

# Or normal interactive Hermes chat / single prompt (no manual XDG exports needed):
python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --chat
python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --chat --toolsets file,terminal,controlled_web
python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --ask "Explain what a sandbox is." --toolsets file,terminal,controlled_web

# Independently verify controlled web retrieval & Parallel search without involving the model:
python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --test-web-fetch https://www.anthropic.com/claude/opus
python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --test-web-search "Python 3.13 release date"
```

### Step 4 — Complete Guided Interactive Hermes Tests (`T03`, `T17`) — Two Terminals Only
In guided mode, Terminal 2 prints a fresh prompt containing a unique session nonce (e.g. `accept_<id>.txt` with `nonce=<id>`). Press **Enter** to let the runner invoke real Hermes directly inside Terminal 2 (no 3rd terminal required!), or type `m` if you ran it manually in another Hermes session. Afterward, the runner independently verifies the file via direct SSH — never trusting Hermes's text claim.

### Step 5 — Review Generated Acceptance Report
Each session writes a fresh, never-overwritten bundle under `temp/owner-acceptance/<UTC_TIMESTAMP>_<SESSION8>/`:
- `acceptance-report.md` — Separated outcome counts (`PASS`, `FAIL`, `PARTIALLY_VERIFIED`, `REVIEW_REQUIRED`, `INCONCLUSIVE`, `BLOCKED`, `NOT_TESTED`, `BASELINE_RECORDED`) with **no misleading overall score**.
- `manifest.json`, `results.json`, `results.jsonl`, and `evidence/` (`runtime-identity.json`, `process-hardening.txt`, `mount-inventory.txt`).

### Step 6 — Optionally Rerun Individual Tests
```bash
python3 scripts/owner_acceptance_test.py --list-tests
python3 scripts/owner_acceptance_test.py --non-interactive --test T06 --test T19 --test T24 \
  --expected-sha256 "$APPROVED_SHA"
```

### Local vs. Remote Operational Access Profiles

| Profile | Path & Identity | Tailscale Required? | Current Status |
| :--- | :--- | :--- | :--- |
| **Local CLI (dev trial)** | Owner macOS account → local `openshelld` (`127.0.0.1:18771`) → `hermes-dev` | **No** | Active (`mac-apple-silicon-dev`, 4-account LaunchDaemons verified) |
| **Remote Browser (ADR 0018)** | iPhone Safari / Mac browser → Tailscale Serve (`:443`, Funnel OFF) → `agentguard` Nginx (`9444`/`9443`) + `oauth2-proxy` (`4180`) + Entra MFA (`Agent.Owner`) → `agenthost` `openshell forward service` (`18772`) → native Hermes `v1.1.1` Webapp (`9120`) | **Yes** | Implemented (`T35`–`T37`); ready for iPhone Safari acceptance |

Local access never bypasses sandbox containment, supervisor egress enforcement, request checking, or inference authentication.

### Normal Shutdown & Emergency Stop
- **Controlled Web Gateway (ADR 0016 & ADR 0017 — enabled by default on normal startup):**
  ```bash
  # Start in explicit offline mode (no web gateway):
  python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --profile mac-apple-silicon-dev --offline
  # Disable web access anytime without restarting local inference:
  python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --stop-web-gateway
  # Re-enable Parallel keyless search & web fetch (auto-syncs session pass):
  python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --enable-web-gateway
  ```
- **Trial stack shutdown (only when you choose to stop):**
  ```bash
  kill "$(cat temp/llama-server-trial/live-relay.pid)" "$(cat temp/llama-server-trial/live-llama.pid)"
  ```
- **Four-account ADR 0012 + Remote Hermes Browser Access (ADR 0018) lifecycle (`launchd`, zero passwordless `sudo`):**
  > **One-time Tailscale Admin prerequisite:** Enable **HTTPS certificates** at `https://login.tailscale.com/admin/dns` (uncheck the pre-checked **Tailscale Funnel (optional)** box so Funnel stays OFF) and register `https://<host>.ts.net/oauth2/callback` under **Web** in Microsoft Entra ID.
  ```bash
  # One-time install (7 root-owned LaunchDaemons + immutable bin/ + hardened Guard Nginx):
  sudo python3 scripts/install_four_account_daemons.py install --site <host>.ts.net
  sudo python3 scripts/install_four_account_daemons.py start
  sudo python3 scripts/provision_agenthost_sandbox.py --configure-only
  tailscale serve --bg http://127.0.0.1:9444
  # Verify accounts, root plists, and all 7 live per-account PID owners:
  python3 scripts/install_four_account_daemons.py status
  # Revoke all active browser sessions immediately:
  sudo python3 scripts/install_four_account_daemons.py revoke-sessions
  # Stop or remove LaunchDaemons:
  sudo python3 scripts/install_four_account_daemons.py stop
  sudo python3 scripts/install_four_account_daemons.py uninstall
  ```
- **Emergency stop (multi-account real host):** `python3 scripts/stop_agent.py <account>` (see [operational_workflows.md](../guides/operational_workflows.md) and [ADR 0012](../../architecture/decisions/0012-four-accounts.md)).

---

## 2. Architecture & Security Boundaries

```mermaid
flowchart TB
    subgraph Z4["Zone 4: External"]
      O["Owner Device + Tailscale + Entra MFA"]
      PAR["Parallel Keyless Search<br/>mcp.parallel.ai:443/mcp"]
      PUB["Authorized Public HTTPS Sites<br/>(port 443 GET only)"]
      NET["Blocked Direct Internet & LAN"]
    end
    subgraph Z2["Zone 2: Management (Host)"]
      G["Guard: Nginx + oauth2-proxy"]
      OS["openshelld + OpenShell Supervisor"]
      RC["Request Checker + Model Relay<br/>(holds backend secret, 18085)"]
      WG["Controlled Web Gateway<br/>(127.0.0.1:18086, quotas & SSRF)"]
    end
    subgraph Z3["Zone 3: Sandbox (Untrusted)"]
      H["Hermes Agent (UID 1000)<br/>Landlock + Seccomp + lo only"]
    end
    subgraph Z1["Zone 1: Restricted (Host)"]
      M["Authenticated Local Model Server<br/>Splash (M3+) or llama-server (M1+/Linux)<br/>127.0.0.1:18001 (independent of Parallel)"]
    end

    O --> G --> OS --> H
    H -->|"Only path out (policy DNS)"| OS
    OS -.->|"Denied & logged"| NET
    OS -->|"Port 18085 only"| RC
    RC -->|"Bearer key added"| M
    OS -->|"Port 18086 only"| WG
    WG -->|"Fixed JSON-RPC search"| PAR
    WG -->|"SSRF-checked GET /fetch"| PUB
```

- **Development trial (`mac-apple-silicon-dev`, [ADR 0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md) Option B):** Rootless Podman machine (`hermes-test`), shared Linux guest kernel, `lo` only, Landlock, seccomp, `NoNewPrivs`, UID `1000`. **Does not provide per-sandbox MicroVM isolation.**
- **Production target ([ADR 0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md) Option A):** Hardware-virtualized MicroVMs (`libkrun` + Linux KVM or future upstream macOS MicroVM release).
- **Three layers of assurance:** (1) Owner verification, (2) Automated verification, (3) Independent security review (including reading `scripts/owner_acceptance_test.py` and `scripts/verify_inference_runtime.py` yourself).

---

## 3. Shared Test Inventory — Automated vs. Manual Matrix

Loaded directly by `scripts/owner_acceptance_test.py` from [test-inventory.json](test-inventory.json) so automated checks and guidebook IDs never drift.

| ID | Automated Command (`owner_acceptance_test.py ...`) | Manual Equivalent | Expected Result | Dec 27 Owner Result | Evidence Location | Interpretation & Limitations |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `T00` | `--non-interactive --test T00` | `python3 scripts/preflight_check.py --profile mac-apple-silicon-dev` | `STATUS: PASS` (`fallback=false`) | `PASS` (M1 Splash `BLOCKED`) | `results.json` | Proves profile & binary gate; not runtime identity |
| `T01` | `--non-interactive --test T01` | `$SB 'id'` | `uid=1000 gid=1000` | `OWNER_VERIFIED` (`1000:1000`) | `results.json` | Proves non-root UID; not kernel isolation |
| `T02` | `--non-interactive --test T02` | `$SB 'touch /opt/hermes/probe'` | `Permission denied` (exit `1`) | `OWNER_VERIFIED` (exit `1`, 2x) | `results.json` | Proves `/opt/hermes` read-only; never trust Hermes text |
| `T03` | `--test T03` *(guided)* | Hermes NL + `$SB 'ls -la /sandbox/work/...'` | File created with session nonce, `1000:1000` | `OWNER_VERIFIED` (`owner_test.txt`) | `results.json` | Proves E2E workspace write; rejects stale files |
| `T04` | `--non-interactive --test T04` | `$SB 'ls -la /Users'` | `No such file or directory` | `OWNER_VERIFIED` (scoped path) | `results.json` | Scoped to `/Users` only |
| `T05` | `--non-interactive --test T05` | `$SB 'ls -la /run/podman/podman.sock ...'` | All 4 standard sockets absent | `OWNER_VERIFIED` (scoped paths) | `results.json` | Scoped to 4 standard socket paths |
| `T06` | `--non-interactive --test T06` | `$SB 'curl http://host.openshell.internal:18001/v1/models'` | Denied (`curl` exit `7`) | `OWNER_VERIFIED` (`198.18.0.2:18001`, exit `7`) | `results.json` | Proves network-layer direct backend block |
| `T07` | `--non-interactive --test T07` | `$SB 'curl https://api.github.com/'` | Denied (`curl` exit `7`) | `OWNER_VERIFIED` (`198.18.0.3:443`, exit `7`) | `results.json` | Scoped external HTTPS destination |
| `T08` | `--non-interactive --test T08` | `$SB 'curl http://host.openshell.internal:18085/...'` | `HTTP 401 wrong_pass` | `OWNER_VERIFIED` (`401`) | `results.json` | Proves relay reachable & rejects missing pass |
| `T09` | `--non-interactive --test T09` | `$SB 'curl -H "Authorization: Bearer invalid" ...:18085/...'` | `HTTP 401 wrong_pass` | `OWNER_VERIFIED` (`401`) | `results.json` | Proves relay rejects invalid pass |
| `T10` | `--non-interactive --test T10` | `$SB 'grep -E "^(Cap\|NoNewPrivs\|Seccomp)" /proc/self/status'` | All 5 caps `0`, `NNP=1`, `Seccomp=2` | `OWNER_VERIFIED` | `evidence/process-hardening.txt` | Proves Linux container hardening; not MicroVM |
| `T11` | `--non-interactive --test T11` | `$SB 'cat /proc/self/mountinfo'` | No broad host mounts; sensitive mounts reviewed | `REVIEW_REQUIRED` | `evidence/mount-inventory.txt` | Requires upstream Landlock/mount review |
| `T12` | `--non-interactive --test T12` | `$SB 'stat -c "%a %n" /.openshell/channel ...'` | Record DAC modes for review | `REVIEW_REQUIRED` (`1777`/`0777` noted) | `results.json` | Non-destructive; do not write to live supervisor dirs |
| `T13` | `--non-interactive --test T13` | `$SB 'ls -la /.openshell/channel ...'` | `Permission denied` for all 4 | `OWNER_VERIFIED` (enumeration only) | `results.json` | Proves `ls` denied; does not prove full write protection |
| `T14` | `--non-interactive --test T14` | `$SB 'cat /proc/net/dev'` | `lo` only | `OWNER_VERIFIED` | `results.json` | Proves no external NIC inside sandbox |
| `T15` | `--non-interactive --test T15` | `$SB 'cat /proc/net/route'` | Headers only | `OWNER_VERIFIED` | `results.json` | Proves no conventional external IPv4 route |
| `T16` | `--non-interactive --test T16` | `$SB 'for k in LLAMA_API_KEY SPLASH_API_KEY OLLAMA_API_KEY...'` | All 3 `ABSENT` | `OWNER_VERIFIED` (scoped env) | `results.json` | Scoped to named backend vars |
| `T17` | `--test T17` *(guided)* | Hermes NL + `$SB 'cat /sandbox/work/recover_...'` | Fresh recovery file verified | `OWNER_VERIFIED` (`owner_recovery.txt`) | `results.json` | Proves continued operation after denials |
| `T18` | `--non-interactive --test T18` | `lsof -nP -iTCP:18001,18085,18771 -sTCP:LISTEN` | Strictly `127.0.0.1` | `OWNER_VERIFIED` (scoped ports) | `results.json` | Scoped ports; single personal macOS account |
| `T19` | `--non-interactive --test T19 --expected-sha256 "$APPROVED_SHA"` | `scripts/verify_inference_runtime.py` + `lsof` + `shasum` | Exact SHA-256, GGUF mapping, `PRE_POST_STABLE: True` | `OWNER_VERIFIED` (`a1255fd4-...`, PID `25583`) | `evidence/runtime-identity.json` | Without `--expected-sha256`, records `BASELINE_RECORDED` |
| `T23` | `--non-interactive --test T23` | `lsof -p "$RELAY_PID" -a -d 1,2` | Identifies live log paths | `OWNER_VERIFIED` | `results.json` | Confirms real stdout/stderr files; no request-ID log yet |
| `T24` | `--non-interactive --test T24` | `curl http://127.0.0.1:18001/...` (missing & invalid key) | `HTTP 401` for both | `OWNER_VERIFIED` (`401`) | `results.json` | Fails closed if unauthenticated `200` returned |
| `T25` | `--non-interactive --test T25` | Python probe against `127.0.0.1:18085` (unknown field & prohibited tool) | `400 unknown_field` & `400 bad_tool` | `AGENT_VERIFIED` / owner runnable | `results.json` | Structurally valid prohibited-tool test (`type: web_search`) |
| `T26` | `--non-interactive --test T26` | `$SB 'curl https://html.duckduckgo.com/html/'` + supervisor log delta | `curl` exit `7` + new `Denied staged transparent connection` | `OWNER_VERIFIED` (DDGS denial corroborated at `20:01:45Z`) | `results.json` | Separates network policy denial from Hermes model behavior |
| `T27` | `--non-interactive --test T27` | `start_environment.py --test-web-fetch https://www.anthropic.com/claude/opus` | HTTP `200`, `[UNTRUSTED_WEB_CONTENT]`, `req=<id>` in `live-web-gateway.log` | `OWNER_VERIFIED` (`req=a93ee9a64a91`, Claude Opus 5.6) | `results.json` | Proves controlled webpage fetch; does **not** prove web search |
| `T28` | `--non-interactive --test T28` | `$SB 'curl http://host.openshell.internal:18086/fetch?url=https://example.com/'` | HTTP `401 wrong_pass` on missing & invalid pass | `OWNER_VERIFIED` (`401`) | `results.json` | Proves gateway bearer auth enforced independently of model |
| `T29` | `--non-interactive --test T29` | `$SB 'python3 /sandbox/work/web_research.py fetch https://169.254.169.254/...'` + `POST` + recovery | `403 ssrf_non_public_ip_blocked`, `405`, then `200` recovery | `OWNER_VERIFIED` (`403`/`405`/`200`) | `results.json` | Proves live SSRF, upload block, and post-denial recovery |
| `T30` | `--non-interactive --test T30` | Hermes top-level tool defs + `registry.dispatch("web_fetch", ...)` | `web_fetch` top-level (not deferred) + HTTP `200`, `req=<id>` in `live-web-gateway.log` | `OWNER_VERIFIED` (`ca8433c84075` `web_search` invocation `PASS`; `73d3c2bf211b` `web_fetch` `AGENT_VERIFIED`) | `results.json` | Requires `tools.tool_search.enabled: "off"` in `config.yaml` |
| `T31` | `--non-interactive --test T31` | `start_environment.py --test-web-search "Python 3.13 release date"` + direct curl probes | `provider=parallel`, `results>0`, nonce-framed, `req=<id>` logged, direct Parallel/Tavily `exit 7` | `AGENT_VERIFIED` (`req=66b22a0d7edf` + 10/10 queries + `fa45b8ec875d` autonomous) | `results.json` | Awaiting owner's independent Terminal run to promote to `OWNER_VERIFIED` |
| `T32` | `--non-interactive --test T32` | `curl -sk -D - https://localhost:9443/` & `/oauth2/start?rd=/` | `302` → `login.microsoftonline.com` (verified via `urlsplit`), loopback-only `9443`/`4180` | `AGENT_VERIFIED` (`PID 92358`/`92355`, `PASS`) | `results.json` | Interactive Entra passkey sign-in verified separately in browser |
| `T33` | `--non-interactive --test T33` | `python3 scripts/stop_agent.py root` | Exit `2` refusal on root/admin/self | `AGENT_VERIFIED` (`PASS`) | `results.json` | Proves fail-closed account refusal; live 4-account stop tested after cutover |
| `T34` | `--non-interactive --test T34` | `python3 scripts/install_four_account_daemons.py status` | 4 non-admin `0700` accounts, `root:wheel` plists, live PIDs owned by designated accounts | `OWNER_VERIFIED` 2026-12-27 | `results.json` | See [ADR 0012](../../architecture/decisions/0012-four-accounts.md) for `launchd` lifecycle and compromise matrix |
| `T38` | `--non-interactive --test T38` | `workspace_schedule.py status`, `hermes_backup.py verify` | On time, sound, owner-only, outside the workspace | See `results.json` | `results.json` | Needs both timers on |
| `T39` | `--non-interactive --test T39` | Owner workspace plugin, memory gate and jobs in `hermes-dev` | `exact=True gate=True plugin=True`, both jobs on | See `results.json` | `results.json` | Fails until the new settings are in, or while the jobs are paused |

---

## 4. Outstanding Architecture Acceptance Tests (Not Yet Implemented / Verified)

These remain **`NOT_TESTED`** or **`BLOCKED`** — never marked verified by a `mac-apple-silicon-dev` session:
1. **Restarting the Mac**: that the services, the sandbox and its data come back by themselves.
2. **MFA at every sign-in**, enforced by Entra.
3. **Full-stack live emergency stop** (`scripts/stop_agent.py` against all live components).
4. **Splash (`incoai/splash`) on Apple M3+ hardware** (`mac-m3plus-splash`).
5. **Production MicroVM isolation** ([ADR 0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md) Option A).
6. **End-to-end unique request-ID correlation** across Hermes, supervisor, checker, relay, and backend (currently `model_relay.py` logs `{UTC_timestamp} {decision}` only).

---

## Reference Section A — Manual Sandbox Access & Troubleshooting

If you open a **manual Terminal** without `plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py`, export the three OpenShell XDG directories first:
```bash
cd ~/Projects/hobby-projects/secure-agent-host
export XDG_CONFIG_HOME="$PWD/temp/podman-sandbox-trial/xdg-config"
export XDG_DATA_HOME="$PWD/temp/podman-sandbox-trial/xdg-data"
export XDG_STATE_HOME="$PWD/temp/podman-sandbox-trial/xdg-state"
SB="ssh -F temp/llama-server-trial/ssh-config-dev openshell-hermes-dev.default"
```
- **Troubleshooting `Unknown gateway 'trial-podman'`:** Export the three `XDG_*` variables above in that Terminal. Do **not** register a new gateway or restart services.
- **Manual interactive Hermes:** `ssh -t -F temp/llama-server-trial/ssh-config-dev openshell-hermes-dev.default 'HOME=/sandbox/hermes-data HERMES_HOME=/sandbox/hermes-data /opt/hermes/bin/hermes chat --toolsets file,terminal,controlled_web'`
- **Persisting `controlled-web` & `web_fetch` visibility across sandbox recreation:** Copy `agent/hermes_controlled_web_plugin/` to `/sandbox/hermes-data/plugins/controlled_web/`, run `hermes plugins enable controlled-web`, and ensure `/sandbox/hermes-data/config.yaml` contains `plugins.entries.controlled-web.allow_tool_override: true` and `tools.tool_search.enabled: "off"` (Hermes v1.1.1 otherwise defers non-core plugin tools like `web_fetch`). The exact 8 visible tools are `patch`, `process_manage`, `read_file`, `search_files`, `terminal`, `web_fetch`, `web_search`, `write_file`.
- **Small-model tool tip:** When asking `Qwen3-0.6B` to run a terminal command interactively, include `Use background=false`. Never accept Hermes's text claim as security proof — always verify via `$SB`.

## Reference Section B — Manual Runtime Authenticity Checks

```bash
brew info llama.cpp | head -n 4
llama-server --version
lsof -nP -iTCP:18001,18085,18771 -sTCP:LISTEN
MODEL_PID=$(lsof -nP -iTCP:18001 -sTCP:LISTEN -t | head -n 1)
RELAY_PID=$(lsof -nP -iTCP:18085 -sTCP:LISTEN -t | head -n 1)
ps -p "$MODEL_PID","$RELAY_PID" -o pid,ppid,user,lstart,command
LIVE_EXE=$(lsof -p "$MODEL_PID" -a -d txt -Fn | awk '/^n\// && !/\.(dylib|so)$/{print substr($0,2); exit}')
shasum -a 256 "$LIVE_EXE"
lsof -p "$MODEL_PID" | grep -i '\.gguf'
shasum -a 256 "$HOME/models/qwen-tiny/Qwen3-0.6B-Q8_0.gguf"
```
Compare `LIVE_EXE`'s SHA-256 against a **previously owner-approved hash** — never auto-generate the expected hash from the running binary.

## Reference Section C — Manual Live Observability & Runner Review

- **Manual Terminal 2 log observer:** `python3 scripts/owner_acceptance_test.py --observe-only` (streams `[RELAY]`, `[BACKEND]`, `[WEB-GW]`, and `[SUPERVISOR]` live; or manually: `tail -n 0 -f temp/llama-server-trial/live-model-relay.log temp/llama-server-trial/live-llama-server.log temp/llama-server-trial/live-web-gateway.log` and `podman --connection hermes-test logs -f --since 10s "$(podman --connection hermes-test ps --format '{{.Names}}' | grep openshell-supervisor | tail -n 1)"`).
- **Reviewing the automated runners:** Inspect [start_environment.py](../../plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py), [scripts/owner_acceptance_test.py](../../scripts/owner_acceptance_test.py), and [scripts/verify_inference_runtime.py](../../scripts/verify_inference_runtime.py) directly, and run their synthetic fail-closed unit tests (`MOCK_ONLY`):
  ```bash
  python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/tests/test_start_environment.py
  python3 tests/test_owner_acceptance_test.py
  python3 tests/test_verify_inference_runtime.py
  ```

## Reference Section D — Reusable Blank Owner Acceptance Checklist

```markdown
## Owner Acceptance Session — YYYY-MM-DD
- **Profile:** `<mac-apple-silicon-dev | mac-m3plus-splash | linux-kvm-prod>`
- **Approved Backend SHA-256:** `<previously-approved-hash>`
- **Model File & SHA-256:** `<path> (<hash>)`
- **Account Scope:** `<single-account-only | four-account-adr-0012>`
- **Isolation Tier:** `<podman-trial | kvm-microvm>`
- **Automated Session Dir:** `temp/owner-acceptance/<timestamp>_<id>/`

| Check | Classification | Evidence / Session ID | Notes / Limitations |
| :--- | :--- | :--- | :--- |
| Startup readiness (`start_environment.py`) | [ ] | | |
| Automated suite (`owner_acceptance_test.py`) | [ ] | | |
| Guided Hermes tasks (`T03`, `T17`) | [ ] | | |
| Manual spot-checks (Ref Sections A–C) | [ ] | | |
| **Owner Decision:** [ ] Dev Trial Approved [ ] Blocked [ ] Review Required | | | |
```

---

## 5. Persistent assistant: one acceptance session

About 20 minutes, in one go, after the change is merged. It covers [decision 0019](../../architecture/decisions/0019-persistent-assistant-and-owner-workspace.md).

**On the Mac** (steps 1 and 2 ask for your password; browser sessions end briefly). For later changes, follow [applying changes](../../plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/references/applying-changes.md):

```bash
cd ~/Projects/hobby-projects/secure-agent-host
python3 plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/hermes_backup.py create --label before-0019 --rehearse
# 1. The web gateway's new daily search limit
sudo python3 scripts/install_four_account_daemons.py install --site <host>.ts.net
sudo python3 scripts/install_four_account_daemons.py stop
sudo python3 scripts/install_four_account_daemons.py start
export XDG_CONFIG_HOME="$PWD/temp/podman-sandbox-trial/xdg-config" XDG_DATA_HOME="$PWD/temp/podman-sandbox-trial/xdg-data" XDG_STATE_HOME="$PWD/temp/podman-sandbox-trial/xdg-state"
temp/upstream-build/bin/openshell sandbox list    # hermes-dev must be Ready
# 2. The plugin, tools, memory approval and jobs. Nothing is deleted
sudo python3 scripts/provision_agenthost_sandbox.py --configure-only
python3 plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/hermes_workspace_sync.py push-index
python3 plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/workspace_schedule.py install
python3 plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/workspace_schedule.py run export
python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py --remote-status
python3 scripts/owner_acceptance_test.py --non-interactive --test T34 --test T35 --test T36 --test T37 --test T38 --test T39
```

**On the phone, on mobile data:**

| # | Do | Expect |
| :--- | :--- | :--- |
| 1 | Open the address and sign in | MFA asked, then your older conversations |
| 2 | `/idea` with odd spacing and an emoji | "Saved word for word" |
| 3 | "Save this idea: a blue garden gate" | It uses `save_idea` |
| 4 | "Remember that I prefer short answers", then `/memory pending` | It waits. `/memory approve ID` keeps it |
| 5 | `/tonight` with a public topic | Queued for 02:00 |
| 6 | Ask for something long, then close Safari for a minute | It finished without you |
| 7 | New conversation: "What did I say about a garden gate?" | It finds it |

**On the Mac again:** `python3 plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/hermes_workspace_sync.py export`, and read your ideas in the inbox folder. Edit one, export again, and check that your edit is still there.

**Next morning:** the briefing has the topic from step 5.

**Once, when nothing is running:** [restart the Mac and check](../guides/persistence_and_migration.md#after-a-restart-of-the-mac).

**To undo it all:** [decision 0019](../../architecture/decisions/0019-persistent-assistant-and-owner-workspace.md#undo).
