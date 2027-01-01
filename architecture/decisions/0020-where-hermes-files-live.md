# 0020: Where Hermes's files live

**Status:** Accepted by the owner. The plugin and some skills were renamed by [0029](0029-one-plugin.md). Where the host's set-up and start-up programs live is superseded by [0021](0021-where-scripts-live.md), which also adds a testing skill  
**Date:** 2026-12-28

## Decided

| Question | Choice | Why |
| :--- | :--- | :--- |
| Where are the export, backup and timer programs? | In the `managing-hermes-data` skill, with their tests | They are particular to Hermes. Replacing Hermes means replacing one plugin |
| Where are Hermes's two add-ons? | In `agent/`, with their test in `tests/` | They run inside the sandbox, and nothing from `plugins/` may go there |
| What do the timers run? | A copy in the owner's protected folder, taken from the reviewed `origin/main` | Otherwise they would run whatever branch is open |
| Where are the other programs? | In `scripts/`. They never load a skill's code, except to back up Hermes and check its timers | The host must start and stop with no skill and no assistant |
| What about rules two skills need? | One copy, in `scripts/content_rules.py` | Skills can't share files, and two copies drift apart |

## What this costs

- The set-up script needs the skill's folder to back Hermes up before recreating the sandbox. Without it, that stops.
- After a merge that changes these programs, `workspace_schedule.py install` must be run again.
- The installed copy is protected from branch changes, not from a program running as the owner.

Undo: revert the change, then run `workspace_schedule.py install` from the restored version.
