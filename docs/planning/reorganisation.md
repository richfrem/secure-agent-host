# Scripts and skills: what goes where

Decided by the owner on 2026-12-28 ([0020](../../architecture/decisions/0020-where-hermes-files-live.md), and for every skill [0021](../../architecture/decisions/0021-where-scripts-live.md)). Progress is on the [status board](status.md).

| Files | Place |
| :--- | :--- |
| Parts that run, safety controls, the stop script, and the tools that install or start the host | `scripts/`, with their tests in `tests/`. They must work without a skill or an assistant |
| The owner's side of Hermes's data: export, backup, restore and timers | The `managing-hermes-data` skill, with their tests |
| Hermes's two add-ons, which run inside the sandbox | `agent/`, with their test in `tests/` |
| Rules that the export and the code review both need | `scripts/content_rules.py`, one copy |

## Still to do

- Try the `running-agent-sandboxes` skill in `agent-sandbox` on a real task. It is written, and calls the programs in `scripts/`; it doesn't hold them.
- `test_work_with_vm.py` runs scripts inside the `transferring-agent-work` skill, which [0021](../../architecture/decisions/0021-where-scripts-live.md) doesn't allow. Fix it as its own change.
