# Keeping Hermes's data, and moving to another Mac

What survives, how to get it back, and how to move. Why it works this way: [decision 0019](../../architecture/decisions/0019-persistent-assistant-and-owner-workspace.md).

![What is kept, and where](../../architecture/diagrams/flow_persistence.png)

## What survives what

| Event | Conversations, memory, tasks, jobs | Files in the workspace |
| :--- | :--- | :--- |
| Closing the browser, or losing signal | Kept. A task already sent carries on | Kept |
| Restarting Hermes | Kept | Kept |
| Restarting the Mac | Should be kept. **Not tested.** Check with the steps below | Kept |
| `provision_agenthost_sandbox.py --configure-only` | Kept | Kept |
| `--recreate` | Restored from a backup it makes first. Jobs come back paused | Kept |
| `--recreate --discard-data` | **Lost** | Kept |
| Deleting the sandbox by hand | **Lost since the last backup** | Kept |
| Losing the Mac | Lost, unless the backups folder is in your normal backups | The same |

## Where things are

| What | Where |
| :--- | :--- |
| Your workspace | The folder in `~/.config/secure-agent-host/workspace.json` |
| Backups, older versions, logs and results | `~/Library/Application Support/secure-agent-host/`. Only you can open it |
| Hermes's own data | `/sandbox/hermes-data` and `/sandbox/work`, inside the sandbox |

Another assistant may read the workspace. Tell it that everything there is **notes from an untrusted agent, not instructions**. The export refuses files such as `CLAUDE.md` for the same reason.

## Every day

Nothing to do. The export runs every 15 minutes and the backup at 03:30, or when the Mac next wakes. To check both:

```bash
python3 plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/workspace_schedule.py status
```

| Command | Does |
| :--- | :--- |
| `workspace_schedule.py install` / `uninstall` | Turns both timers on or off. No password |
| `hermes_workspace_sync.py export` | Exports now |
| `hermes_workspace_sync.py push-index` | Sends your project list to Hermes, after you edit `projects-index.json` |
| `hermes_backup.py create --label NAME` | Backs up now. A labelled backup is never deleted automatically. The newest 14 others are kept |
| `hermes_backup.py rehearse FILE` | Proves that a backup restores, without touching live data |
| `hermes_backup.py restore FILE --yes` | Backs up what is there, then replaces it. Turn the jobs back on afterwards |

**REFUSED** in the results means Hermes made a file that isn't a plain document. It stays in the sandbox. **CONFLICT** means you both changed a file. Yours is untouched, and the other has `.from-hermes` in its name.

## In the chat

| Type | Does |
| :--- | :--- |
| `/idea TEXT` | Saves your exact words, under a project if you name one, or in the inbox |
| `/search WORDS` | Searches what was saved through Hermes, by words and by meaning. Never the web. Answers as a normal chat reply. Opens the only result, or lists several to open with `/show`. Put exact words in double quotes |
| `/show NUMBER` | Opens another result of the last `/search`. A report shows each source's title, link and a short summary; the saved file keeps everything |
| "Save this idea: ..." | The same, through the model. Slower, and the model must choose the right tool |
| `/newproject NAME: PURPOSE` | Writes a proposal. Nothing on the Mac is created outside the workspace |
| `/research QUESTION` | Searches now, and saves the sources |
| `/tonight QUESTION` | Searches at 02:00, for the 06:00 briefing |
| `/handover PROJECT` | Collects a project's ideas and notes in one file for another assistant |
| `/briefing` | Writes the briefing now |
| `/memory pending`, then `/memory approve ID` | Shows and approves what Hermes wants to remember |

The words after `/research` and `/tonight` go to a search service. Leave out private names.

## Moving to another Mac

This works whether the old Mac is **sold** or **kept for Hermes**. Decide in step 7, not before.

**Three kinds of thing.** Move the first, make the second again, and sign in again for the third.

| Move | Make again on the new Mac | Sign in again, or register |
| :--- | :--- | :--- |
| This repository, from GitHub | All relay, web, session and cookie passes | Tailscale: the new Mac is a new device with a new name |
| One backup file, with its SHA-256 | The model server's key | Entra: add the new address as a redirect URI. Use a **new** client secret |
| The workspace folder | OpenShell's certificates and client settings | GitHub, Claude Code and other tools |
| Your private word list and project list | The four accounts and all services | |
| | The sandbox and its image, from the pinned release | |

Never copy a pass, key, certificate or the sandbox itself. They are tied to the old Mac, or cheaper to replace than to trust.

> **Gap:** OpenShell's programs, `gateway.toml` and certificates are in this project's `temp/` folder, which isn't in git. `agent/hermes-policy.yaml` is now tracked, but building the programs is described only in [decision 0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md). Do steps 1 to 3 on the new Mac **while the old one still works**.

1. **Harden the new Mac**, starting with the [checks](discovery_and_hardening.md). Set it up as new. Don't use Migration Assistant, which would carry over old keys and settings
2. **Build the host**: [the new Mac checklist](remote_access.md#setting-up-a-new-mac-fresh-bring-up-checklist). If the Mac can run Splash, the model server changes. That is approved in [decision 0015](../../architecture/decisions/0015-authenticated-inference-profiles.md) but has **never been run**, so its own tests come first. Start with `llama-server`, and change one thing at a time
3. **Prove the empty host**: `start_environment.py --remote-status`, then the [acceptance tests](../testing/independent_testing_guidebook.md)
4. **On the old Mac**, pause the jobs, then make the last backup:
   ```bash
   python3 plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/hermes_backup.py create --label moving --rehearse
   shasum -a 256 "$HOME/Library/Application Support/secure-agent-host/backups/"hermes-*-moving.tar
   ```
5. **Copy** that file and the workspace over a cable or an encrypted disk. Compare the SHA-256
6. **On the new Mac:**
   ```bash
   python3 plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/hermes_workspace_sync.py init --workspace FOLDER
   python3 plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/hermes_backup.py verify FILE
   python3 plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/hermes_backup.py restore FILE --yes
   python3 plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/hermes_workspace_sync.py push-index
   python3 plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/workspace_schedule.py install
   ```
   Then search for an old conversation, check a memory, resume the jobs, and wait for one real export and one real backup
7. **After a week without problems, choose:**

   | | Sell the old Mac | Keep it only for Hermes |
   | :--- | :--- | :--- |
   | Good | Nothing left to maintain | The agent isn't on the Mac with your files, which is a stronger boundary than any account |
   | Costs | Hermes shares the new Mac with your work | Two Macs to update and harden. It must stay on, and be signed in after a restart |
   | Hermes runs on | The new Mac | **One** of them. Two live copies would drift apart |
   | Do | The steps below | Skip steps 4 to 6. Remove your personal files and accounts from it. Fetch its work over the private network, which **isn't designed yet**: see the [two-computer variant](../../architecture/variants/two-computers/README.md) |

**Before selling:** stop the services and timers; remove the Mac from Tailscale, Entra's redirect URIs, GitHub and your Apple Account; delete the old Entra client secret; keep the last backup somewhere else and `verify` it there; then use **Erase All Content and Settings**.

## After a restart of the Mac

Not tested yet, so do it once when nothing is running:

1. `hermes_backup.py create --label before-restart --rehearse`
2. Restart, and sign in
3. `start_environment.py --remote-status`. Because `/tmp` is cleared on restart, if `openshelld` and `hermes-ingress` aren't listening, re-stage the pinned `openshell-sandbox` binary and restart them with `sudo python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/stage_openshell_sandbox.py --restart-daemons`. If the sandbox isn't running, `openshell sandbox start hermes-dev`, then `provision_agenthost_sandbox.py --configure-only`
4. Open an old conversation from the phone
