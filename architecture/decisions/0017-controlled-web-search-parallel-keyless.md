# 0017: Single-provider controlled web search using Parallel keyless access

**Status**: ACCEPTED (amended 2026-12-27: enabled by default on normal startup with `--offline` override) · **Date**: 2026-12-27 · **Adds to**: [0016](0016-controlled-read-only-web-gateway.md) · **Supersedes**: Unapproved Tavily candidate on `feat/tavily-controlled-search`

> **Owner Acceptance:** Accepted by the owner on 2026-12-27, including the amendment enabling Parallel keyless search and controlled webpage retrieval by default during normal environment startup while retaining explicit `--offline` mode and instant revocation.

## Context

Unauthenticated HTML scraping of `html.duckduckgo.com` failed with HTTP `202` anti-bot CAPTCHA challenges (independently verified by the owner in `req=ca8433c84075`), not because of a flaw in our Zone 2 gateway architecture. Controlled public webpage retrieval (`web_fetch`) already works and is owner-verified (`req=a93ee9a64a91`).

Pinned Hermes v1.1.1 (`4f198968`) already bundles native Parallel, Perplexity, Tavily, and Exa providers, including keyless search in `/opt/hermes/plugins/web/keyless_mcp.py`. However:

- Configuration inside the untrusted Zone 3 workload is not an enforceable security boundary, and Hermes's native keyless path can fall back across multiple external providers unless strictly constrained.
- OpenShell enforces host/port/binary egress controls but does not independently enforce query length caps, per-session quotas, response byte caps, or untrusted-content framing.
- Therefore, keeping search mediated through the existing Zone 2 `scripts/web_gateway.py` remains justified.

Comparative benchmark context ([Amplifying State of Web Search](https://amplifying.ai/research/state-of-web-search) — comparative evidence using frontier models, not a guarantee for free-tier modes or local `Qwen3-0.6B`):

| Provider | Accuracy |
| :--- | ---: |
| Exa Auto | 91% |
| Perplexity Search | 89% |
| Parallel Fast | 86% |
| Tavily Advanced | 79% |
| Tavily Basic | 67% |

## Live Feasibility Evidence (Phase 1, 2026-12-27)

Tested from the host using Python standard library only (`http.client` + `ssl`), zero external packages, zero credentials, and one harmless public query (`"Python 3.13 release date"`):

- **`https://mcp.parallel.ai/mcp`** (current official endpoint per `docs.parallel.ai/integrations/mcp/search-mcp`):
  - Single-shot `POST /mcp` JSON-RPC 2.0 `tools/call` (`name: "web_search"`, `arguments: {"objective", "search_queries", "session_id"}`), headers `Content-Type: application/json`, `Accept: application/json, text/event-stream`.
  - Result: **HTTP `200`**, **`0.603s`** latency, `Content-Type: text/event-stream`, `21,020` bytes, no redirect, no `initialize` handshake required. Returned structured JSON `{search_id, results: [{url, title, publish_date, excerpts}]}` inside one SSE `data: {...}` frame.
- **`https://search.parallel.ai/mcp`** (legacy endpoint in pinned Hermes v1.1.1):
  - Result: **HTTP `200`**, **`0.597s`** latency, `Content-Type: application/json`, `20,144` bytes, same inner JSON schema.
- **Selected endpoint:** `https://mcp.parallel.ai/mcp` (current officially supported endpoint; parseable with ~5 lines of Python stdlib, no general-purpose MCP client required).

## Decision

1. **Use Parallel keyless search (`https://mcp.parallel.ai/mcp`) as the sole approved web-search provider**, mediated exclusively through the existing Zone 2 `scripts/web_gateway.py` (`127.0.0.1:18086`).
2. **Enabled by default on normal startup (Owner Amendment, 2026-12-27):** Normal environment startup (`scripts/start_environment.py`) automatically starts the Zone 2 web gateway with `--search-provider parallel` and syncs the disposable session pass into `hermes-dev` so Hermes has working `web_search` and `web_fetch` in both interactive and non-interactive modes without manual activation each session.
   - **Explicit offline mode & instant revocation:** Owners can start offline (`--offline`) or disable/re-enable web access anytime (`--stop-web-gateway` / `--enable-web-gateway`) without restarting local inference (`llama-server` / `model_relay.py`). If Parallel is unavailable, the gateway reports the failure accurately while local inference remains operational.
3. **Preserve all four security zones and existing component placement:**
   - **Zone 1 (Restricted):** Local inference runtime (`llama-server` / `splash`) and owner files — completely independent of Parallel.
   - **Zone 2 (Management):** Guard, `openshelld`, `openshell-supervisor`, request checker, model relay, and `scripts/web_gateway.py`.
   - **Zone 3 (Sandbox):** Untrusted Hermes container (`hermes-dev`), default-deny direct internet and LAN egress, zero direct access to Parallel or other search providers.
   - **Zone 4 (External):** Parallel (`https://mcp.parallel.ai/mcp`) and authorized public HTTPS websites fetched via `/fetch`.
4. **Mandatory controls (enforced in Zone 2 outside Hermes):**
   - Fixed single endpoint (`https://mcp.parallel.ai/mcp`), single fixed operation (`tools/call` → `web_search`), **zero** MCP discovery (`tools/list`), **zero** arbitrary outbound `POST` exposed to Hermes, **zero** automatic provider fallback, **zero** paid-service escalation, **zero** external credentials or new local dependencies.
   - Reject all redirects from the search provider.
   - Fixed limits: query ≤ 256 chars, ≤ 50 searches per enabled session (thread-safe counter), raw response ≤ 512 KB, ≤ 5 returned results, snippet ≤ 400 chars, bounded overall wall-clock request deadline (15s), gateway-generated authoritative request IDs (separate from caller correlation IDs), strict port 443 enforcement, and nonce-delimited untrusted-content framing with embedded-marker neutralization.
   - Never send conversation history, local documents, host identifiers, credentials, or model metadata automatically.
   - Opening a returned URL requires a separate controlled `web_fetch` call.

## Alternatives Considered

- **DuckDuckGo HTML scraping:** Demonstrated HTTP `202` anti-bot CAPTCHA failures.
- **Perplexity managed Fast Search:** Free through Hermes, but routes through Nous Research's proxy (`perplexity-gateway.nousresearch.com`), introducing a Nous identity-token lifecycle and two-party external trust relationship.
- **Tavily keyless / API:** Viable, but weaker comparative benchmark accuracy (67% Basic / 79% Advanced vs. 86% Parallel Fast); unapproved branch `feat/tavily-controlled-search` archived without merging.
- **Exa:** Viable, but requires additional plain-text response parsing and free-tier handling.
- **Automatic keyless rotation:** Unacceptable uncontrolled external provider selection and unpredictable data disclosure.
- **Self-hosted search aggregation (SearXNG):** Adds unnecessary container infrastructure and upstream engine rate-limit maintenance.
- **Web fetch only:** Secure and functional, but does not satisfy autonomous web discovery requirements.

## Security & Privacy Implications (Explicit Disclosure)

- **Anonymous query data use:** Under [Parallel's Customer Terms](https://parallel.ai/customer-terms), anonymous/free-tier queries and outputs **may be retained and used by Parallel for model training and service improvement**. An anonymous opt-out and retention period have **not** been established (Zero Data Retention requires Enterprise or EU-residency tiers).
- **Mitigation:** Search is off by default, queries are capped at 256 chars, and private documents, host identifiers, credentials, and conversation history are never automatically sent. Residual risk remains if the user or model puts sensitive text into a search query.
- **Prompt injection:** Retrieved search snippets are untrusted external data; framing alone cannot eliminate prompt injection and must remain paired with Zone 3 sandboxing and Zone 2 policy enforcement.

## Acceptance Criteria

- Phase 2 gateway defect fixes verified by deterministic `MOCK_ONLY` regression tests (content-marker impersonation, gateway-generated authoritative request IDs, strict port enforcement, bounded overall request deadline).
- Live functional verification (`T31` + 10 representative public queries + autonomous Hermes `web_search` and `web_fetch` + gateway request-ID correlation + local inference independence).
- Live security verification (direct sandbox access to Parallel and other providers denied, search unavailable when disabled, instant owner revocation, zero credentials in Zone 3, existing `T26`–`T30` still `PASS`).

## Rollback & Removal Strategy

- **Runtime:** Stop the gateway (`python3 scripts/start_environment.py --stop-web-gateway`) or start with `--search-provider none`.
- **Code:** Remove the Parallel adapter from `scripts/web_gateway.py` (no external packages, containers, or credentials to clean up).
