# 0018: Remote Hermes Browser Access via Tailscale Serve, Guard, and OpenShell Ingress

**Status:** Accepted (implemented for `mac-apple-silicon-dev` four-account LaunchDaemon stack; awaiting final iPhone Safari owner acceptance)  
**Date:** 2026-12-28  
**Supersedes / extends:** Completes the remote browser access deliverable in [design.md](../design.md), [0003-guard.md](0003-guard.md), [0004-guard-sessions-and-approvals.md](0004-guard-sessions-and-approvals.md), and [0012-four-accounts.md](0012-four-accounts.md); keeps [0011-two-ways-to-the-model.md](0011-two-ways-to-the-model.md) (separate direct-chat VM) as an optional future add-on.

## 1. Context

The project objective requires that the owner can open Safari on a phone or laptop, connect over a private Tailscale network, authenticate via Microsoft Entra MFA with the `Agent.Owner` role, and interact with the real sandboxed Hermes agent (including local LLM inference and controlled Parallel web research) without weakening any host, sandbox, or four-account security boundary.

Inspection of the pinned Hermes `v1.1.1` image (`nousresearch/hermes-agent:v1.1.1@sha256:ddd4943...`) and upstream OpenShell (`openshelld` + `openshell` CLI) established two verified native capabilities:

1. **Native Hermes `v1.1.1` Webapp (`dist-webapp`):** Pre-built inside `/opt/hermes/apps/desktop/dist-webapp` and served by `hermes gateway run` when `webapp.enabled: true` on `127.0.0.1:9120`. Setting `webapp.public_url: https://<site>` together with `HERMES_DASHBOARD_SESSION_TOKEN=file:<path>` engages Hermes's native reverse-proxy auth gate (`SessionTokenProvider`), natively setting `window.__HERMES_AUTH_REQUIRED__=true` with matching CSP hashes (zero Nginx HTML/JS rewriting) and authenticating server-injected `X-Hermes-Session-Token` requests plus one-use `/api/ws` tickets minted via `POST /api/webapp/socket-ticket?socket=gateway`.
2. **Native OpenShell authenticated service ingress (`openshell forward service`):** Authenticates to `openshelld` (`127.0.0.1:18771`) over mTLS gRPC and tunnels a single host loopback port (`127.0.0.1:18772`) exclusively to one sandbox loopback port (`127.0.0.1:9120` inside `hermes-dev`), without exposing `openshelld`'s management gRPC API to Nginx or the browser.

Inspection also identified a critical security hazard in unhardened `hermes webapp`: it registers `/api/host-terminal` (WebSocket PTY), `/api/pty`, `socket=host-terminal` tickets, and configuration/environment/pairing/webhook/cron/transfer mutation routes. Exposing those routes directly to the browser would violate our mandatory constraint against exposing unrestricted terminal or management APIs through the browser.

## 2. Decision

Adopt the native Hermes `v1.1.1` Webapp behind Tailscale Serve, our hardened `agentguard` Guard, and a dedicated `agenthost` OpenShell ingress daemon — with **zero** custom chat application, **zero** new external software, **zero** Tailscale Funnel or router port forwarding, and **zero** disabled certificate verification:

```text
Owner iPhone Safari / Mac Browser (Zone 4)
  ↓ Valid Let's Encrypt HTTPS (:443) over private Tailscale WireGuard tailnet (Funnel OFF)
Tailscale Serve (private tailnet only → loopback http://127.0.0.1:9444)
  ↓
Zone 2: Guard segment (macOS account: agentguard)
  ├── Nginx (127.0.0.1:9444 HTTP + 127.0.0.1:9443 TLS 1.3 local)
  │     • Strict server_name <host>.ts.net (unknown Host dropped with 444)
  │     • Origin & Sec-Fetch-Site CSRF enforcement (+ mandatory Origin on /api/ws)
  │     • auth_request /oauth2/auth on EVERY route and WebSocket upgrade
  │     • Explicit 403 block on /api/host-terminal, /api/pty, /api/env, /api/pairing,
  │       /api/webhooks, /api/oauth, /api/cloud, /api/mcp, /api/cron, /api/transfer,
  │       /api/uploads, /api/webapp/access, /api/peer, /api/git, /api/ops, /api/relay,
  │       non-GET /api/config and /api/profiles, and any socket-ticket where socket != gateway
  │     • Upstream keepalive pooling, worker_connections 1024, and rate-queued + cached
  │       immutable /assets/* (after auth_request) to stay within OpenShell's 20-stream forward cap
  │     • Zero HTML/JS sub_filter rewriting; security headers preserved across all locations
  │     • Strips browser cookies and untrusted headers (proxy_pass_request_headers off)
  │     • Injects X-Hermes-Session-Token from 0600 agentguard-only hermes-token.conf
  └── oauth2-proxy 7.15.6 (127.0.0.1:4180)
        ↔ Microsoft Entra ID OIDC (PKCE S256, nonce verified, __Host-_oauth2_proxy
          Secure/HttpOnly/SameSite=Lax, 1h expiry, MFA, required role: Agent.Owner)
  ↓ Authorized chat HTTP + WebSocket (/api/ws) ONLY (loopback 127.0.0.1:18772)
Zone 2: OpenShell segment (macOS account: agenthost)
  ├── com.secureagenthost.hermes-ingress (openshell forward service -> 127.0.0.1:18772)
  │     • Holds agenthost's own mTLS client cert; agentguard NEVER reaches 18771
  └── openshelld (127.0.0.1:18771) + Podman VM (hermes-test) + OpenShell Supervisor
  ↓
Zone 3: Sandbox (hermes-dev, UID/GID 1000:1000, NoNewPrivs, Seccomp, Landlock, lo-only)
  └── Native Hermes v1.1.1 Webapp (127.0.0.1:9120, HERMES_TUI_TOOLSETS=file,terminal,web)
        ├── 18085 → Request Checker + Model Relay (agentrelay) → 18001 Local LLM (agentmodel, Zone 1)
        └── 18086 → Controlled Web Gateway (agentrelay) → Parallel keyless search & HTTPS fetch (Zone 4)
```

## 3. Key Security Properties

1. **No disabled TLS verification:** Tailscale Serve terminates browser-trusted Let's Encrypt HTTPS (`:443`) on the private tailnet and forwards over host loopback to Nginx `127.0.0.1:9444`. We explicitly avoid `https+insecure://`.
2. **Four-account separation preserved (ADR 0012):**
   - `agentguard` (`com.secureagenthost.guard-oauth2`, `com.secureagenthost.guard-nginx`) holds Entra client credentials, `cookie.secret`, and `hermes-token.conf` (`0600`), and reaches ONLY `127.0.0.1:18772`. It cannot reach `openshelld` (`18771`), `llama-server` (`18001`), `model_relay` (`18085`), or `web_gateway` (`18086`).
   - `agenthost` (`com.secureagenthost.openshelld`, `com.secureagenthost.hermes-ingress`) holds OpenShell mTLS credentials (`0600`) and runs `openshell forward service --target-port 9120 --local 127.0.0.1:18772 hermes-dev`.
   - `agentrelay` and `agentmodel` boundaries remain completely unchanged.
3. **Browser never receives internal tokens:** `X-Hermes-Session-Token` is injected server-side by Nginx only after `oauth2-proxy` validates the Entra `Agent.Owner` cookie and CSRF checks pass. Browser cookies never cross into the sandbox.
4. **No unrestricted terminal or management API exposed:** Nginx enforces a hard `403` deny on `/api/host-terminal`, `/api/pty`, admin/config mutation endpoints, and any `socket-ticket` request other than `socket=gateway`. Inside `hermes-dev`, Hermes toolsets are pinned to `file,terminal,web` with client-surface toolsets (`desktop_ui`, `catalog`, `project`) disabled.
5. **Session revocation and emergency containment:**
   - `sudo python3 scripts/install_four_account_daemons.py revoke-sessions` atomically rotates `agentguard`'s `cookie.secret` and restarts `guard-oauth2`, invalidating all browser sessions immediately.
   - `sudo python3 scripts/install_four_account_daemons.py stop` or `python3 scripts/stop_agent.py agenthost` terminates `com.secureagenthost.hermes-ingress` and `openshelld`, cutting off browser and sandbox access immediately.

## 4. Consequences and Scope Limitations

- **Development isolation honesty:** On Apple Silicon (`mac-apple-silicon-dev`), `hermes-dev` still runs inside OpenShell's Podman driver VM (ADR 0014), not Linux KVM MicroVMs, and local inference uses `llama-server` on pre-M3 hardware rather than Splash (ADR 0015).
- **Local loopback assumption:** `127.0.0.1:18772` is reachable only on host loopback and requires `X-Hermes-Session-Token` (`401` without it) and `Host: 127.0.0.1:9120` (`403` otherwise); `agenthost` and `agentguard` remain isolated from personal accounts and each other's filesystems (`0700`).
- **Verification:** Covered by `tests/test_four_account_daemons.py` (unit) and `T35`, `T36`, `T37` in `scripts/owner_acceptance_test.py` (live Tailscale Serve, Guard HTTPS/Entra/CSRF/route-blocks, and OpenShell Hermes ingress), plus consolidated iPhone Safari owner acceptance.
