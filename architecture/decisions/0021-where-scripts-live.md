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

**Allowed.** 0020 lets the project's programs use the `managing-hermes-data` skill for backups and timer checks:

| Program in `scripts/` | What it uses the skill for |
| :--- | :--- |
| `provision_agenthost_sandbox.py` | Backs Hermes up before recreating the sandbox, and restores it |
| `start_environment.py` | Says whether the export and backup timers are late |
| `owner_acceptance_test.py` | Checks the timers and the newest backup |

**Known issues, to fix later.** These don't meet the rules above:

| Where | Problem |
| :--- | :--- |
| `scripts/run_tests.py` | Only starts `choose_tests.py` inside `building-secure-agent-environments` |
| `building-secure-agent-environments` | `test_work_with_vm.py` runs scripts in `transferring-agent-work`, and `assets/stages.json` runs that skill's test and watches its scripts |
| `transferring-agent-work` | Needs the project's `content_rules.py`, and its `SKILL.md` doesn't say it needs the project |
| `building-secure-agent-environments` | Loads the project's Guard, relay and checker code, and its `SKILL.md` doesn't clearly say it needs the project |

`managing-hermes-data` also needs the project's `content_rules.py`, and says it needs the project. These were found by searching the scripts and skills for paths and imports, not by a full audit. The project's `tests/` were not checked.

## What this costs

- A skill that operates this project is of no use without it.
- `provision_agenthost_sandbox.py` holds Hermes-specific steps, so replacing Hermes means changing `scripts/` as well as the `hermes-assistant` plugin.
