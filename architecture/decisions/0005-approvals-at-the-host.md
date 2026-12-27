# 0005: Approve only at the host, and give the Guard its own account

**Status**: Chosen by the owner · **Date**: 2026-12-25 · **Replaces**: part 3 of [0004](0004-guard-sessions-and-approvals.md). Parts 1 and 2 stand

## Context

A second review on 2026-12-25 found three weak points:

- The planned approval page needed a second sign-in system. Its five-minute session could approve more than one action, and oauth2-proxy has no documented setting that checks whether MFA was used.
- Nobody had decided which account runs the Guard. My own account would put the programs most likely to be attacked beside my files. The agent's account would let an escaped agent read the Guard's secrets.
- The everyday account is a standard one, so it can't use `sudo` for the emergency stop.

## Decision

1. **Approvals happen only at the host.** Nothing sent through the Guard can approve a site or a risky action.
2. **The Guard runs in its own standard Mac account**, separate from mine and the agent's. Its secrets are readable only by that account. Nginx reaches oauth2-proxy through a private socket file, not a port that every account can use.
3. **The emergency stop is run from the administrator account**, with `su`. The script prints the exact command. On the real host it runs from a copy that only root can change.

## Options not chosen

- **Approving from a phone.** Handy, but it needs the second sign-in system above.
- **A special permission (`sudoers`) for the stop command.** Quicker, but one more thing to protect.

## Consequences

- Away from home I can't approve anything. The request waits.
- One more account to set up and update. Nothing here is built yet, apart from the stop script's own changes.
- The Guard still needs MFA enforced by Entra, and a designed link to the gateway, before remote access is used.

Source, read 2026-12-25: oauth2-proxy [settings](https://oauth2-proxy.github.io/oauth2-proxy/configuration/overview).
