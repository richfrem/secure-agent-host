# 0020: Hermes's files live in one skill

**Status:** Accepted by the owner  
**Date:** 2026-12-28

## Decided

| Question | Choice | Why |
| :--- | :--- | :--- |
| Where are the export, backup and timer programs? | In the `managing-hermes-data` skill, with their tests | They are particular to Hermes. Replacing Hermes means replacing one plugin |
| Where are Hermes's two add-ons? | In the same skill, in `assets/sandbox/`. The set-up script copies in those two folders and nothing else from `plugins/` | One place for everything about Hermes |
| What do the timers run? | A copy in the owner's protected folder, taken from the reviewed `origin/main` | Otherwise they would run whatever branch is open |
| Where are the other programs? | In `scripts/`. They never load a skill's code, except to back up Hermes and check its timers | The host must start and stop with no skill and no assistant |
| What about rules two skills need? | One copy, in `scripts/content_rules.py` | Skills can't share files, and two copies drift apart |

## What this costs

- The set-up script needs the skill's folder to give Hermes its add-ons, and to back it up before recreating the sandbox. Without it, set-up stops.
- After a merge that changes these programs, `workspace_schedule.py install` must be run again.
- The installed copy is protected from branch changes, not from a program running as the owner.

Undo: revert the change, then run `workspace_schedule.py install` from the restored version.
