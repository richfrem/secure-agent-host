# Remote Access and Home Routers

**Status**: Verified live on iPhone Safari (ADR 0018) · **Date**: 2026-12-28

How I reach the Mac from outside while everyone else stays blocked, and what to change on the home routers.

## The short answer

**Don't open any ports on any router.** The Mac and my phone each make an outgoing connection to a private network (Tailscale), and meet there. Strangers have nothing to connect to.

```text
My phone ──> private network ──> Guard on the Mac (passkey) ──> agent
Internet ──> home router ──> blocked, no open ports
```

There are two locks. The private network checks the **device**, and the Guard checks that it is **me**. Neither is enough alone.

## Part 1: Routers (do this now)

This is worth doing even without remote access. It applies to every router in the home, including one supplied by the internet provider. Menu names vary by model and firmware.

My own routers, network layout, checklists and results are in the local project `~/Projects/hobby-projects/device-security-scan`, starting with `devices/network-for-agent-host.md`. **Keep them there, not here.** The `reviewing-home-routers` skill knows how to open and read them.

- [ ] Record the model and firmware version. If the maker no longer updates it, replace it
- [ ] Install the latest firmware and turn on automatic updates if offered
- [ ] Set a new, unique admin password
- [ ] Delete every port forwarding, port trigger and DMZ entry I can't explain
- [ ] Turn off UPnP, and NAT-PMP if listed. Some games and consoles may need it, so test them afterwards
- [ ] Turn off administration from the internet, and any cloud access, SSH, Telnet, dynamic DNS or VPN server I don't use
- [ ] **Check that incoming IPv6 is blocked.** Devices can have public IPv6 addresses, so having no port forwarding doesn't protect them by itself. The router's IPv6 firewall must be on
- [ ] Use WPA3, or WPA2 with a long password. Turn off WPS
- [ ] Put smart devices and visitors on a guest network, without access to the main one
- [ ] If anything looks wrong: update the firmware, factory reset, and set it up by hand. Don't restore an old settings file. If doubt remains, replace it

## Part 2: Remote access (after stage 2 of the plan)

**Rehearsed so far:** Tailscale let my phone reach one port and no other. The Guard let in only the owner's role, with a made-up sign-in service. The Guard let in my real Entra account and refused my administrator account, which has no role. MFA works by approving on a phone, but free Entra didn't ask for it at the Guard. **Not yet:** MFA at every sign-in, a passkey, or the three joined together. See the [rehearsal guide](../rehearsal/rehearsal_guide.md).

Not before the envelope passes its tests. See the [build order](../../architecture/design.md#3-build-order).

### Settle first

- [x] **What is it for?** Using the agent, and chatting with the local model directly, from my other devices ([decision 0011](../../architecture/decisions/0011-two-ways-to-the-model.md)). Approvals happen only at the host ([decision 0005](../../architecture/decisions/0005-approvals-at-the-host.md))
- [x] **Through what page?** Native Hermes `v1.1.1` Webapp (`127.0.0.1:9120` inside `hermes-dev`), tunneled through `agenthost`'s `openshell forward service` (`127.0.0.1:18772`) behind `agentguard` Nginx + `oauth2-proxy` + Entra MFA (`Agent.Owner`). Nginx explicitly denies `/api/host-terminal`, `/api/pty`, and admin mutation routes (`403`) — see [decision 0018](../../architecture/decisions/0018-remote-hermes-browser-access.md)
- [ ] **MFA.** The sign-in at the Guard must need more than a password. Use a passkey (Face ID or a security key), because a fake site can trick me into typing a 6-digit code. Microsoft Authenticator can hold a passkey for an Entra ID account. If I use that, it must be a personal Entra setup, never my work account. Free Entra doesn't ask every time, so before the real build choose Conditional Access (paid, can insist on a passkey) or per-user MFA (free, can't)
- [ ] **No way around MFA.** MFA is for people. The agent can't type a code each time it calls the local model, so that link uses a key. The model must not be reachable any other way from outside
- [ ] **Open sessions.** Decide how long a sign-in lasts. Ending every session at the host is settled in [decision 0004](../../architecture/decisions/0004-guard-sessions-and-approvals.md); doing it from another device isn't built. A stolen phone that is already signed in doesn't need to reset anything
- [ ] **A stolen phone.** If one account can reset both the private network and the Guard sign-in, a thief with the phone and its passcode gets through both locks. Use different accounts, with a hardware security key on at least one. Turn on the iPhone's Stolen Device Protection, use a strong passcode, and ask the carrier for a number-transfer PIN
- [ ] **Tailnet Lock.** Consider it, so a new device must be signed by one I already have
- [ ] **Routers ready**: every router still gets security updates, or has been replaced, and the checklists in `device-security-scan` are finished
- [ ] **Other VPNs.** A commercial VPN was [reported](https://github.com/tailscale/tailscale/issues/21248) to block Tailscale connections when both run on one Mac. That issue was closed as completed on 2026-09-16, so test the two together with current versions
- [ ] **Work VPN.** It may conflict too. Test it, and check that my employer allows both on one computer
- [ ] **Accounts.** The Guard gets its own Mac account, `agentguard` ([decision 0012](../../architecture/decisions/0012-four-accounts.md)). Tailscale's Mac app needs someone signed in. Which account runs it?
- [ ] Does the Guard work with the agent's interface?

### Set up

1. [ ] Create the Tailscale account using a sign-in protected by a passkey
2. [ ] Turn on **device approval**, so a new device can't join until I approve it
3. [ ] Install Tailscale's **Standalone** Mac app, and the phone app. Add only my own devices
4. [ ] Give the Mac a tag, such as `tag:agent-host`
5. [ ] **Replace the starter access policy.** By default, every device can reach every other one. Allow only my account to reach the Guard's port:
   ```json
   {
     "tagOwners": { "tag:agent-host": ["autogroup:admin"] },
     "ssh": [],
     "grants": [
       { "src": ["MY-ACCOUNT"], "dst": ["tag:agent-host"], "ip": ["tcp:443"] }
     ]
   }
   ```
   Check it against the [current syntax](https://tailscale.com/docs/reference/syntax/policy-file). No rule lets the Mac start connections to my other devices, on purpose
6. [ ] Install the Guard with passkey sign-in, reachable only through the private network
7. [ ] Never turn on **Funnel**. It publishes to the public internet
8. [ ] Don't make the Mac an exit node or subnet router. That would open a path to the home network

### Persistent Tailscale Serve & Guard Cutover (ADR 0018)

1. **Microsoft Entra ID:** In your app registration (**Authentication → Web → Redirect URIs**), add:
   `https://<host>.ts.net/oauth2/callback` (using your host's private Tailscale MagicDNS hostname). Keep Tailscale on a **separate identity provider/account** from Entra so a single account compromise cannot defeat both locks.
2. **Tailscale Admin Console (one-time per tailnet):**
   - Sign in at `https://login.tailscale.com/admin/dns` with your Tailscale account (or follow the link printed by `tailscale serve` on first run).
   - Enable **HTTPS certificates** for private Tailscale Serve.
   - **IMPORTANT:** Tailscale's setup screen pre-checks **Tailscale Funnel (optional)** by default — **uncheck Tailscale Funnel** before clicking **Enable HTTPS** so nothing is ever published to the public internet.
3. **Install and start all 7 four-account LaunchDaemons** (includes `com.secureagenthost.hermes-ingress` on `127.0.0.1:18772` and hardened `agentguard` Nginx on `127.0.0.1:9444` / `9443` with `absolute_redirect off` so redirects never leak internal loopback ports):
   ```bash
   sudo python3 scripts/install_four_account_daemons.py install --site <host>.ts.net
   sudo python3 scripts/install_four_account_daemons.py stop
   sudo python3 scripts/install_four_account_daemons.py start
   sudo python3 scripts/provision_agenthost_sandbox.py --configure-only
   ```
4. **Persist private Tailscale Serve** (valid browser-trusted Let's Encrypt HTTPS on port `443`, Funnel strictly **OFF**, never `https+insecure://`):
   ```bash
   tailscale serve --bg http://127.0.0.1:9444
   tailscale serve status
   ```
   Confirm `tailscale serve status` prints `(tailnet only)` and `|-- / proxy http://127.0.0.1:9444` (never `Funnel on`). The first HTTPS request after enabling certificates may take ~10–15 seconds while Let's Encrypt provisions the certificate.
5. **Verify automated acceptance gates (`T32`, `T34`–`T37`):**
   ```bash
   python3 scripts/install_four_account_daemons.py status
   python3 scripts/owner_acceptance_test.py --non-interactive --profile mac-apple-silicon-dev \
     --expected-sha256 "<APPROVED_SHA256>" --test T32 --test T34 --test T35 --test T36 --test T37
   ```
6. **Revoke all active browser sessions immediately** at any time (rotates `agentguard` `cookie.secret` and restarts `guard-oauth2`):
   ```bash
   sudo python3 scripts/install_four_account_daemons.py revoke-sessions
   ```

### Daily Operations (Start, Phone Access, Workspace Sync, Stop, Revoke)

All 7 four-account LaunchDaemons (`agentmodel`, `agentrelay`, `agentguard`, `agenthost`) have `RunAtLoad = true` and auto-start after a Mac reboot once FileVault is unlocked.

#### Start & verify for phone access
1. **Check that all 7 daemons and Tailscale Serve are running:**
   ```bash
   cd ~/Projects/hobby-projects/secure-agent-host
   python3 scripts/start_environment.py --remote-status
   ```
2. **Only if LaunchDaemons shows `FAIL` (e.g. after you previously ran `stop`):**
   ```bash
   sudo python3 scripts/install_four_account_daemons.py start
   ```
3. **Only if Tailscale Serve shows `FAIL` (e.g. if you turned Serve off):**
   ```bash
   tailscale serve --bg http://127.0.0.1:9444
   ```
4. **On your phone:** Turn **Tailscale** on, open Safari, and open the `https://<host>.ts.net/` URL printed by step 1.

#### Workspace sync, export, and backup (owner-initiated)
```bash
cd ~/Projects/hobby-projects/secure-agent-host
# Push your curated projects-index.json + capture_idea.py into Hermes:
python3 scripts/hermes_workspace_sync.py push-index

# Export Hermes inbox/projects/briefings/handoffs to your workspace (Unicode-scanned):
python3 scripts/hermes_workspace_sync.py export

# Create a consistent SQLite + workspace backup snapshot in <workspace>/backups/:
python3 scripts/hermes_workspace_sync.py backup
```

#### Stop & emergency session revocation
```bash
cd ~/Projects/hobby-projects/secure-agent-host
# Stop all 7 daemons (cuts off browser, sandbox, and model immediately):
sudo python3 scripts/install_four_account_daemons.py stop

# Revoke all active browser sessions immediately (rotates cookie.secret & restarts oauth2-proxy):
sudo python3 scripts/install_four_account_daemons.py revoke-sessions
```

### Setting Up a New Mac (Fresh Bring-Up Checklist)

Use these exact steps on a fresh Mac after cloning this repo (never copy `cookie.secret`, `webapp-session.key`, or old keys from a previous Mac — let the installer generate fresh 256-bit keys):

1. **Prerequisites (Stage 0):**
   - Complete [discovery and hardening](discovery_and_hardening.md) on the new Mac.
   - Create the 4 non-admin macOS accounts (`agentmodel`, `agentrelay`, `agentguard`, `agenthost`) with `0700` home directories.
   - Install Homebrew packages (`nginx`, `podman`, `python3`, and `llama-server` — or Splash on M3+ per [ADR 0015](../../architecture/decisions/0015-authenticated-inference-profiles.md)).
   - Install Tailscale (Standalone Mac app) signed in with your **separate Tailscale account** (distinct from Microsoft Entra) and confirm `tailscale status --json` reports your new MagicDNS hostname `<new-host>.ts.net`.
   - Place Entra Guard config (`~/.config/secure-agent-host/guard.json` and `guard-client-secret`), pinned `oauth2-proxy` archive, model weights, and built `openshelld` + `openshell` binaries in place.
2. **Microsoft Entra ID:** In your app registration (**Authentication → Web → Redirect URIs**), add:
   `https://<new-host>.ts.net/oauth2/callback`.
3. **Tailscale Admin Console (if new tailnet):** Enable **HTTPS certificates** and **uncheck Tailscale Funnel (optional)** before clicking **Enable HTTPS**.
4. **Install all 7 LaunchDaemons & provision `hermes-dev`:**
   ```bash
   sudo python3 scripts/install_four_account_daemons.py install --site <new-host>.ts.net
   sudo python3 scripts/install_four_account_daemons.py start
   sudo python3 scripts/provision_agenthost_sandbox.py
   sudo launchctl kickstart -k system/com.secureagenthost.guard-nginx
   ```
   *(The installer writes `https://<new-host>.ts.net` to `agenthost`'s `0600` `webapp-public-url.txt`, and `provision_agenthost_sandbox.py` configures Hermes `v1.1.1`'s native `webapp.public_url` + `SessionTokenProvider` with zero Nginx JS rewriting.)*
5. **Enable private Tailscale Serve (Funnel OFF):**
   ```bash
   tailscale serve --bg http://127.0.0.1:9444
   tailscale serve status
   ```
   Confirm `(tailnet only)` and `|-- / proxy http://127.0.0.1:9444` (never `Funnel on`).
6. **Verify end-to-end:**
   ```bash
   python3 scripts/start_environment.py --remote-status
   python3 scripts/owner_acceptance_test.py --non-interactive --profile mac-apple-silicon-dev \
     --expected-sha256 "<APPROVED_SHA256>" --test T32 --test T34 --test T35 --test T36 --test T37
   ```
   Then open `https://<new-host>.ts.net/` on iPhone Safari over Tailscale, complete Entra MFA, and test local inference + `web_search` + `web_fetch`.

### Keep the Mac reachable

- Plugged in and not sleeping. The screen should still lock.
- After a restart, FileVault keeps the Mac locked until someone signs in, so expect to need to be there. Don't turn off FileVault or enable automatic login to avoid this.
- A tagged device's Tailscale key doesn't normally expire. My phone's does, so I'll sign in again from time to time.

### Controlling the whole Mac remotely

This plan gives access to the **agent**, not the Mac's desktop or shell. Remote Login (SSH) and Screen Sharing stay off, because they would bypass the Guard. If I need one later, limit it to my account and the private network, use keys only for SSH, and record the decision.

## Tests

| From | Try | Expected |
| :--- | :--- | :--- |
| Phone on mobile data, Tailscale on | Open the Guard and sign in with the passkey | Works |
| Same phone, Tailscale off | Open the Guard | No response |
| Phone, Tailscale on | Open the Guard without signing in | Refused |
| Phone, Tailscale on | Sign in with the password only, without the second factor | Refused |
| Phone, Tailscale on | Reach the local model without going through the Guard | No response |
| Phone, signed in, then every session is ended at the host | Keep using the open page | Refused |
| Another website, open in the signed-in browser | Send a request to the Guard | Refused |
| Phone, Tailscale on | Any other port on the Mac, such as 22 or 8000 | No response |
| Another device on home Wi-Fi, not in Tailscale | Scan the Mac | No Guard, SSH or model port |
| An outside connection | Scan the home's public IPv4 address, and the Mac's public IPv6 address if it has one | No open ports |
| The Mac | Connect to my phone or another of my devices | Blocked |

If connections are slow, run `tailscale status`. "Relay" means the traffic takes a detour through Tailscale's servers, still encrypted. It works, just slower. Don't open a port to fix it.

## If a device is lost

1. Remove it in the Tailscale admin page from another device
2. End every Guard session, because a stolen one can't be ended alone: run `sudo python3 scripts/install_four_account_daemons.py revoke-sessions` on the host (rotates `agentguard`'s `cookie.secret` and restarts `oauth2-proxy`). Then remove the device's passkey
3. Mark it as lost in Find My

Sources: [Tailscale and firewalls](https://tailscale.com/docs/reference/faq/firewall-ports), [securing a tailnet](https://tailscale.com/docs/reference/best-practices/security), [Mac app variants](https://tailscale.com/docs/concepts/macos-variants).
