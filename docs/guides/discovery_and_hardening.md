# Discovery and Hardening

**Status**: In progress · **Date**: 2026-12-23

Stage 0 of the [plan](../planning/plan.md) has two steps. **First find out what is really there, then fix it.** Repeat discovery after fixing, because a fix only counts once the check passes.

| Covers | Discovery | Hardening guide |
| :--- | :--- | :--- |
| Each Mac | Checks below | [Host hardening](../../architecture/host_hardening.md) |
| Home routers | `reviewing-home-routers` skill | [Router steps](remote_access.md#part-1-routers-do-this-now) |
| Smart devices | `~/Projects/hobby-projects/device-security-scan` | That project |

This page is the method. The results stay on my Mac, in `device-security-scan`.

## Step 1: Discovery

Read-only. Change nothing in this step.

### Mac checks

The quick way is the `hardening-mac-hosts` skill's [check_mac.sh](../../plugins/secure-agent-host/.apm/skills/hardening-mac-hosts/scripts/check_mac.sh). It is read-only, runs most of the checks below plus a few more, and lists what to check by hand. Keep it in step with this list.

```bash
fdesetup status; csrutil status; spctl --status
/usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate
/usr/libexec/ApplicationFirewall/socketfilterfw --getstealthmode
sysadminctl -screenLock status
id -Gn | tr ' ' '\n' | grep -x admin      # prints "admin" if this account is one
stat -f '%Sp' ~                           # want drwx------
nc -z 127.0.0.1 22 && echo "SSH is on"
lsof -nP -iTCP -sTCP:LISTEN               # "*:" means reachable from the network
ls ~/.git-credentials                     # want "No such file"
tmutil latestbackup
```

Also check that:

- SSH keys have a passphrase, and `~/.ssh/authorized_keys` holds nothing unexpected
- the firewall doesn't let general script tools (`node`, `python`, `ruby`) accept connections unless needed
- no browser is running with remote debugging on
- AirPlay Receiver, if used, allows the current user only

And by hand: app permissions, login items, Find My, the backup, and two-factor sign-in on email and the Apple Account.

### Record the results

**Results never go in this repository.** A list of weaknesses helps an attacker, and GitHub keeps old versions even after a file is deleted. Record them in `~/Projects/hobby-projects/device-security-scan/devices/`, which is local only:

| File | For |
| :--- | :--- |
| One file per Mac | Its results and ordered fixes |
| One file per router | Its checklist and results |
| `home-network-routers.md` | Summary of the routers, and the order to fix them |

Mark each check as passed, failed or not checked. Never guess.

## Step 2: Harden

One change at a time, following the order in the results files. Each needs my approval. Check that things still work, then tick it there.

General order:

1. [ ] **Working backup first**, in case a change goes wrong
2. [ ] Ways in from outside: remote login, open ports, router settings
3. [ ] Stored passwords and keys: move to Keychain, add passphrases, replace old ones
4. [ ] Updates: macOS, router firmware, other software
5. [ ] Privacy between accounts: home folder mode `700`
6. [ ] Separate admin account, tested, before making the daily one standard. Do this last, because it is the easiest to get locked out by

### Move any keys from shell startup files to Keychain

Use the `managing-keychain-secrets` skill (installed globally from `agent-plugins-skills`, `dev-utils` plugin). Programs keep reading the same variables, so their code doesn't change. I run the commands that touch real keys, not the agent.

1. [ ] `selftest`, then `list`: shows key names and where each one is, never values
2. [ ] `move NAME` for one key. It copies the key to Keychain, replaces the line, tests it, and undoes the change if the test fails
3. [ ] Open a new Terminal window and test the program that uses the key. If it breaks, use `restore NAME`
4. [ ] Repeat for each key. Leave keys that can spend money until last
5. [ ] `list` again: every key should say `KEYCHAIN`
6. [ ] Replace the old keys at each service, because old copies may be in backups and logs. Then use `update NAME`, which changes Keychain only

The list of keys and the exact command for each is in `keychain-todo.md`, in the results folder above, not here.

Windows and WSL: the skill has the same commands (`keychain-secrets.ps1` for PowerShell, the Python script inside WSL). They are tested on this Mac but not yet on a Windows PC, so run `selftest` there first and stop if it fails.

### A new Mac

Don't copy an old Mac's settings or keys across. Set it up clean, using the [hardening order](../../architecture/host_hardening.md#1-set-up-the-mac-in-this-order), with new keys. Then run the discovery checks on it.

## Done when

- [ ] Every failed or unchecked item in the results files is fixed, or has a reason for accepting it
- [ ] The checks were run again after the changes
- [ ] Every Mac passes the same checks
