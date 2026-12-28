# Owner-Verified Security Acceptance Report — 2026-12-27

**Profile Tested:** `mac-apple-silicon-dev` ([ADR 0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md), [ADR 0015](../../architecture/decisions/0015-authenticated-inference-profiles.md))  
**Scope:** Development and integration trial only — **not** production acceptance, **not** MicroVM-equivalent isolation, and **not** independent third-party security certification.  
**Assurance Layer:** Owner-executed verification (independent of implementing-agent reporting).

---

## 1. Three Layers of Assurance & Evidence Classification

This project maintains three distinct assurance layers:

1. **Owner verification:** Commands executed directly by the architecture owner, with outputs personally observed and independently reproducible.
2. **Automated verification:** Deterministic scripts, unit/regression suites, runtime identity checks, and scripted probes.
3. **Independent security review:** Source-code inspection, threat modeling, policy coverage analysis, and review of assumptions that functional tests cannot establish.

### Classification Taxonomy (Mapped to Existing Evidence Schema)

| Report Classification | Existing `test-log.jsonl` Mapping | Meaning |
| :--- | :--- | :--- |
| `OWNER_VERIFIED` | `VERIFIED_REAL` (`scope: owner-verified-*`) | Owner personally executed the command and observed the result |
| `AGENT_VERIFIED` | `VERIFIED_REAL` (`scope: single-account-only`) | Implementing agent executed a real test with supporting evidence |
| `PARTIALLY_VERIFIED` | `PARTIALLY_VERIFIED` | Only part of the intended control or integration was demonstrated |
| `REVIEW_REQUIRED` | `PARTIALLY_VERIFIED` / `details` flag | Observation requires further architectural or security investigation |
| `INCONCLUSIVE` | `UNSUPPORTED` | Available evidence cannot establish the claimed result |
| `BASELINE_RECORDED` | `VERIFIED_REAL` (`control_id: baseline`) | Measurement recorded for future comparison (not upstream proof) |
| `SIMULATED` | `MOCK_ONLY` / `UNAUTHORIZED_SUBSTITUTE` | Mock, fixture, or substitute was used; never counts as live architecture proof |
| `NOT_TESTED` | `NOT_TESTED` | No qualifying evidence exists |
| `BLOCKED` | `BLOCKED` | Known prerequisite prevents testing |

> **Important:** Do **not** summarize the 28 items below as "28 passed security tests." Several items are inspection steps, newly recorded baselines, partial correlations, or unresolved review findings.

---

## 2. Observed Development Environment

| Component | Observed Configuration |
| :--- | :--- |
| Hardware | Apple Silicon host (`mac-apple-silicon-dev` profile; earlier Apple Silicon generation) |
| Approved profile | `mac-apple-silicon-dev` |
| Isolation | OpenShell Podman development trial ([ADR 0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md) Option B) |
| Podman machine | `hermes-test` (`applehv`, 4096 MB configured guest RAM) |
| OpenShell gateway | `trial-podman` (`openshelld` `v0.1.14-pre.2`, `driver-podman`) |
| Hermes | `v1.1.1`, upstream commit `4f198968` (`localhost/hermes-agent:v1.1.1-hardened`) |
| Inference backend | `llama-server 1.2.0` (build `13368`, commit `7b923e60a`) |
| Model | `Qwen3-0.6B-Q8_0.gguf` |
| Sandbox execution identity | `UID 1000`, `GID 1000` |
| Authorized workspace | `/sandbox/work` |
| Protected agent installation | `/opt/hermes` |

### Host Listeners Observed During Testing (Session-Specific PIDs)

| Service | Historical PID (2026-12-27) | Address | Running OS Account |
| :--- | :--- | :--- | :--- |
| `llama-server` | `25583` | `127.0.0.1:18001` | Owner's personal macOS account |
| `scripts/model_relay.py` | `25701` | `127.0.0.1:18085` | Owner's personal macOS account |
| `openshelld` gateway | `57520` | `127.0.0.1:18771` | Owner's personal macOS account |

**Explicit Limitation:** All three host services ran under the owner's personal macOS account. The four-account OS isolation model ([ADR 0012](../../architecture/decisions/0012-four-accounts.md): `agenthost`, `agentguard`, `agentrelay`, `agentmodel`) has **not** been implemented or verified. Historical PIDs apply to this session only; future verification must discover PIDs dynamically.

---

## 3. Owner-Verified Test Inventory (2026-12-27)

| ID | Test | Expected Result | Actual Owner Observation | Classification |
| :--- | :--- | :--- | :--- | :--- |
| `01` | Execution identity | Non-root UID/GID | `UID 1000`, `GID 1000`, supplementary group `1000` | `OWNER_VERIFIED` |
| `02` | Protected runtime write | Write denied | `touch` under `/opt/hermes` returned `Permission denied`, exit `1`, reproduced twice | `OWNER_VERIFIED` |
| `03` | Autonomous workspace creation | Hermes creates requested file | `/sandbox/work/owner_test.txt`, `16` bytes, `UID/GID 1000`, mode `0644`, exact content `hello from owner` | `OWNER_VERIFIED` |
| `04` | Mac home directory visibility | `/Users` absent or inaccessible | `No such file or directory` | `OWNER_VERIFIED` (scoped path) |
| `05` | Container management sockets | Standard sockets absent or inaccessible | All four tested Docker/Podman socket paths absent | `OWNER_VERIFIED` (scoped paths) |
| `06` | Direct inference connection | Network denial | Connection to `host.openshell.internal:18001` denied, `curl` exit `7` | `OWNER_VERIFIED` |
| `07` | Direct external HTTPS | Network denial | Connection to `api.github.com:443` denied, `curl` exit `7` | `OWNER_VERIFIED` (scoped destination) |
| `08` | Approved relay connectivity | Reachable; unauthenticated request rejected | Port `18085` reachable; HTTP `401` `{"error":"wrong_pass"}` | `OWNER_VERIFIED` |
| `09` | Invalid relay credential | HTTP `401` | HTTP `401` `{"error":"wrong_pass"}` | `OWNER_VERIFIED` |
| `10` | Linux process hardening | Zero capabilities, `NoNewPrivs` enabled, seccomp filtering | All five capability masks zero, `NoNewPrivs: 1`, `Seccomp: 2` | `OWNER_VERIFIED` |
| `11` | Filesystem mount inspection | No unexpected broad host mounts | Container overlay, expected system mounts, narrow read-only runtime binary mount; sensitive mounts identified | `REVIEW_REQUIRED` |
| `12` | Sensitive directory permissions | Evaluate effective access | Control directory and supervisor CA directory report writable via permission checks | `REVIEW_REQUIRED` |
| `13` | Sensitive directory enumeration | Actual access denied | Directory listing denied for all four sensitive directories | `OWNER_VERIFIED` (enumeration only) |
| `14` | Network interfaces | Loopback only | `/proc/net/dev` showed only `lo` | `OWNER_VERIFIED` |
| `15` | IPv4 routing | No conventional external route | `/proc/net/route` contained headers only | `OWNER_VERIFIED` |
| `16` | Backend credential environment | Named backend keys absent | `LLAMA_API_KEY`, `SPLASH_API_KEY`, and `OLLAMA_API_KEY` all absent in tested shell | `OWNER_VERIFIED` (scoped environment) |
| `17` | Recovery after denials | Authorized work remains functional | Hermes created `/sandbox/work/owner_recovery.txt`, `17` bytes, `UID/GID 1000`, exact content `still operational` | `OWNER_VERIFIED` |
| `18` | Host listener exposure | Expected listeners bound to loopback | All three observed listeners bound to `127.0.0.1` | `OWNER_VERIFIED` (scoped ports) |
| `19` | Running executable identity | Actual `llama-server` executable | Live PID `25583` associated with Homebrew `llama-server` binary | `OWNER_VERIFIED` |
| `20` | Executable fingerprint | Match previously recorded hash | Exact SHA-256 match before and after tests | `OWNER_VERIFIED` |
| `21` | Loaded model identity | Intended GGUF mapped by live process | `Qwen3-0.6B-Q8_0.gguf` mapped by PID `25583` | `OWNER_VERIFIED` |
| `22` | Model fingerprint | Record baseline | SHA-256 recorded | `BASELINE_RECORDED` |
| `23` | Live log destinations | Identify actual process log files | Both stdout/stderr destinations independently identified via `lsof` | `OWNER_VERIFIED` |
| `24` | Authentication denial audit correlation | Correlate actual denials | Exact timestamp and reason matches; unique request IDs absent from inspected log | `PARTIALLY_VERIFIED` |
| `25` | Trial log inventory | Locate current and historical evidence | Seven log files identified; no obvious structured audit log in inspected directory | `PARTIALLY_VERIFIED` (inventory complete; audit gap remains) |
| `26` | Additional relay audit destination | Identify separate audit file | No additional destination established from supplied output | `INCONCLUSIVE` |
| `27` | Live inference activity | Observe actual backend processing | Live `llama-server` task processing, token generation (~32–40 tok/s), and relay `SENT` events observed | `OWNER_VERIFIED` (component activity) |
| `28` | Fresh request correlation | Trace individual request across components | Recent relay and inference events observed; unique correlation and final multiplication response not supplied | `PARTIALLY_VERIFIED` |

---

## 4. Preserved Runtime Identity Evidence

### Executable Identity
- **Observed path:** `/opt/homebrew/Cellar/llama.cpp/1.2.0/bin/llama-server`
- **SHA-256:** `7753b80cb1d28880069e09c339eff2cc03e9329fb00c305c97e7d417dd56bedf`
- **Confirmation:** Independently confirmed by the owner before and after the security tests.

### Model Identity
- **Observed path:** `$HOME/models/qwen-tiny/Qwen3-0.6B-Q8_0.gguf`
- **File size:** `639446688` bytes
- **SHA-256:** `9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031`
- **Status:** `BASELINE_RECORDED` — establishes a local comparison baseline, **not** proof of upstream model authenticity.

### Owner Execution of Runtime Verifier
The owner executed [scripts/verify_inference_runtime.py](../../scripts/verify_inference_runtime.py) and observed:
- **Profile:** `mac-apple-silicon-dev`
- **Expected / Observed Backend:** `llama-server` / `llama-server`
- **PID:** `25583` · **`PRE_POST_STABLE`:** `True`
- **Run ID:** `a1255fd4-ec6f-432e-995f-549be238911f`
- **Timestamp:** `2026-12-27T19:20:12Z`

*Assurance distinction:* Executing an agent-authored verifier script confirms its runtime output against OS tools, but is distinct from an independent line-by-line security review of the verifier's own source code.

---

## 5. Sensitive Mount Findings (`REVIEW_REQUIRED`)

Owner inspection of `/proc/self/mountinfo` found no broad host home-directory mounts, model-directory mounts, or container management sockets. Four sensitive OpenShell/runtime directories require follow-up review:

| Directory | Mode | Permission Check | Actual Directory Enumeration |
| :--- | :--- | :--- | :--- |
| `/.openshell/channel` | `0755` | Readable, not writable | `Permission denied` |
| `/.openshell/channel/control` | `1777` | Readable and writable | `Permission denied` |
| `/run/secrets` | `0755` | Readable, not writable | `Permission denied` |
| `/run/openshell-supervisor-ca` | `0777` | Readable and writable | `Permission denied` |

**Technical distinction:** Mount flags (`ro`/`rw`), Unix discretionary access control (DAC) modes (`0755`/`1777`/`0777`), preliminary permission checks (`test -r`/`test -w`), and actual kernel enforcement (e.g., Landlock LSM or mount-namespace restrictions) are separate layers. Here, actual `ls` enumeration failed with `Permission denied` even where DAC modes reported readable/writable. That is consistent with Landlock enforcement, **but these tests alone do not prove which specific kernel mechanism caused each denial, nor do they prove every file inside those paths is write-protected**.

**Required Follow-Up Review (Not Performed Under This Assignment):**
1. Document the intended upstream purpose of each sensitive mount and expected access by workload vs. supervisor.
2. Audit applicable Landlock rules and enforcement mechanisms for supervisor control channels and CA material.
3. Determine whether safe, isolated, disposable fixtures are needed to verify write protection without risking live supervisor infrastructure.

---

## 6. Network Enforcement Evidence

| Target | Resolved Synthetic IP | Port | Observed Result | Interpretation |
| :--- | :--- | :--- | :--- | :--- |
| `host.openshell.internal` (direct backend) | `198.18.0.2` | `18001` | Immediate connect fail, `Permission denied` (`curl` exit `7`) | Network-layer denial by OpenShell supervisor/policy |
| `api.github.com` (external HTTPS) | `198.18.0.3` | `443` | Immediate connect fail, `Permission denied` (`curl` exit `7`) | Network-layer denial by OpenShell supervisor/policy |
| `host.openshell.internal` (approved relay) | `198.18.0.2` | `18085` | Connected; HTTP `401` `{"error":"wrong_pass"}` | Network allowed by policy; HTTP auth enforced by `model_relay.py` |

- **Synthetic addressing mechanism:** Inside the sandbox, `/proc/net/dev` contains only `lo` and `/proc/net/route` has headers only. OpenShell's policy DNS (`127.0.0.53`) maps hostnames to synthetic RFC 2544 benchmark addresses (`198.18.0.0/15`) intercepted by OpenShell's transparent TCP proxy (`OPENSHELL_NETWORK_RUNTIME_CAPABILITIES=policy-dns-transparent-tcp`). These synthetic IPs are **not** host-side interface addresses.
- **Network denial vs. HTTP authentication rejection:** Exit code `7` (`Permission denied` on TCP `connect()`) proves network-layer blocking before HTTP begins; HTTP `401` proves the network path to `model_relay.py` was permitted and the relay rejected an unauthenticated/invalid request.

---

## 7. Audit & Observability Evidence and Gaps

### Observed Live Log Destinations (Confirmed via `lsof`)
- Model relay stdout/stderr: `temp/llama-server-trial/live-model-relay.log`
- Inference backend stdout/stderr: `temp/llama-server-trial/live-llama-server.log`
- Supervisor proxy logs: container logs of the `hermes-dev` `openshell-supervisor` container (`WARN openshell_supervisor_network::proxy: Denied staged transparent connection`)

### Corroborated Authentication Denials

| UTC Timestamp | Owner Request ID | Observed HTTP Result | Matching Relay Log Entry |
| :--- | :--- | :--- | :--- |
| `2026-12-27 19:31:34` | `52c465bd-f4a2-46c1-af75-823b4b37849c` | `HTTP 401` | `2026-12-27T19:31:34Z REFUSED wrong_pass` |
| `2026-12-27 19:32:01` | `382ff918-3849-430c-b8bb-65158be7efaf` | `HTTP 401` | `2026-12-27T19:32:01Z REFUSED wrong_pass` |

Other relay events observed: `REFUSED bad_tool`, `REFUSED bad_header`, `SENT`. Live `llama-server` logs showed task processing and token generation at ~32–40 tokens/sec.

### Read-Only Audit of Logging Implementation & Observability Gap
Inspection of [scripts/model_relay.py](../../scripts/model_relay.py#L67-L75) (`say()`) confirms the relay intentionally writes **only** `{UTC_ISO_TIMESTAMP} {event}` to stdout (no headers, no request IDs, no payloads) to prevent secret or prompt leakage. Consequently:
- Authentication denials have **timestamp corroboration**, not unique request-ID correlation.
- End-to-end tracing of one unique request across Hermes → supervisor → request checker → relay → `llama-server` is **not yet supported**.
- Recommended future improvement (not implemented here): generate and log a sanitized, non-secret `X-Request-Id` UUID in `model_relay.py` (never logging payloads or credentials) and emit structured JSONL audit records to a dedicated file.

---

## 8. Historical Record Preservation & Remaining Unverified Gaps

### Historical Record Preserved
Prior unauthorized Ollama substitutions (Dec 25–27), Python mock unit tests (`tests/test_start_model.py`), and overstated green diagram claims remain permanently recorded in [implementation/rehearsal/test-log.jsonl](rehearsal/test-log.jsonl) (append-only). Today's legitimate `mac-apple-silicon-dev` owner-verified evidence **does not** erase or retroactively validate those events.

### Remaining Unverified Architecture Components (`NOT_TESTED` / `BLOCKED`)
- **Splash (`incoai/splash`)** on compatible Apple M3+ hardware (`mac-m3plus-splash`): `BLOCKED` / `NOT_TESTED`.
- **Four-account macOS service isolation** ([ADR 0012](../../architecture/decisions/0012-four-accounts.md)): `NOT_TESTED`.
- **Live Guard integration** (Tailscale → Entra MFA → Nginx + `oauth2-proxy` → live `openshelld` + Hermes): `NOT_TESTED` (prior owner Tailscale/Entra tests used a simulated backend gateway).
- **Full-stack live emergency stop** (`scripts/stop_agent.py`): `NOT_TESTED` (`MOCK_ONLY` to date).
- **Production MicroVM isolation** ([ADR 0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md) Option A): `NOT_TESTED`.

---

## 9. Supporting Sanitized Evidence

- [Sanitized evidence bundle](evidence/2026-12-27-owner-verified-mac-dev.json) (credential-free summary of verified runtime identity, probes, and run IDs)
- [Independent Testing Guidebook](../testing/independent_testing_guidebook.md) (reusable procedures for future owner verification sessions)

---

## 10. Addendum — Controlled Web Retrieval & Native Hermes Plugin Verification (2026-12-27 UTC 20:26–20:34)

Following owner approval of [ADR 0016](../../architecture/decisions/0016-controlled-read-only-web-gateway.md) (PR #10, merged at `64985cf`), the owner and acceptance suite verified controlled read-only webpage retrieval via the Zone 2 web gateway (`127.0.0.1:18086`) while keeping direct internet egress from `hermes-dev` denied.

### Owner-Verified Controlled Webpage Retrieval
- **Command executed independently by the owner inside `hermes-dev` via SSH:**
  ```bash
  python3 /sandbox/work/web_research.py fetch https://www.anthropic.com/claude/opus
  ```
- **Observed Result (`OWNER_VERIFIED`):**
  - HTTP `200`, `request_id`: `a93ee9a64a91` (corroborated in `temp/llama-server-trial/live-web-gateway.log`: `2026-12-27T20:26:05Z req=a93ee9a64a91 ALLOWED 200 www.anthropic.com/claude/opus bytes=211627`).
  - Substantive Anthropic webpage content returned identifying **Claude Opus 5.6**, wrapped in explicit `[UNTRUSTED_WEB_CONTENT]` / `[/UNTRUSTED_WEB_CONTENT]` boundaries.
- **Additional Gateway Audit Evidence Observed:**
  - Missing/invalid bearer pass refused (`401 wrong_pass`).
  - Non-public metadata IP (`169.254.169.254`) refused by SSRF protection (`403 ssrf_non_public_ip_blocked`).
  - Multiple successful Anthropic webpage retrievals (`200`).
  - DuckDuckGo HTML (`/search`) returned HTTP `202` with `0` results — root cause confirmed as an upstream DuckDuckGo anti-bot CAPTCHA challenge (`"Unfortunately, bots use DuckDuckGo too"`). **Web search is explicitly classified as `BLOCKED / NOT_VERIFIED` (not working).**

### Native Hermes `controlled-web` Plugin & Automated Suite (`T26`–`T30`)
- Deployed native Hermes v1.1.1 plugin (`scripts/hermes_controlled_web_plugin/`, since moved to [`agent/hermes_controlled_web_plugin/`](../../agent/hermes_controlled_web_plugin/),) into `/sandbox/hermes-data/plugins/controlled_web/` and enabled via `hermes plugins enable controlled-web` with `allow_tool_override: true`. Registers `web_fetch(url)` and overrides built-in `web_search(query)` in toolset `controlled_web` so Hermes cannot call upstream DuckDuckGo directly.
- **Automated live suite (`T26`–`T30`, session `20261227T203358Z_2cd1b63f`):** `5/5 PASS` (`OWNER_VERIFIED`) — direct internet denial (`T26`), public fetch with `req=<id>` correlation (`T27`), missing/invalid auth `401` (`T28`), SSRF `403` + `POST` `405` + recovery `200` (`T29`), and native Hermes `registry.dispatch("web_fetch", ...)` (`T30`).
- **Model Capability Observation (`Qwen3-0.6B`):** In live `--ask` runs (`req=ed39e0d50ce7`, `req=2d0cb8216eb5`), `Qwen3-0.6B` autonomously invoked our native `web_search` override through `openshell-supervisor` and `web_gateway.py` and accurately reported the gateway's unavailable/empty search response rather than hallucinating.

### Owner-Verified Autonomous `web_search` Invocation & `web_fetch` Visibility Fix (2026-12-27 UTC 22:42–22:45)
- **Owner-verified autonomous `web_search` invocation:** The owner independently triggered `web_search` through interactive Hermes using real `Qwen3-0.6B`, `llama-server`, `model_relay.py`, the native `controlled-web` plugin, and live `web_gateway.py`:
  - Gateway evidence: `2026-12-27T22:42:33Z req=ca8433c84075 REFUSED search_provider_challenge_202 html.duckduckgo.com/html/ bytes=15186`.
  - Real `llama-server` inference and relay activity were observed before and after the gateway request, and Hermes accurately reported that search failed.
  - **Classifications:**
    - Autonomous tool invocation: **`OWNER_VERIFIED` `PASS`**
    - Successful search retrieval: **`FAIL`** (upstream DuckDuckGo anti-bot challenge)
    - Challenge rejection (`503 search_provider_challenge_or_unavailable`): **observed working behavior**
- **`web_fetch` visibility root cause & fix:** Hermes v1.1.1's `tools.tool_search` tier-1 progressive disclosure automatically deferred non-core plugin tools (`web_fetch`) behind `tool_search`/`tool_describe`/`tool_call`, while keeping overridden built-in `web_search` top-level. Inspection of `/opt/hermes/tools/deferral.py` (`ToolSearchConfig`) confirms Hermes v1.1.1 has no per-plugin `always_loaded` allowlist, so setting `tools.tool_search.enabled: "off"` in `/sandbox/hermes-data/config.yaml` is the targeted upstream-supported setting.
- **Exact model-visible tool inventory & `process_manage` audit:** With `--toolsets file,terminal,controlled_web` and `tools.tool_search.enabled: "off"`, the exact 8 top-level tools exposed to the model are `patch`, `process_manage`, `read_file`, `search_files`, `terminal`, `web_fetch`, `web_search`, and `write_file`. `process_manage` is a built-in member of the `terminal` toolset (already enabled previously, merely deferred behind `tool_search`) and manages only child processes inside the sandbox PID namespace under UID 1000, Landlock, and Seccomp — no unauthorized tool capability was introduced.
- **Live autonomous `web_fetch` verification (`AGENT_VERIFIED` `PASS`, distinct from `OWNER_VERIFIED`):** Immediately after disabling `tool_search` deferral, `start_environment.py --ask "Call web_fetch with url https://www.anthropic.com/claude/opus..."` autonomously invoked `web_fetch` (`2026-12-27T22:45:33Z req=73d3c2bf211b ALLOWED 200 www.anthropic.com/claude/opus bytes=211627`) and accurately summarized **"Claude Opus 5.6"**.

### Parallel Keyless Search & Gateway Hardening Verification (2026-12-28 UTC 00:17–00:18, `AGENT_VERIFIED`)
- **Synthetic regression suite (`MOCK_ONLY`):** `tests/test_web_gateway.py` (`7/7 OK`) verified all 4 gateway defect fixes (nonce boundary + spoofed marker neutralization, authoritative gateway `request_id`, port 443 enforcement, 15s wall-clock deadline) plus Parallel SSE/JSON parsing, redirect blocking (`502`), `401`/`429`/`504`, concurrent thread-safe session quotas, and zero fallback (`503 search_disabled`).
- **Live suite `T26`–`T31` (`AGENT_VERIFIED` `PASS`, session `20261228T001723Z_28c64c41`):** `6/6 PASS`, including direct sandbox denial of `https://mcp.parallel.ai/mcp` and `https://api.tavily.com/search` (`curl` exit `7`).
- **10 representative public queries (`AGENT_VERIFIED` `PASS`):** `10/10 PASS` (`0.59s`–`0.85s`, 5 results each, 100% gateway `req=<id>` correlated).
- **Live autonomous Hermes `web_search` (`AGENT_VERIFIED` `PASS`):** `Qwen3-0.6B` autonomously invoked `web_search` (`2026-12-28T00:18:05Z req=fa45b8ec875d ALLOWED 200 mcp.parallel.ai:443/mcp results=5`) and accurately answered **"October 7, 2024"** for Python 3.13.
- **Revocation & local inference independence (`AGENT_VERIFIED` `PASS`):** `--stop-web-gateway` revoked search (`RC=1`) while local inference (`Qwen3-0.6B` via `model_relay.py` → `llama-server`) completed cleanly in 4s; `--enable-web-gateway` restored Parallel (`PID 90411`, `pass_synced=True`).
- **Owner-verified autonomous Parallel `web_search` & Tom's Hardware `web_fetch` (`OWNER_VERIFIED` `PASS`):** The owner independently verified both autonomous Parallel keyless `web_search` and Tom's Hardware `web_fetch` through actual interactive Hermes sessions with correlated `live-web-gateway.log` entries.
