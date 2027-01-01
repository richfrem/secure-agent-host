# Rehearsal Guide

**These results are for one computer only.** They show the parts can work together, not that they work on yours. On another computer, every step counts as not tested until it has passed there.

**Status**: In progress · **Date**: 2026-12-25

Every step of the practice build, in order: what it is, why it's needed, how to run it and how to undo it. It uses only a tiny model, made-up keys and made-up files. A pass shows that the parts work on this Mac. It doesn't approve them for real use.

![Progress](../results/rehearsal/progress.png)

The zones are the ones in the [data zones diagram](../../architecture/diagrams/data_zones.png). In this rehearsal:

- **Zone 1, Restricted:** my own Mac account.
- **Zone 2, Management:** the separate `agenttest` account. The Guard belongs here too, in an account of its own.
- **Zone 3, Sandbox, not trusted:** the VM, and later the agent inside it.
- **Zone 4, External:** websites and cloud models.

In the picture, follow **In 1 to In 5** for my way in, and **Out 1 to Out 3** for the agent's way to the model. The gateway manages the VM. The supervisor is the VM's only way out, over a private channel. The same picture without test results is the [overview](../../architecture/diagrams/overview.png).

## Before you start

Run everything from the skill folder:

```sh
cd ~/Projects/hobby-projects/secure-agent-host/plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes
```

This run is phase 2 of eight. See the whole process:

```sh
python3 scripts/phases.py
```

After a gate has really passed, I record it for this computer. The record stays outside the repository:

```sh
python3 scripts/phases.py confirm PHASE
```

See where you are, or be walked through the steps:

```sh
python3 scripts/progress.py show --folder ../../../../../docs/results/rehearsal
```
```sh
python3 scripts/progress.py guide --folder ../../../../../docs/results/rehearsal
```

To test one step, put its name in place of STEP. Only a real pass turns a box green:

```sh
python3 scripts/progress.py test STEP --folder ../../../../../docs/results/rehearsal
```

After changing a part, clear its result and every result built on it, then test them again:

```sh
python3 scripts/progress.py changed STEP --folder ../../../../../docs/results/rehearsal
```

A result counts only on the computer that made it. It also stops counting when its test, or a script it checks, changes. `show` lists what doesn't count and why.

After any change, test everything again. This runs every unit test and every step that needs no person, one after another, in about 2 minutes. The VM must be running:

```sh
python3 scripts/regression.py --folder ../../../../../docs/results/rehearsal
```

For my own steps, use the tick boxes. The tests worth running are already ticked, with the reason. It then explains and runs them one at a time. From the project's folder:

```sh
python3 plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/scripts/choose_tests.py
```

Every run adds a line with its date and result to `test-log.jsonl`. The log keeps the last pass even after a later failure. It holds no test output, because that can show names and addresses.

Both make a web page, `temp/regression/report.html`, with every check and its result. My own steps show as Not tested until I run them again, so the page says "Everything passed" only when that is true.

## Who makes the outside parts

Read this before creating an account or installing anything. The scripts show the full facts and the other options for each one, let me choose, and ask before they go on. To read them now, use `python3 scripts/explain.py NAME`, with `openshell`, `qwen`, `entra`, `tailscale` or `guard`.

| Part | What it does for me | Who makes it | Main concern |
| :--- | :--- | :--- | :--- |
| **OpenShell** | Runs the agent in a locked VM and controls its way out | An open-source project (Apache 2.0), begun in February 2026 | Very new. The only version with a Mac VM driver has two critical flaws, so it is for this rehearsal only |
| **Qwen** | The tiny practice model | Alibaba, a large Chinese technology company. The model is open and runs offline here | Its answers can't be trusted. It is only a stand-in |
| **Microsoft Entra** | Says who I am and which role I have | Microsoft | My administrator account controls it, so protect that account most |
| **Tailscale** | Lets only my own devices reach the Mac | Tailscale Inc., Toronto | I trust the company to say which devices are mine. Serious flaws were published in October 2026. Read [Before you decide](../../plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/references/tailscale-setup.md#before-you-decide) |
| **Nginx + oauth2-proxy** | The Guard: the front door that checks who I am | Nginx belongs to F5, a large company. oauth2-proxy is a community project, public since 2017 | Two programs to keep updated. oauth2-proxy had 4 critical sign-in bypasses in 2026, mostly in optional settings that stay off here. |

### Options to choose from

Every piece has alternatives. [All the options](../../plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/references/options.md) lists each one with its cost, pros, cons and security reports. I choose one before anything is installed.

For the Guard I compared Nginx + oauth2-proxy with Pomerium, and **chose Nginx + oauth2-proxy** on 2026-12-24. The reasons are in [decision 0003](../../architecture/decisions/0003-guard.md).

## The steps

"Me" means I do it, because it needs a password, an account or my phone.

| Step | What it proves, and why | Who | Result |
| :--- | :--- | :--- | :--- |
| `ready` | The Mac has the right chip, memory and disk space | Assistant | Passed |
| `account` | A separate Mac account, `agenttest`, exists, so the VM never runs as me | Me | Passed |
| `vm` | The VM starts with its own kernel, limits and no network interface | Me | Passed |
| `model` | The tiny model answers, and only this Mac can reach it | Assistant | Passed |
| `checker` | The request checker refuses anything it doesn't recognise. Decision only | Assistant | Passed |
| `jobs` | A small stand-in agent, not Hermes, does three jobs with the tiny model through our checker: find a fact in a text, read a file, write a file | Assistant | Passed. The tiny model uses its file tool only when the job names it, so it is too weak for real work |
| `hermesmodel` | A model that Hermes accepts, Qwen3.5 2B (about 3 GB), does the same three jobs with the same stand-in agent. **Hermes isn't used** | Assistant | Passed. It thinks before each answer, so it is slower than the tiny model |
| `signin` | The right user, with the right role, gets in | Me | Passed |
| `refused` | An account without access is refused | Me | Passed, refused by Microsoft. `guardout` tests our own role check |
| `mfa` | A second proof is set up, though not asked for every time | Me | Passed. Microsoft asks at the Azure portal, but not at every sign-in to this app. I accept that for practice: free Entra lets Microsoft decide when to ask. The risk is that someone with my password might not be asked. A passkey hasn't been tried |
| `work` | Files go in without secrets, and come back as a patch I can read | Assistant | Passed with a made-up project |
| `tunnel` | My phone reaches one door on the Mac and no other, and nothing with Tailscale off | Me | Passed |
| `guard` | Only the owner's role gets through the front door | Assistant | Passed with a made-up sign-in service. It also refuses other websites and can end every session. On 2026-12-26 a new rule against other websites also refused me after a good sign-in. It is fixed, and the test now covers it. Not joined to Tailscale or the gateway yet |
| `guardin` | The Guard lets me in with my real Microsoft sign-in, and keeps another browser out | Me | Passed. Microsoft didn't ask for MFA at this sign-in |
| `guardout` | The Guard itself refuses a real account that Microsoft lets through but has no role | Me | Passed with my administrator account, which got a 403 page |
| `stop` | One command ends everything the agent's account runs | Me | Passed, including a program that ignores a polite stop and a service that restarts itself. It also switches off timed jobs, even one added at the last moment |
| `join1` | The VM reaches one allowed site and nothing else. HTTPS is opened and checked | Assistant | Passed, with HTTPS, IPv6 and name lookups added. Whether a lookup ever leaves the Mac needs a test address of my own, at Gate 1 |
| `join2` | The VM can use the local model, and nothing else on the Mac | Assistant | Passed |
| `join3` | The VM sees only a stand-in, never the key | Assistant | Passed, with a **known gap**: a different key brought by the VM reaches the allowed service. Join 4 closes it |
| `join4` | The VM reaches the model only through our relay. Unknown content and a key brought by the VM never arrive, and nothing gets through when the relay stops | Assistant | Passed, with a stand-in provider and the tiny model |
| `join5` | Work goes into and out of the VM, using OpenShell's own upload and download, and only a reviewed patch comes out | Assistant | Passed, with a made-up project and planted bad files |
| `together` | A small harmless script plays the agent inside the VM and does one job, from my project to a reviewed patch | Assistant | Passed with the tiny model. With the relay stopped, the job fails, as it should. My way in through the Guard isn't part of it, and restarting the Mac and rebuilding from nothing haven't been tried |
| `agent` | **The real Hermes**, in a sealed temporary container: do its requests pass our checker, and can it do four small jobs with a local model? The Guard and OpenShell's gateway aren't in it. Not a security test ([0008](../../architecture/decisions/0008-hermes-compatibility-test.md), [0009](../../architecture/decisions/0009-hermes-test-changes.md)) | Both | Passed. The checker first refused a setting that Hermes always sends, now allowed with four fixed values. Left to itself, Hermes also tries to download chat add-ons, so that is switched off The small model is unreliable at job 4, bundling a folder: it failed in 2 of 7 runs on 2026-12-26. In the one that was recorded in detail, it made up the file instead of running the command. In the other, the model server also returned one error, and the reason wasn't kept |
| `hermesvm` | **The real Hermes inside the OpenShell 0.1.12 practice VM** (`hermes-vm`), proved sealed before Hermes starts, through our relay and checker to `qwen3.5:2b`. One-time exception ([0010](../../architecture/decisions/0010-hermes-in-openshell-practice-vm.md)), never a security gate | Assistant | Passed (3 of 3 jobs right, one of them on try 2; 8 requests passed, 0 refused; failed cleanly when relay stopped) |

## How to do my steps

| Step | Command, from the skill folder | It asks for |
| :--- | :--- | :--- |
| Make the test account | `python3 scripts/trial_vm.py create-account` | My Mac password, and a new one for `agenttest` |
| Start the trial the first time | `python3 scripts/trial_vm.py trial` | The `agenttest` password. About 10 minutes |
| Set up sign-in | `python3 scripts/check_signin.py setup` | Entra, in the browser. About 30 minutes. [Steps](../../plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/references/entra-setup.md) |
| Set up the Guard's sign-in | `python3 scripts/check_guard_entra.py setup` | Entra, in the browser, and a new client secret. About 15 minutes. [Steps](../../plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/references/entra-guard-setup.md) |
| Test the Guard's sign-in | `progress.py test guardin`, then `progress.py test guardout`, as shown above | Signing in as `agent-owner`, then as my administrator account |
| Set up the tunnel | `python3 scripts/check_tailscale.py setup` | Tailscale, in the browser and on my phone. About 20 minutes. [Steps](../../plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/references/tailscale-setup.md) |
| Test the emergency stop | `progress.py test stop`, as shown above | My Mac password |
| Bring the VM back after a stop or restart | `python3 scripts/trial_vm.py start` | The `agenttest` password |

## What is on the Mac now, and how to remove it

| What | Remove with |
| :--- | :--- |
| Trial VM, OpenShell files and `e2fsprogs` | `python3 scripts/trial_vm.py remove`. It asks first and says what is left |
| The `agenttest` account | System Settings > Users & Groups, after the line above |
| Tiny model, 639 MB, in `~/models/qwen-tiny` | Delete the folder |
| oauth2-proxy, 20 MB | Delete `~/Library/Caches/secure-agent-host` |
| Tailscale | See "To undo it" in its [setup guide](../../plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/references/tailscale-setup.md#before-you-decide) |
| Both Entra apps and the `agent-owner` user | Delete them in the Entra admin page |
| Sign-in settings in `~/.config/secure-agent-host` | Delete the folder. It holds IDs and, once the Guard's sign-in is set up, its client secret. Delete the secret in Entra too |

Problems met along the way, and what fixed them: [lessons](../../plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/references/lessons.md).
