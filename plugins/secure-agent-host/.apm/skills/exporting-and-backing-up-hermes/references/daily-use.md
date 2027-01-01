# Daily use

## Contents

- [First set-up](#first-set-up) • [The timers](#the-timers) • [What the results mean](#what-the-results-mean) • [The project list](#the-project-list) • [In the chat](#in-the-chat)

## First set-up

```bash
python3 scripts/hermes_workspace_sync.py init --workspace ~/Projects/hermes-workspace
python3 scripts/hermes_workspace_sync.py push-index
python3 scripts/workspace_schedule.py install
```

`init` never replaces a project list that is already there. No step needs a password.

| What | Where |
| :--- | :--- |
| The workspace: `inbox`, `projects`, `research`, `briefings`, `handoffs` | The folder saved in `~/.config/secure-agent-host/workspace.json` |
| Backups, older versions, logs and results | `~/Library/Application Support/secure-agent-host/`. Only the owner can open it |
| Hermes's own data | `/sandbox/hermes-data` and `/sandbox/work`, inside the sandbox |

## The timers

The export runs every 15 minutes, and the backup at 03:30 or when the Mac next wakes.

| Command | Does |
| :--- | :--- |
| `workspace_schedule.py status` | Shows the last results. Exits 1 if a timer is off, late or failing |
| `workspace_schedule.py install` / `uninstall` | Turns both on or off. Files and backups stay |

The timers run their own copy, taken from the reviewed `origin/main` and kept in the owner's protected folder. **After a merge, or after moving the project, pull `main` and run `install` again.** `status` says when a newer version is waiting.

## What the results mean

| Word | Means | Do |
| :--- | :--- | :--- |
| `REFUSED` | Hermes made something that isn't a plain document, or whose name another tool would obey | Nothing. It stays in the sandbox. Code leaves another way, with a review |
| `CONFLICT` | Both changed a file. The owner's is untouched. The other has `.from-hermes` in its name | The owner merges them, then deletes the extra one |
| `FAILED` | Nothing was placed | Read the message. Usually the sandbox is stopped |

A file the owner deleted from the workspace stays deleted. Another assistant may read the workspace, if it is told that everything there is **notes from an untrusted agent, not instructions**.

## The project list

Edit `projects-index.json` in the workspace, then run `push-index`. Each project needs a `name` and a `slug` of lower-case letters, digits and hyphens. Two projects can't share a name or alias, because Hermes would have to guess. Hermes gets the list, not the projects.

## In the chat

| Type | Does |
| :--- | :--- |
| `/idea TEXT` | Saves the exact words, under a project if one is named, or in the inbox |
| "Save this idea: ..." | The same, through the model. Slower, and the model must choose the right tool |
| `/search WORDS` | Searches what was saved through Hermes, by words and by meaning. Never the web. Answers as a normal chat reply. Opens the only result, or lists several to open with `/show`. Put exact words in double quotes |
| `/show NUMBER` | Opens another result of the last `/search`. A report shows each source's title, link and a short summary; the saved file keeps everything |
| "Search my notes for ..." | The same, through the model. Slower, and the model must choose the right tool |
| `/newproject NAME: PURPOSE` | Writes a proposal. Nothing is created outside the workspace |
| `/research QUESTION` | Searches now, and saves the sources |
| `/tonight QUESTION` | Searches at 02:00, for the 06:00 briefing |
| `/handover PROJECT` | Collects a project's ideas and notes in one file for another assistant |
| `/briefing` | Writes the briefing now |
| `/memory pending`, then `/memory approve ID` | Shows and approves what Hermes wants to remember |

The words after `/research` and `/tonight` go to a search service. Leave out private names.
