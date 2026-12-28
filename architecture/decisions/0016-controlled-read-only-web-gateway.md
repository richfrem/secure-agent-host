# 0016: Controlled read-only web retrieval gateway in Zone 2

**Status**: Approved by the owner · **Date**: 2026-12-27 · **Adds to**: [0006](0006-model-relay.md), [0014](0014-upstream-openshelld-podman-trial.md), [0015](0015-authenticated-inference-profiles.md)

## Context

The owner wants Hermes to perform legitimate public web searches and public webpage research when explicitly requested, without granting the sandbox unrestricted internet access.

Direct internet egress from Zone 3 (even domain-scoped) exposes the sandbox to arbitrary HTTP methods, data exfiltration via `POST` bodies or long URLs, redirect chains, and unstripped active HTML/JavaScript. Conversely, a separate Scout VM adds substantial lifecycle overhead before production MicroVMs are available.

## Decision

1. **Add an owner-controlled, read-only web retrieval gateway (`scripts/web_gateway.py`) in Zone 2 (Host Management)**, bound strictly to `127.0.0.1:18086`.
2. **Off by default; owner-authorized per session.** Hermes cannot start, configure, or enable the gateway. The owner activates it explicitly (e.g., `start_environment.py --enable-web-gateway`) and revokes access immediately by stopping the gateway process.
3. **Preserve default-deny direct internet egress from Zone 3.** `openshell-supervisor` continues to block all direct outbound internet and LAN connections from the sandbox (`api.github.com`, `duckduckgo.com`, etc.). Only one narrow `openshell-supervisor` rule permits `host.openshell.internal:18086`.
4. **Mandatory gateway security controls (enforced outside the model):**
   - **Per-session bearer pass** read via stdin pipe (never on CLI args), distinct from both `model_relay.py`'s pass and the inference backend key.
   - **Public HTTPS `GET`-only:** Refuses `http://`, `file://`, `ftp://`, and all non-`GET` methods (`POST`, `PUT`, `DELETE`).
   - **SSRF & DNS-rebinding defense:** Resolves target hostnames before connecting, rejects any non-global IP (RFC 1918 private, loopback, link-local / cloud metadata `169.254.169.254`, CGNAT `100.64.0.0/10`, IPv6 ULA/link-local, multicast, reserved) on **both** the initial URL and every redirect hop (maximum 3 hops), and connects directly to the validated public IP with TLS SNI (`_PinnedHTTPSConnection`) to close the DNS-rebinding TOCTOU window.
   - **Anti-exfiltration, rate limits & hygiene:** Caps URL length (≤ 512 chars), search query length (≤ 256 chars), response size (≤ 512 KB raw, ≤ 16 KB plain-text excerpt), and request rate (30 requests/minute sliding window, returning `429 rate_limited`). Strips all caller cookies and auth headers.
   - **Fail-closed search challenges:** Returns `503 search_provider_challenge_or_unavailable` if an upstream search engine returns an anti-bot challenge (e.g., DuckDuckGo HTTP `202`) rather than returning an empty `200` result.
   - **Indirect prompt-injection framing:** Strips `<script>`, `<style>`, and HTML markup, returning plain text wrapped in explicit `[UNTRUSTED_WEB_CONTENT]` delimiters. Retrieved content never gains authority to execute commands, disclose credentials, change policies, or authorize additional actions.
   - **Native Hermes integration:** Exposed to Hermes via a small user plugin (`scripts/hermes_controlled_web_plugin/`, since moved to [`agent/hermes_controlled_web_plugin/`](../../agent/hermes_controlled_web_plugin/), deployed to `/sandbox/hermes-data/plugins/controlled_web/`) registering `web_fetch(url)` and explicitly overriding built-in `web_search(query)` (`allow_tool_override: true`) so Hermes cannot invoke unrestricted upstream web tools.
   - **Audit logging:** Logs `{UTC_timestamp} req=<id> <ALLOWED|REFUSED> <status_or_reason> <host><path> bytes=<n>` with `X-Web-Request-Id` response headers and zero credentials.

## Live Policy & Trust-Boundary Audit (Trial Profile)

- **OpenShell Policy v2 (`temp/llama-server-trial/hermes-policy-ip.yaml`):** Adds one narrow `web_gateway` rule (`host.openshell.internal:18086`, `allowed_ips: [192.168.127.254/32]`, same 3 approved binaries). Direct internet egress from Zone 3 remains blocked (`curl` exit `7`).
- **Session credential isolation:** `/sandbox/hermes-data/web-gateway.pass` (`0600`) holds only the disposable per-session gateway pass, never `llama-server`'s key or `model_relay.py`'s pass. Stopping the gateway (`--stop-web-gateway`) revokes access immediately without restarting local inference.
- **Controlled Search Provider & Default Activation (Amended by [ADR 0017](0017-controlled-web-search-parallel-keyless.md)):** Single-provider Parallel keyless search (`https://mcp.parallel.ai/mcp`, zero credentials, zero automatic fallback, redirects rejected) and controlled `web_fetch` are enabled by default during normal startup (`start_environment.py`), with explicit `--offline` mode and instant revocation. Gateway hardening adds authoritative gateway-generated request IDs (separate from caller refs), strict port 443 enforcement, bounded 15s overall wall-clock deadlines, thread-safe session quotas (50/session), and nonce-delimited `[UNTRUSTED_WEB_CONTENT id=...]` framing neutralizing embedded closing markers.
- **Residual exfiltration risk:** URL length (≤ 512 chars) and query length (≤ 256 chars) caps limit bulk exfiltration but cannot prevent leaking short secrets inside URLs, query strings, or redirect paths if the model includes sensitive data; never expose sensitive host data to Zone 3.

## Consequences

- Hermes can perform controlled public web searches (`/search?q=...`) and webpage reads (`/fetch?url=https://...`) only while the owner has the gateway running, while direct internet and LAN access remain blocked by `openshell-supervisor`.
- Plain-text extraction and untrusted-content framing are defense-in-depth, not a complete cure for indirect prompt injection; high-sensitivity workspaces should later pair this gateway with an isolated Scout MicroVM (ADR [0014](0014-upstream-openshelld-podman-trial.md) Option A).
