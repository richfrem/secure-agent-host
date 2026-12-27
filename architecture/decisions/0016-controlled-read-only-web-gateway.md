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
   - **SSRF & DNS-rebinding defense:** Resolves target hostnames before connecting and rejects any non-global IP (RFC 1918 private, loopback, link-local / cloud metadata `169.254.169.254`, CGNAT `100.64.0.0/10`, IPv6 ULA/link-local, multicast, reserved) on **both** the initial URL and every redirect hop (maximum 3 hops).
   - **Anti-exfiltration & hygiene:** Caps URL length (≤ 512 chars), search query length (≤ 256 chars), and response size (≤ 512 KB raw, ≤ 16 KB plain-text excerpt). Strips all caller cookies and auth headers.
   - **Indirect prompt-injection framing:** Strips `<script>`, `<style>`, and HTML markup, returning plain text wrapped in explicit `[UNTRUSTED_WEB_CONTENT]` delimiters.
   - **Audit logging:** Logs `{UTC_timestamp} req=<id> <ALLOWED|REFUSED> <status_or_reason> <host><path> bytes=<n>` with `X-Web-Request-Id` response headers and zero credentials.

## Consequences

- Hermes can perform controlled public web searches (`/search?q=...`) and webpage reads (`/fetch?url=https://...`) only while the owner has the gateway running, while direct internet and LAN access remain blocked by `openshell-supervisor`.
- Plain-text extraction and untrusted-content framing are defense-in-depth, not a complete cure for indirect prompt injection; high-sensitivity workspaces should later pair this gateway with an isolated Scout MicroVM (ADR [0014](0014-upstream-openshelld-podman-trial.md) Option A).
