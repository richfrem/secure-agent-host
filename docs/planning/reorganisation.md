# Scripts and skills: what goes where

Decided by the owner on 2026-12-28 ([0020](../../architecture/decisions/0020-where-hermes-files-live.md), and for every skill [0021](../../architecture/decisions/0021-where-scripts-live.md)). Progress is on the [status board](status.md).

| Files | Place |
| :--- | :--- |
| Installed runtime, security controls, the stop script, shared code and repository tools | `scripts/`, with their tests in `tests/` |
| Set-up and deployment programs | `building-agent-sandboxes`, except those that 0021 keeps in `scripts/` |
| Start, status and service programs | `running-agent-sandboxes` |
| The owner's side of Hermes's data: export, backup, restore and timers | The `managing-hermes-data` skill, with their tests |
| Hermes's two add-ons, which run inside the sandbox | `agent/`, with their test in `tests/` |
| Rules that the export and the code review both need | `scripts/content_rules.py`, one copy |

## Still to do

- Try the `running-agent-sandboxes` skill in `agent-sandbox` on a real task. It is written, and calls the programs in `scripts/`; it doesn't hold them.
- Fix the known issues listed in [0021](../../architecture/decisions/0021-where-scripts-live.md), each as its own change.
