# 0004: Ending sessions, and a fresh sign-in for approvals

**Status**: Parts 1 and 2 are built and tested in the rehearsal. Part 3 was never built and is replaced by [0005](0005-approvals-at-the-host.md) · **Date**: 2026-12-25 · **Adds to**: [0003](0003-guard.md), which stands

## Context

An audit on 2026-12-25 found that the Guard didn't do three things this design promises:

- End a session early. A copied session cookie still worked after signing out.
- Check which website a request came from, and keep the session cookie and made-up identities away from the gateway.
- Ask for a fresh sign-in before an approval. No part had that job.

## Decision

1. **End all sessions at once, by changing the cookie secret and restarting oauth2-proxy.** Signing out clears only that browser's cookie. The whole session is in the cookie, so one copied session can't be ended alone. With one owner, ending all of them costs one extra sign-in.
2. **The Guard refuses requests from other websites, and passes the gateway a short fixed list of headers.** The session cookie, `Authorization` and any identity header stop at Nginx. If the gateway later needs another header, add that one by name and rerun the test.
3. **Approvals get their own address and their own oauth2-proxy**, separate from the everyday one:
   - It has its own cookie and cookie secret, so an everyday session can't open it.
   - Its sessions last five minutes, and it always asks Entra for a new sign-in (`prompt=login`) with MFA.
   - Nothing made by the agent is ever served from that address.

## Options not chosen

- **Redis, to keep sessions on the host.** It could end one session alone. It is another always-on service to protect and update, for one owner.
- **A second password inside the approval page.** We would have to write and protect our own sign-in.

## Consequences

- To end sessions from another device, the owner needs a way to do so without the lost device. Until that is built, removing the device in Tailscale is the first step, and the cookie secret is changed at the host.
- Part 3 must pass these tests before any approval works: an everyday session is refused; a session older than five minutes is refused; a sign-in without MFA is refused; a page from the agent can't reach it.
- Two addresses may need two names or two ports. Settle this when the Guard is joined to Tailscale.

Sources, read 2026-12-25: oauth2-proxy 7.15.6 [settings](https://oauth2-proxy.github.io/oauth2-proxy/configuration/overview) and [session storage](https://oauth2-proxy.github.io/oauth2-proxy/configuration/session_storage).
