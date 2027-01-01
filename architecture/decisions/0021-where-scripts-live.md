# 0021: Where scripts live

**Status:** Accepted by the owner. The plugin and some skills were renamed by [0029](0029-one-plugin.md)  
**Date:** 2026-12-28

Supersedes one row of [0020](0020-where-hermes-files-live.md): "Where are the other programs?". The rest of 0020 stands.

## Decided

A skill holds the programs for its job. A program can be run by hand from a skill, with no assistant.

| Place | Holds |
| :--- | :--- |
| `building-agent-sandboxes` | Installation, set-up, provisioning and first settings |
| `testing-agent-sandboxes` | The practice run, security and isolation checks, regression and evidence |
| `running-agent-sandboxes` | Start, stop, service management, status, health checks and diagnostics |
| `managing-hermes-data` | Backup, restore, export and the workspace |
| `scripts/` | Installed runtime, independent security controls, code that several parts share, and repository tools |

- The installed runtime never depends on a skill.
- No skill runs or loads a file inside another skill. It names the other skill.
- No script is copied, or split only to move it.
- A skill that operates this project says that it needs the project.
- `building-secure-agent-environments` is renamed `building-agent-sandboxes`.
- A check of a real environment is `check_*.py` in `scripts/`; its unit test is `test_check_*.py` in `tests/`.

## Moved

| Script | To |
| :--- | :--- |
| `start_environment.py`, `start_model.py`, `guard_service.py` | `running-agent-sandboxes` |
| `openshelld_profile.py` | `building-agent-sandboxes` |
| The `check_*.py` checks (were `test_*.py`), `results_log.py`, the test runner, the practice VM and their unit tests | `testing-agent-sandboxes` |

## Stays in `scripts/` although it sets up or operates

| Script | Why |
| :--- | :--- |
| `install_four_account_daemons.py` | Start-up and acceptance testing load it, and it also controls the services |
| `provision_agenthost_sandbox.py` | It runs the Hermes backup script. Moving it would make one skill depend on a file in another |
| `preflight_check.py`, `verify_inference_runtime.py`, `guard_parts.py`, `guard_nginx_config.py` | Shared by several programs |
| `owner_acceptance_test.py` | An independent security test, which start-up also loads |

## Exceptions and known issues

**Allowed**, as in 0020: `provision_agenthost_sandbox.py` and `owner_acceptance_test.py` use the `managing-hermes-data` scripts for backups and timer checks. `start_environment.py`, now in a skill, reaches the timer check through `owner_acceptance_test.py`.

**To fix later:**

| Where | Problem |
| :--- | :--- |
| `scripts/run_tests.py` | Only starts a script inside `testing-agent-sandboxes` |
| `testing-agent-sandboxes` | `check_work_with_vm.py` and `assets/stages.json` use files in `transferring-agent-work` |
| `transferring-agent-work` | Its `SKILL.md` doesn't say it needs the project |

Found by searching scripts and skills for paths and imports, not by a full audit.

## What this costs

- Without the `agent-sandbox` plugin there is no start or status command. The installed services, and `stop_agent.py`, still work.
- Guides name longer paths.
- `provision_agenthost_sandbox.py` holds Hermes-specific steps, so replacing Hermes means changing `scripts/` too.
