# Plan: skills, scripts and one docs folder

Asked for by the owner on 2026-12-28. Each phase is one pull request, and leaves everything working. Progress is on the [status board](status.md).

## What was found

- `scripts/` holds 18 Python programs, 3 shell scripts and 2 Hermes plugins. Two kinds are mixed: **parts that run** (relay, checker, web gateway) and **tools a person uses** (install, start, back up).
- The tools have no skill, so an assistant has to find them through long guides. `building-secure-agent-environments` covers the practice run only, and is already at its 100-line limit.
- Nine of the tools import each other, so they must move together or not at all.
- Three existing scripts already reach into skill folders by path. A skill should hold everything it uses.
- `docs/` and `implementation/` overlap: both hold tests, and guides sit beside plans.

## Options for the scripts

| Option | Good | Bad |
| :--- | :--- | :--- |
| A. Leave scripts, add skills that only point to them | Small | A skill installed elsewhere has nothing to run |
| B. Move everything into skills | One place | The stop script and the request checker must work with no skill or assistant. Root would install programs from a folder that assistants also write to |
| **C. Split by kind (chosen)** | Tools become reusable. The safety parts stay simple and separate | Two places, with one clear rule |

**The rule:** if it runs as part of the host, or must work in an emergency, it stays in `scripts/`. If a person or assistant uses it to do a job, it belongs to a skill.

| Stays in `scripts/` | Why |
| :--- | :--- |
| `request_checker`, `model_relay`, `web_gateway`, `start_model` | They are the running parts |
| `stop_agent` | Emergency |
| `check_private_words`, `refuse_direct_push`, `run_tests` | Checks for this repository |
| `hermes_controlled_web_plugin/`, `hermes_owner_workspace_plugin/` | They run inside the sandbox. A skill must never be installed there |

## New skills

| Skill | Plugin | Holds | Why there |
| :--- | :--- | :--- | :--- |
| `keeping-hermes-data` | **New:** `hermes-assistant` | Export, backup, restore, timers, workspace set-up. References: daily use, restoring, moving to another Mac. Assets: starter project list and settings, the persistence diagram | It is about one product. The design must not depend on one agent, so removing Hermes should mean removing one plugin |
| `running-agent-hosts` | `agent-sandbox` | Accounts, installing the services, Guard settings, sandbox creation, start, status, stop, sign-out, acceptance tests. References: first set-up, start and stop, Guard, accounts, new Mac | Any agent needs it. It is a different job from the practice run, so adding it to `building-secure-agent-environments` would overload that skill. That skill gets one line pointing here |

One skill for each, not one for each topic: export, backup and timers share their connection code, and so do the nine host tools. Splitting them would mean copies, or skills that import each other.

**Safety rules for the move**
- Commands that need `sudo` run only from this repository, never from an installed copy of a skill. They check for `architecture/baseline.json`, and refuse otherwise.
- `copy_out.py`'s list of risky names is needed by both the code review and the export. The export gets its own copy, and a test fails if the two differ.
- After phase 2, `workspace_schedule.py install` must be run once more, because the timers hold the script's path.

## Shell scripts

| Script | Decision |
| :--- | :--- |
| `run_tests.sh`, `refuse_direct_push.sh` | Change to Python. The Git hook link must be made again in each copy |
| `setup_four_accounts.sh` | Delete. `agent_accounts.py create` in `hardening-mac-hosts` does the same job, asks first and checks the result |
| `check_mac.sh` | **Keep as shell.** It is the first thing run on a new Mac, which has no Python until developer tools are installed |

## One docs folder

| Folder | Holds |
| :--- | :--- |
| `docs/guides/` | How to set up, start, use, back up and move |
| `docs/testing/` | How to test: the guidebook, the test list and the rehearsal guide |
| `docs/results/` | What happened: acceptance reports, evidence, the test log and the progress picture. Written by scripts |
| `docs/planning/` | Work on this repository: status, plan, and this file |

`architecture/` stays apart: it says what the design is, not how the work is going.

## Phases

| Phase | Does | Done when |
| :--- | :--- | :--- |
| 1 | `docs/` and `implementation/` become one folder. The shell scripts are settled | No broken link or old path; full regression |
| 2 | `hermes-assistant` with `keeping-hermes-data` | Skill audit and unit tests pass; a real export, backup and rehearsed restore from the new place; timers moved |
| 3 | `running-agent-hosts` | The same, and the acceptance tests from the new place. **The owner** runs the sudo steps |
| 4 | Both plugins checked with APM, and installed into a scratch folder | Each skill's commands start from an installed copy, and the sudo commands refuse to |

Undo: revert the pull request. No phase changes data, services or accounts, apart from the timers' path.
