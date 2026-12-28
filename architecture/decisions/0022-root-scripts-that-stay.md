# 0022: Which root scripts and tests stay

**Status:** Accepted by the owner  
**Date:** 2026-12-28

Adds to [0021](0021-where-scripts-live.md), which stands. The owner asked for the remaining root scripts and tests to move into skills wherever their dependencies safely allow. Each one's callers were checked again.

## Moved

| File | To |
| :--- | :--- |
| `tests/live_test_stop_agent.py` | `testing-agent-sandboxes/scripts/check_stop_agent.py` |
| `tests/test_zone_design.py` | `testing-agent-sandboxes/tests/` |

## Deleted

| File | Why |
| :--- | :--- |
| `scripts/run_tests.py` | It only started the testing skill's `choose_tests.py` from the project's folder. Run that script from the project's folder instead, or give it `--folder`. This settles its line under "To fix later" in 0021 |

No other root script or test was obsolete: each script has a caller or a Git hook, and each test covers something that still exists.

## Stays at root

| File | What a move would break |
| :--- | :--- |
| `install_four_account_daemons.py` | `start_environment.py` (running) and `owner_acceptance_test.py` import it. It also starts and stops the services |
| `preflight_check.py`, `verify_inference_runtime.py` | The installer imports the second, which imports the first. So do start-up and acceptance testing |
| `owner_acceptance_test.py` | `start_environment.py` imports it, so the running skill would load a testing skill file |
| `provision_agenthost_sandbox.py` | It runs `hermes_backup.py`, so the building skill would run a file in another plugin |
| Their unit tests | They test root programs |
| `tests/test_agent_image.py` | It checks `agent/`, `.github/` and a `building-agent-sandboxes` file. In the testing skill it would read another skill's file |
| `tests/test_advisory_regressions.py` | It tests one component, `request_checker.py` |

Moving any of the first four needs shared code taken out of them, or a new way to call them. That is a design change, not a move.

## What this costs

- The owner's last pass of the stop check no longer counts, because the test file changed. It has to be run again in Terminal.
- A change to a diagram alone no longer marks the zone check's unit tests as due in `choose_tests.py --list`. Every regression still runs it, and the full regression is still marked due.
