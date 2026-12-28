# 0021: Where scripts live

**Status:** Accepted by the owner  
**Date:** 2026-12-28

Extends [0020](0020-where-hermes-files-live.md), which settled this for Hermes. 0020 still stands.

## Decided

| Kind | Rule |
| :--- | :--- |
| Reusable skills | Self-contained: their scripts, tests, references and assets are inside the skill |
| Skills that operate this project | May run the project's scripts, and must say that they need this project |
| Code that several components need | One copy, in the project's `scripts/` |
| Running, installing and security controls | In `scripts/`. They work without a skill or an AI assistant |
| One skill needing another's work | Names the other skill. It doesn't run or load that skill's scripts, and no script is copied into two skills |

## Existing exceptions

| Where | What it does | State |
| :--- | :--- | :--- |
| `scripts/provision_agenthost_sandbox.py` | Runs the backup script in the `managing-hermes-data` skill before recreating the sandbox | Allowed by 0020 |
| `test_work_with_vm.py` in `building-secure-agent-environments` | Runs scripts in the `transferring-agent-work` skill | Known issue, to fix later |

Only these two were looked for and recorded. The skills haven't all been audited against this rule.

## What this costs

- A skill that operates this project is of no use without it.
- `provision_agenthost_sandbox.py` holds Hermes-specific steps, so replacing Hermes means changing `scripts/` as well as the `hermes-assistant` plugin.
