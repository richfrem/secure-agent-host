# 0019: Persistent assistant, owner workspace and backups

**Status:** Proposed. Waiting for the owner's yes. "No other database" in the sandbox would be replaced by [0027](0027-save-and-embed-in-one-step.md)  
**Date:** 2026-12-28  
**Replaces parts of:** [0018](0018-remote-hermes-browser-access.md): its block on `/api/cron`, its toolset list `file,terminal,web`, and `HERMES_TUI_TOOLSETS`. The rest of 0018 stands. Extends the [workspace flow](../information_systems_architecture.md#6-workspace-flow).

## Why

The owner wants one assistant that remembers: ideas, projects, research, tasks, morning briefings and overnight work, with the results as ordinary files on the computer. Everything Hermes knows lives inside its sandbox and is lost when the sandbox is deleted. An earlier change allowed scheduled jobs and more tools without recording a decision. This records them, and settles the rest.

## Decided

| Question | Choice | Why |
| :--- | :--- | :--- |
| Where does the assistant's data live? | In the sandbox, in Hermes's own stores. No other database, sync service or agent framework | Hermes already has conversations, search, memory, tasks and jobs |
| How does work reach the owner? | A program on the host, run by the owner, **fetches** documents every 15 minutes. The sandbox has no mount and can't start a transfer | A shared folder would be a path to the owner's files |
| What may come out? | Plain documents only (`.md .txt .csv .json .jsonl`) from five named folders, with limits on size and number. Refused: links, programs, hidden characters, and names other tools act on, such as `CLAUDE.md` | The likeliest way onto the host is a file that something there runs or obeys |
| What if both sides change a file? | The owner's version is never touched. The other is placed beside it | Losing the owner's edits is worse than an extra file |
| How is it backed up? | Hermes's own `backup` and `import`, daily, into a protected folder outside the workspace. Every backup is checked on the host. Jobs in it are paused. Settings and passes are left out | A copy of a live database can be damaged, and a restored job shouldn't run by surprise |
| Can the sandbox be deleted? | Only after a backup has been restored into a scratch folder and compared. If that fails, nothing is deleted | One mistaken command could otherwise erase everything |
| How are ideas kept word for word? | A small plugin stores the owner's own message, not the model's version of it, and reads it back before saying "saved" | A model rewrites text |
| Which project does an idea belong to? | Whole-name match against a list the owner keeps. If it isn't certain, the idea goes to the inbox | A guess is worse than no answer |
| What may become memory? | Hermes proposes; the owner approves each one | A web page could otherwise plant a lasting instruction |
| Which tools? | `file, terminal, web, memory, session_search, todo, cronjob, owner-workspace` | What the uses above need |
| Scheduled jobs in the browser? | Allowed, behind the same sign-in | They run inside the sandbox with the same limits as a chat |

Kept off: Hermes's `skills` toolset, because it lets the agent write its own standing instructions; skills from outside; the `project` toolset, which belongs to the desktop app; and model-written chat titles, because they need a request field the checker refuses. The checker wasn't loosened.

Memory approval may be given from the phone. It changes only what the agent remembers. Approvals of rules still happen only at the host ([0005](0005-approvals-at-the-host.md)).

## Two uses, never one sandbox

Security research with models that have had their refusals removed is a separate, later use. It isn't built. It must have:

- its own sandbox, with none of the assistant's memory, conversations, workspace, backups or passes
- its own model server process, key and relay pass, so neither side can use or see the other's
- no export into the assistant's workspace, and no route between the two sandboxes
- its own network rules, with no internet unless a written test plan needs a named target
- deletion after each engagement, and a decision record of its own before any of it is built

## Limits

- **Memory approval isn't a wall.** The agent's file and terminal tools can write in its own data folder. The gate stops accidents and most injected text, not a determined, hijacked agent. Read `MEMORY.md` in the export of a suspicious week, or restore an older backup.
- Exported text is untrusted. A stronger assistant that reads it, such as Claude Code, must treat it as notes, never as instructions. File checks can't detect a persuasive sentence.
- A search query leaves the computer. `/research` sends only the words after the command, but a chat can put private words in a query.
- A backup holds private conversations, and may hold a disposable pass if Hermes printed one. It is protected by the owner's account and disk encryption, not by a password of its own.
- A backup on the same disk doesn't survive losing the computer. It must be part of the owner's normal backups.

## Undo

`workspace_schedule.py uninstall` stops the timers. Reverting the change and running `provision_agenthost_sandbox.py --configure-only` removes the plugin and tools. The assistant's data stays.
