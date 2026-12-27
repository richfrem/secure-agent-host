# 0003: Use Nginx with oauth2-proxy as the Guard

**Status**: Chosen by the owner. Its first test passed on 2026-12-25 · **Date**: 2026-12-24

## Context

The private network checks the device. The Guard must check the person: signed in, with MFA and the owner role. Pomerium was proposed, with Nginx and oauth2-proxy as the fallback. The owner was shown both.

## Options compared

Read on 2026-12-24. A higher advisory count can also mean more people looking.

| | Nginx + oauth2-proxy | Pomerium |
| :--- | :--- | :--- |
| Cost | Free, open source (BSD, MIT) | Free, open source (Apache 2.0) |
| For | Long history, very wide use, F5 behind Nginx, many guides. Needs one web name | One program. Made for this job. Refuses everyone unless a rule lets them in |
| Against | Two programs to connect and update. A missed line can leave a page open | Small company, less history. No published independent audit found. Normally needs two web names |
| Advisories in 2026 | oauth2-proxy: 4 critical, 1 high. Nginx: 43 of mixed severity | 2 high |

## Decision

Use **Nginx with oauth2-proxy**. Pomerium is the fallback. The assistant recommended Pomerium; the owner preferred the longer history and wider support.

## Rules that come with it

1. The sign-in check is set for the whole server, so a new page is closed unless it is opened on purpose.
2. Never use oauth2-proxy's settings for skipping sign-in, trusting addresses or recognising health checks. Most of the critical bypasses were there.
3. Nginx overwrites every forwarded header, and oauth2-proxy trusts only Nginx.
4. Both listen only on the host itself.
5. Update both promptly. Rerun the Guard test after every update or settings change.

## Consequences

- The role check treats the token's `roles` as groups. This worked with a made-up sign-in service, and must be repeated with Entra.
- oauth2-proxy needs a client secret from Entra for the real Guard. It is a real key: keep it out of the repository and the VM.

Sources: [oauth2-proxy advisories](https://github.com/oauth2-proxy/oauth2-proxy/security/advisories), [Nginx advisories](https://nginx.org/en/security_advisories.html), [oauth2-proxy with Nginx](https://oauth2-proxy.github.io/oauth2-proxy/configuration/integrations/nginx), [Pomerium advisories](https://github.com/pomerium/pomerium/security/advisories).
