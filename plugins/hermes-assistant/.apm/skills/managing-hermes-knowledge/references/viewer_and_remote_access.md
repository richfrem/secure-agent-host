# Searchable Viewer and Read-Only Server

Use either the offline HTML snapshot (`view.html`) or the read-only loopback server (`brain_web.py`) to browse and filter Research records on the host Mac. Neither mode modifies `brain.sqlite`, and neither exposes the `Personal` partition remotely.

## 1. Static Offline Snapshot (`view.html`)

Generate a fresh self-contained HTML file with live client-side search, type filters (`All`, `Ideas`, `Research Reports`), and status filters (`All`, `Draft`, `Accepted`):

```sh
cd plugins/hermes-assistant/.apm/skills/managing-hermes-knowledge
python3 scripts/knowledge.py --research page
```

Open the printed `file:///.../DigitalBrain/research/view.html` URI in your browser.
- Every untrusted string is HTML-escaped before rendering.
- The inline filter script is locked by a SHA-256 CSP hash (`default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-...'`) and makes zero network requests.
- `knowledge_schedule.py` automatically refreshes `~/DigitalBrain/research/view.html` whenever new items are auto-ingested.

## 2. Live Read-Only Loopback Server (`brain_web.py`)

For always-fresh browsing and JSON search directly against `~/DigitalBrain/research/brain.sqlite`:

```sh
cd plugins/hermes-assistant/.apm/skills/managing-hermes-knowledge
python3 scripts/brain_web.py
```

Open `http://127.0.0.1:18775/` in your browser. Press `Ctrl+C` to stop.

### Options

| Flag | Default | Purpose |
| :--- | :--- | :--- |
| `--host` | `127.0.0.1` | Bind address. Must be loopback (`127.0.0.1` or `::1`); non-loopback addresses are refused. |
| `--port` | `18775` | Local TCP port (`0` selects an ephemeral port in tests). |
| `--root` | `~/DigitalBrain` | Library root folder (only `<root>/research/brain.sqlite` is opened). |

### Endpoints

| Method & Path | Response |
| :--- | :--- |
| `GET /` | Live-rendered HTML viewer with CSP-hash-locked search, `Hybrid / Keyword / Phrase / Semantic` mode toggle, and type/status filters |
| `GET /api/search?q=<query>&mode=<hybrid\|keyword\|phrase\|semantic>&limit=<1..50>` | JSON search results (`mode`, `count`, `query`, `results`, plus `word_matches` and `word_matches_partial`, which say what Hybrid would show when a semantic search finds nothing); `400` on invalid mode |
| `GET /api/item/<id>` | Full JSON record with provenance, links, aliases, and decision history (`404` if missing or rejected) |
| `GET /healthz` | `{"ok": true, "partition": "research"}` |

### Security Invariants

- **Loopback only:** `brain_web.py` refuses any non-loopback bind address.
- **Read-only SQLite:** Opens `research/brain.sqlite` with SQLite URI `mode=ro` after verifying partition identity is `research`.
- **Research only:** Never opens or serves `personal/brain.sqlite`.
- **No mutations:** Only `GET` and `HEAD` are allowed; `POST`, `PUT`, `DELETE`, and `PATCH` return `405 Method Not Allowed`.
- **Strict headers:** Sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store`.

## 3. Owner-Only Remote Access from a Phone (ADR 0024)

To view and search `~/DigitalBrain/research/brain.sqlite` from a phone without ever exposing it to Hermes (Zone 3):

1. Keep `brain_web.py` bound strictly to `127.0.0.1:18775` on the host Mac.
2. Never add `127.0.0.1:18775` to any OpenShell egress rule or sandbox configuration.
3. Proxy it **only** through the existing Guard (`agentguard` Nginx + `oauth2-proxy` with Entra MFA and `Agent.Owner` role) over private Tailscale Serve (Funnel OFF), as specified in `architecture/decisions/0024-owner-remote-digital-brain-viewer.md`.
4. Keep `Personal` strictly local Terminal-only.
