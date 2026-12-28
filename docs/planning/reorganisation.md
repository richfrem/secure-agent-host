# Scripts and skills: what goes where

Decided by the owner on 2026-12-28 ([0020](../../architecture/decisions/0020-hermes-files-in-one-skill.md)). Progress is on the [status board](status.md).

| Files | Place |
| :--- | :--- |
| Parts that run, safety controls, the stop script, and the tools that install or start the host | `scripts/`, with their tests in `tests/`. They must work without a skill or an assistant |
| Everything particular to Hermes: export, backup, restore, timers, and its two add-ons | The `managing-hermes-data` skill, with their tests |
| Rules that the export and the code review both need | `scripts/content_rules.py`, one copy |

## Still to do

- A `running-agent-sandboxes` skill in `agent-sandbox`: first set-up, start, status, stop, Guard settings, updates and a new Mac. It calls the programs in `scripts/`; it doesn't hold them.
