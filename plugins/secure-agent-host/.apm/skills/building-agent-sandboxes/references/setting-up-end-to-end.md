# Setting up a new computer, from start to finish

The checks, the checklist, `explain.py` and the practice VM commands below are run from the `testing-agent-sandboxes` skill's folder.

One guide for the whole job, in order. The owner can read it alone, or an assistant can lead them through it by asking questions.

**Status: stages 1 to 4 can be done today. Stages 5 to 8 can't be finished yet.** Each stage says so where it applies. This guide has not been followed on a new Mac from start to finish.

To start, tell an assistant opened in the project's folder: *"Guide me through setting up this computer, using setting-up-end-to-end.md."*

`scripts/openshelld_profile.py`, in this skill, writes and checks OpenShell's settings for the development host.

## Contents

[Rules](#rules-for-the-assistant) · [Where are we?](#first-where-are-we) · [Questions](#questions-to-ask) · [Stages](#the-stages) · [If something fails](#if-something-fails) · [Finished](#finished)

## Rules for the assistant

1. **Look before asking.** Run the checks in [Where are we?](#first-where-are-we) first. Never ask what a check can answer.
2. **One question at a time**, in plain words. Give two to four numbered choices, your recommendation and the reason, and always allow another answer. Then wait. Before a stage changes anything, repeat the owner's answers back and ask if they are right.
3. **Never fill in an answer.** If the owner doesn't know, explain, or leave it open and say what it holds up.
4. **One step at a time.** Say what it does, who does it, about how long it takes and how to undo it. Give one short command.
5. **The owner types every password and key**, in Terminal or the browser, never in chat. The owner also creates accounts and changes security settings.
6. **Ask before every download or installation**, with `explain.py NAME` where it covers the product.
7. **Stop at a gate that hasn't passed.** "Not tested" is not a pass. If a stage isn't built, say so and stop. Never make up commands.
8. **Keep results about the owner's computer and home outside this repository.** Ask once where to put them.
9. **At the end of each session**, say what is done, what is still running and what comes next.

## First: where are we?

Run every command in this guide from the project's folder. In each new Terminal window, type this line first. It shortens the commands below:

```bash
S=plugins/secure-agent-host/.apm/skills/building-agent-sandboxes
```

A script named without its folder, such as `phases.py`, is in `$S/scripts`. These three only look:

```bash
python3 $S/scripts/phases.py
```

```bash
python3 $S/scripts/progress.py show
```

```bash
python3 $S/scripts/trial_vm.py ready
```

`phases.py` shows which stages the owner has confirmed. `progress.py` shows the practice tests. Results from another computer don't count, so a new Mac starts empty. If anything is already done, go on from there.

## Questions to ask

Ask each one when its stage starts, not all at once.

| Stage | Question | Choices, recommended first | What it changes |
| :--- | :--- | :--- | :--- |
| 1 | Is this Mac new, or already in use? | New · In use | If it's in use, check first and change nothing until the owner agrees |
| 1 | How will your files get here? | Copy only the folders you need · Migration Assistant | Migration Assistant can also bring old keys, settings and background programs. Every check in stage 1 then matters more |
| 1 | Is this also your everyday computer? | Yes, with separate accounts · No, only for the agent | If yes, the agent starts with nothing sensitive |
| 1 | Where should private results go? | A folder outside every repository | Used for the check results |
| 2 | Local model or paid cloud model? | Local · Cloud | [What each means](choosing-an-agent.md#the-model) |
| 2 | Which agent? | The one already chosen · Compare again | [How to choose](choosing-an-agent.md) |
| 3 | Do you want a practice run here first? | Yes · Not now | Stage 5 needs it. Allow half a day, with breaks |
| 4 | Are the four account names in the plan right for you? | Yes · Use others | The names go into the real setup scripts |
| 5 | No safe release for this computer yet: wait, or use the fallback? | Wait · Fallback | [The fallback](../../../../../../architecture/design.md#if-stage-1-fails) |
| 6 | Which project goes first? | A made-up or public one | Never work files |
| 7 | What do you want to do from other devices? | Use the agent · Chat with the model · Both · Nothing yet | Decides what the Guard leads to |

## The stages

| Stage | You get | Phase in `phases.py` | Ready today? |
| :--- | :--- | :--- | :--- |
| [1. Protect the Mac](#stage-1-protect-the-mac) | A Mac that resists everyday attacks | `harden` | Yes, by hand |
| [2. Choose and prepare](#stage-2-choose-and-prepare) | The project and its tools | `choose` | Yes |
| [3. Practice](#stage-3-practice-with-made-up-data) | Proof that the parts work on this Mac | `practice` | Yes |
| [4. Create the real accounts](#stage-4-create-the-real-accounts) | Four separate accounts | `harden` | Yes, with a script |
| [5. Build and attack the envelope](#stage-5-build-and-attack-the-envelope) | The real locked room, empty | `build`, `test` | **No** |
| [6. Add the agent](#stage-6-add-the-agent) | The agent doing real, harmless work | `work` | Partly |
| [7. Reach it from outside](#stage-7-reach-it-from-outside) | Use from the owner's other devices | `remote` | Parts only |
| [8. Look after it](#stage-8-look-after-it) | Updates and repeated tests | `upkeep` | Partly |

A new Mac is protected first, so this order differs a little from the list in `phases.py`. It allows that.

### Stage 1: Protect the Mac

**Why first:** every later lock runs on this Mac.

1. Update macOS, and turn on FileVault. Keep the recovery key somewhere other than this Mac.
2. Bring over files, not settings. Make new keys and passwords for this Mac rather than copying old ones.
3. Get the project. On GitHub, sign in through the browser. Never paste a token into chat.
4. Run the read-only check. It needs no password:
   ```bash
   bash plugins/secure-agent-host/.apm/skills/hardening-mac-hosts/scripts/check_mac.sh
   ```
5. Fix one `TO DO` at a time with the `hardening-mac-hosts` skill, then run it again. The reasons are in [host hardening](../../../../../../architecture/host_hardening.md).
6. Check the home routers: [part 1 of remote access](../../../../../../docs/guides/remote_access.md#part-1-routers-do-this-now). Open no ports.
7. Make a backup, and restore one file from it as a test.

**Go on when:** no `TO DO` is left unexplained, and the test file came back. The owner confirms `harden` only after stage 4.

### Stage 2: Choose and prepare

1. Ask the two stage 2 questions, and record a changed choice as the guide says.
2. Check what is installed. Ask before adding anything:

   | Needed for | Program |
   | :--- | :--- |
   | Everything | Python 3, git, Homebrew |
   | Authenticated local model server (ADR 0015) | **Splash** on Apple M3+ Macs (`mac-m3plus-splash`), or **`llama-server`** (`llama.cpp`) on earlier Apple Silicon Macs (`mac-apple-silicon-dev`). Plain Ollama is **not** approved for authenticated profiles; verify with `python3 scripts/preflight_check.py --profile <NAME>` |
   | Legacy rehearsal scripts only (pre-ADR 0015) | Ollama (rehearsal-only; never counts as Splash or ADR 0013 verification) |
   | The practice Guard | Nginx, and oauth2-proxy, which its test offers to download |
   | The progress picture and the sign-in tests | Google Chrome |
   | The tunnel test | Tailscale, on the Mac and a phone |
   | The Hermes test in a container | Podman |

3. If the owner will commit changes from this Mac, turn on the commit checks: "Checks before each commit" in the project's `AGENTS.md`.
4. For the owner's own local model, follow the owner's own notes. The rules it must meet are in [local model](../../../../../../docs/guides/local_model.md).

**Go on when:** the choices are made, and `trial_vm.py ready` shows no `BLOCKED` line. The owner then records it:

```bash
python3 $S/scripts/phases.py confirm choose
```

### Stage 3: Practice with made-up data

**Why:** problems show up here, where nothing real can be lost. It uses a practice account, `agenttest`, and an OpenShell version with known critical flaws. **Nothing from this stage becomes the real setup.**

The owner runs this. It explains each step, waits, tests it and remembers where they stopped:

```bash
python3 $S/scripts/progress.py guide
```

The parts that need the owner:

| Step | Allow about | Guide |
| :--- | :--- | :--- |
| Make `agenttest` and the practice VM | 15 minutes | It asks as it goes |
| Microsoft sign-in | 30 minutes | [entra-setup.md](../../testing-agent-sandboxes/references/entra-setup.md) |
| The Guard's own sign-in | 15 minutes | [entra-guard-setup.md](../../testing-agent-sandboxes/references/entra-guard-setup.md) |
| Private tunnel | 20 minutes | [tailscale-setup.md](../../testing-agent-sandboxes/references/tailscale-setup.md) |
| Emergency stop | 3 minutes | It asks as it goes. It stops the VM, so start it again with `trial_vm.py start` |

Three tests need something prepared first. Ask before each download:

| Test | Prepare |
| :--- | :--- |
| `hermesmodel`, the bigger model | About 3 GB. The two `ollama` commands are at the top of `scripts/check_bigger_model.py`. Run the first in a window of its own, and stop it with Ctrl+C when the second has finished |
| `agent`, the real Hermes in a container | About 4 GB on disk. The `podman` commands are at the top of `scripts/check_hermes_alone.py` |
| `hermesvm`, the real Hermes in the practice VM | First `python3 $S/scripts/save_hermes_image.py save`, which saves the pinned image and its checksum. Add `--download` if the image isn't here yet (about 1.4 GB). It stops if another Podman machine is on, because only one can run. Then the owner runs `python3 $S/scripts/make_hermes_vm.py` |

Then run everything once more:

```bash
python3 $S/scripts/regression.py
```

**Go on when:** every step has passed. `phases.py` refuses to record it while even one hasn't, `hermesvm` included. Stage 4 doesn't need to wait for this, but stage 5 does.

```bash
python3 $S/scripts/phases.py confirm practice --folder docs/results/rehearsal
```

### Stage 4: Create the real accounts

Follow [accounts on the real host](../../../../../../docs/planning/plan.md#accounts-on-the-real-host) in the plan. It has the names, what each runs, and the two commands: one creates them one at a time, the other proves they are kept apart. The owner runs both. They are local Mac accounts, not Entra ones. They haven't been run on a real host yet.

**Go on when:** none of the four is an administrator, and none can list the owner's home folder or another account's. Then finish Gate 0 in the plan, and `phases.py confirm harden`.

### Stage 5: Build and attack the envelope

**Not built. Stop here unless both of these are true:**

1. A fixed OpenShell release, 0.1.13 or later, has a driver for this computer. `trial_vm.py ready` prints whether the newest one does. Check its [security reports](https://github.com/ai-openshell/openshell/security/advisories) too.
2. The setup scripts for the real host have been written and reviewed. The practice scripts must not be used in their place.

If the first isn't true, ask the stage 5 question. When both are, follow [stage 1 of the plan](../../../../../../docs/planning/plan.md#stage-1-prove-the-envelope), under `agenthost`. There is no agent and no real key yet.

**Go on when:** every Gate 1 test has passed. Then `phases.py confirm build` and `phases.py confirm test`. It refuses `build` for as long as that phase is marked not built.

### Stage 6: Add the agent

Follow [stage 2 of the plan](../../../../../../docs/planning/plan.md#stage-2-first-agent). In short:

1. Build the agent's image and load it: [installing the agent](installing-the-agent.md).
2. Start the request checker under `agentrelay` and the model under `agentmodel`, with one command: [start it](../../../../../../docs/guides/local_model.md#start-it).
3. Pass Gate 2 with a made-up key, and only then with the real one.
4. Give the agent a made-up project, then a public one, with the `delegating-code-to-agents` skill.

**Go on when:** Gate 2 has passed and a real, harmless task was useful. Then `phases.py confirm work`. Use it for two weeks before adding anything.

### Stage 7: Reach it from outside

The tunnel, sign-in and Guard are tested separately in stage 3. **Joining them to the agent isn't built.** The plan is in [remote access](../../../../../../docs/guides/remote_access.md).

**Go on when:** the owner gets in from their phone, and everyone else is refused. Then `phases.py confirm remote`.

### Stage 8: Look after it

- After any update or change, run every test again.
- Once a month, read the security reports for OpenShell and the agent: [looking after it](looking-after.md).
- Practise the emergency stop. If it ever fails, shut down the Mac.

## If something fails

1. Stop. Don't start the next step.
2. Read the last lines and say in plain words what they mean. Check [lessons](../../testing-agent-sandboxes/references/lessons.md): it may have happened before.
3. Fix the cause, never the test or its record.
4. Run that test again, then those built on it.
5. Add what was learned to the lessons.

If the agent misbehaves, stop it first: `python3 scripts/stop_agent.py ACCOUNT`. This script is in the project's own `scripts` folder.

## Finished

The computer is set up when stages 1 to 6 are confirmed, and stage 7 too if the owner wants remote use. Tell the owner:

- what passed, what wasn't tested and what they chose to leave open
- which programs and accounts are now on the Mac, and how to remove each
- whether to remove the practice setup: `trial_vm.py remove`, then delete the `agenttest` account. Ask first
