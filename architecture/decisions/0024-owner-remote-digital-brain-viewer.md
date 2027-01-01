# 0024: Owner-only remote Digital Brain viewer and in-sandbox workspace search

**Proposed for owner approval.** Extends [0018](0018-remote-hermes-browser-access.md) and [0023](0023-digital-brain-storage.md) without weakening the zone boundary in [ARCHITECTURE.md](../../ARCHITECTURE.md).

## Problem

The Digital Brain ([0023](0023-digital-brain-storage.md)) stores Research records in `~/DigitalBrain/research/brain.sqlite` on the host Mac (Zone 1: Restricted), while the owner often captures ideas and reviews research from a phone via Hermes (Zone 3: Sandbox). Blocking Hermes from reading `brain.sqlite` prevents prompt-injected web pages from exfiltrating the owner's library, but it also left the owner unable to search their Research SQLite library from a phone.

## Decision

Keep the two concerns strictly separate:

1. **Owner-only remote Research viewer (Zone 1/2, never Zone 3):**
   - Run a read-only, loopback-only (`127.0.0.1`) HTTP viewer (`brain_web.py`) on the host Mac that opens `~/DigitalBrain/research/brain.sqlite` in SQLite `mode=ro`.
   - Expose it **only** to the authenticated owner through the existing Guard (`agentguard` Nginx + `oauth2-proxy` with Entra MFA + `Agent.Owner` role) over private Tailscale Serve (Funnel OFF).
   - Never expose `personal/brain.sqlite` remotely; Personal remains local Terminal-only.
   - Never allow any Zone 3 sandbox or OpenShell egress rule to reach `brain_web.py`'s loopback port.
   - Allow `GET` and `HEAD` only (`405` on all mutating methods), set strict security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`), and lock the HTML viewer's client-side filter script with a CSP SHA-256 hash (`default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-...'`).

2. **In-sandbox Hermes workspace search skill (Zone 3 only):**
   - Inside Hermes chat, an in-sandbox skill (`search-workspace`) may search only files **already inside** `/sandbox/work/{inbox,research,projects,briefings,handoffs}` (plain-text workspace artifacts).
   - This grants Hermes zero access to Zone 1, zero access to `~/DigitalBrain/*.sqlite`, and zero access to `Personal`.
   - Any future push of approved Research excerpts back into `/sandbox/work` remains a separate future decision (Step 5 in `docs/planning/digital_brain.md`).

## Consequences

- The owner can search and browse their full Research SQLite library from a phone or Mac browser with the same Entra MFA + Tailscale protection already proven in [0018](0018-remote-hermes-browser-access.md).
- Hermes can still answer quick questions about items in its own `/sandbox/work` folder during phone chat, without weakening Zone 3 isolation.
- Wiring `brain_web.py` into live `agentguard` Nginx + LaunchDaemon requires owner approval and live verification before being marked tested.
