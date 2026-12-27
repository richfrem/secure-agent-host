# Host Hardening: Mac

**Applies to**: any Mac that hosts the agent, including one that is also an everyday computer. On another system the threats are the same but the settings differ: see [using another platform](technology_architecture.md#6-using-another-platform). How to check a Mac and the routers is in [discovery and hardening](../implementation/guides/discovery_and_hardening.md).

This protects the Mac itself, not only the agent setup. It covers two things:

1. **Everyday outside threats**, with or without an agent: network attacks, malware, phishing, theft and data loss (section 2).
2. **The agent**: something escapes a VM and reaches my files (sections 3 to 6).

The trusted controls run on the Mac, so the envelope is only as strong as the Mac.

## 1. Set up the Mac in this order

For a Mac already in use, skip steps 2 and 3.

1. **Update macOS** and turn on FileVault.
2. **Bring over data, not settings.** Prefer a clean setup and copy only the folders needed. Migration Assistant can also carry over accounts, file permissions, background services, network settings and old credentials.
3. **If Migration Assistant was used**, treat sections 2 to 4 as a clean-up list and check every item.
4. **Issue new credentials** instead of copying old key and token files. Then revoke the old ones.
5. **Apply sections 2 to 4.**
6. **Create the agent account** (section 5).
7. **Run the checks**, then install OpenShell as admin and run its gateway as the agent account *(spike: the Homebrew service normally runs as the user who installed it)*.

### Is one Mac enough?

| Option | If something escapes a VM | Verdict |
| :--- | :--- | :--- |
| Everyday Mac, my own account | It has everything I have | **Not acceptable** |
| Everyday Mac, separate standard account | It has that account, plus anything other accounts can read and any open local service | **The minimum.** Start with no sensitive data |
| A separate Mac with nothing personal on it | It has very little | **Stronger.** Use it for always-on use or sensitive work |

A separate account is a real barrier but not a complete one. Accounts share the same kernel, and services on `localhost` are reachable from every account.

An older Mac, once erased, can be that separate Mac if it has Apple silicon and still gets macOS updates. One with little memory would use cloud models only, unless it borrows a model from another computer: see the optional [two-computer variant](variants/two-computers/README.md).

## 2. Baseline for the Mac

This section applies even if no agent ever runs here.

**A firewall is only one layer.** The built-in firewall limits which apps accept incoming connections. It doesn't stop a fake installer, a phishing page, a stolen password or a thief.

| Threat | Main protection | Section |
| :--- | :--- | :--- |
| Known flaws in macOS or apps | Fast updates | 2.1 |
| Someone connecting from the network | Firewall, sharing off, few open ports | 2.2 |
| Malware and fake installers | Careful installs, standard daily account, few permissions | 2.3 |
| Phishing and account takeover | Passkeys, password manager, protected email and Apple Account | 2.4 |
| Theft or someone at the keyboard | FileVault, screen lock, Find My | 2.5 |
| Ransomware, loss or failure | Backups, one of them disconnected | 2.6 |
| An AI tool in my own account is hijacked | Its own sandbox, and approval before it acts | 2.7 |

### 2.1 System

| Control | Setting | Check |
| :--- | :--- | :--- |
| Updates | Automatic for macOS, security files and apps | System Settings, General, Software Update |
| Background Security Improvements | Install automatically; this is a separate switch | System Settings, Privacy & Security |
| System protection | SIP and Gatekeeper on | `csrutil status`, `spctl --status` |
| Daily account | Standard, with a separate admin account | `id -Gn` doesn't list `admin` |
| Other software | Update browsers, Homebrew packages and developer tools weekly; remove what I don't use | `brew outdated` |

Lockdown Mode is for people likely to be targeted by spyware. It limits some features, so it's optional here.

### 2.2 Network

| Control | Setting | Check |
| :--- | :--- | :--- |
| Firewall | On, with stealth mode | `/usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate`, then `--getstealthmode` |
| Downloaded apps | Must ask before accepting connections. By default macOS lets signed ones in | `/usr/libexec/ApplicationFirewall/socketfilterfw --getallowsigned` says DISABLED for downloaded software |
| Remote Login (SSH) | Off. If needed: keys only, named users, private network only | `nc -z 127.0.0.1 22` fails |
| Other sharing | Screen, file and AirPlay sharing off unless used | System Settings, General, Sharing |
| Open ports | Nothing unexplained listening on `*` | `lsof -nP -iTCP -sTCP:LISTEN` |
| Outgoing connections | Optional, after stage 2: an alert when a new app connects out, such as LuLu. It helps me notice things; it isn't part of the envelope | A new app triggers an alert |
| Home routers | Updated, no open ports, remote admin and UPnP off. Steps are in [remote access and home routers](../implementation/guides/remote_access.md#part-1-routers-do-this-now) | An outside scan finds no open ports |
| Public Wi-Fi | Prefer a phone hotspot. Never click through a certificate warning | Habit |

A VPN hides traffic from the local network. It doesn't stop malware or phishing.

### 2.3 Malware and unsafe software

The common Mac attack is now persuasion: a fake CAPTCHA, update or installer page tells you to paste a command, which then steals passwords, browser sessions and Keychain items. AI tools and Homebrew are common bait. macOS 26.4 and later can warn about risky pastes in Terminal, but attackers have worked around it.

- Never paste a command from an ad, CAPTCHA, pop-up or "fix this error" page.
- Go to the maker's site directly, not through a search ad. Read install scripts before running them.
- Don't override a Gatekeeper warning or type the Mac password for something I didn't start.
- Keep few browser and editor extensions. Each one can read a lot.
- Every few months, review:
  - Privacy & Security: Full Disk Access, Accessibility, Screen Recording, Input Monitoring
  - General, Login Items & Extensions: anything unfamiliar that starts by itself
- Optional: BlockBlock warns when something installs itself to run at startup, and KnockKnock lists what already does. Both are free tools from Objective-See.

### 2.4 Accounts and passwords

Protect email and the Apple Account first, because they can reset everything else.

- Password manager with a unique password per site. Passkeys wherever offered.
- Two-factor sign-in on everything important. Prefer passkeys or security keys to text messages.
- Advanced Data Protection for iCloud, after setting up a recovery contact or key. Apple can't recover the data if I lose access.
- Recovery codes kept offline, not only on this Mac.
- SSH keys have a passphrase. Git sign-in uses Keychain, not a plain `~/.git-credentials` file.
- Review signed-in devices and connected apps twice a year.

### 2.5 Theft and physical access

| Control | Setting | Check |
| :--- | :--- | :--- |
| Disk encryption | FileVault on, with the recovery key also stored away from this Mac | `fdesetup status` |
| Screen lock | Immediate, strong password | `sysadminctl -screenLock status` |
| Find My Mac | On, so it can be locked or erased remotely | System Settings, Apple Account, iCloud |
| Accessories | Ask for new accessories, or ask every time | System Settings, Privacy & Security |

### 2.6 Backups

- One encrypted Time Machine backup.
- A second copy that is normally disconnected or offsite, so malware can't reach it.
- Restore a file from each twice a year. An untested backup doesn't count.

### 2.7 AI tools outside the envelope

Coding agents and assistants that run in my own account can read my files and act as me. They read web pages and repositories, so they can be hijacked like any other agent. The envelope doesn't protect against them.

- Keep each tool's own sandbox on and its approval prompts enabled. Don't use modes that skip permissions.
- Don't point one at an unfamiliar repository or website. That is work for the envelope.
- Keep keys out of plain files. Keychain helps, but a tool running as me may still be able to ask for them.
- Don't let these tools read raw logs or output from a real agent's VM. A hijacked agent could write instructions there. Read them myself, or pass on only times, sites and decisions.
- Don't let these tools run `openshell` commands that approve rules or change policy. Running those from a separate account is better, if it proves workable *(spike)*.

Sources: [Apple firewall guide](https://support.apple.com/guide/mac-help/change-firewall-settings-on-mac-mh11783/mac), [Apple accessory settings](https://support.apple.com/en-us/102282), [Advanced Data Protection](https://support.apple.com/en-us/108756), [macOS 27 settings walkthrough](https://coreydaley.dev/guides/apple-security/mac/), [fake-installer attacks](https://techcommunity.microsoft.com/blog/microsoft-defender-experts/hunting-infostealers---macos-threats/4494435). For a deeper checklist, see the [macOS Security Compliance Project](https://github.com/usnistgov/macos_security).

## 3. Keep my files private from other accounts

New macOS accounts join the `staff` group, so group-readable files are readable by the agent's account too.

- Home folder is mode `700`.
- Credential files are mode `600`, preferably in Keychain or a password manager instead.
- Nothing sensitive in `/Users/Shared` or `/tmp`.

Check, signed in as the agent account: listing my home folder must fail.

## 4. Close local services

- Databases and developer servers need a password, or are stopped when not in use.
- Nothing listens on all interfaces unless it must.
- A local model server (**Splash** on Apple M3+ Macs, or **`llama-server`** on earlier Apple Silicon/Linux hosts per [0015](decisions/0015-authenticated-inference-profiles.md)) is reachable from every account on `localhost` if left unauthenticated. Always require an API key (`SPLASH_API_KEY` or `LLAMA_API_KEY`) delivered via pipe/private environment (never CLI args), and let it listen only inside the host (`127.0.0.1` or a restricted Unix domain socket). Plain Ollama is not approved. Only the request checker gets the key.
- Don't keep the model server's conversation cache across restarts (in Splash, `--persistent-cache` stays off; in `llama-server`, run offline with `--no-webui`), and cap its memory so the VMs have room.
- No browser remote debugging on a profile that is signed in to anything.

Check: `lsof -nP -iTCP -sTCP:LISTEN` shows nothing unexpected, and a model request without the key is refused.

## 5. The agent account

The agent's VMs, the Guard, the request checker and the local model each get their own account ([0012](decisions/0012-four-accounts.md)). These rules apply to all four:

- Standard account, never admin, with its own password.
- Not signed in to iCloud. No personal browser, SSH keys or Keychain items.
- Holds only the keys its own part needs, made for this use, with spending limits, that can be revoked.
- No Full Disk Access, Accessibility or Screen Recording permission.
- No host folders shared into any VM.

## 6. Reaching the Mac remotely

Setup steps and tests: [remote access](../implementation/guides/remote_access.md).

- Private network only. No router port forwarding.
- Access rules allow my devices to reach the Guard, and nothing else on the Mac.
- The Mac's own outbound access through that network is limited too, so a compromised Mac can't reach my other devices.


## 7. If something goes wrong

### The agent may have escaped

1. Stop the sandboxes, then disconnect the network.
2. Revoke the agent's keys from another device.
3. Keep the logs, then delete the agent account or erase the Mac if the escape went further.
4. If it is also an everyday Mac, change personal credentials too.
5. Rebuild from a clean install, the pinned versions and the policy in git, with new keys. Don't restore the old account or its settings. Run every test again before using it.

### The Mac may have malware

1. Disconnect it from the network. Don't sign in to anything on it.
2. From another device, change the email and Apple Account passwords first, then the rest. Sign out all sessions, because stolen sessions can work without a password.
3. Revoke SSH keys, access tokens and API keys. Call the bank if financial details were exposed.
4. Erase the Mac and reinstall macOS. Restore files only, not apps or settings, from a backup made before the problem.

### The Mac is lost or stolen

Mark it as lost in Find My, change the Apple Account password, and revoke its keys and sessions. Erase it remotely if it won't be recovered.

## Release rule

The checks in sections 2 to 5 pass before the agent first runs.
