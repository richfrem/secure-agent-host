# 🛡️ Secure Agent Host: a safe place to run a self-hosted AI agent

> Run a capable AI agent on a personal computer without giving it the computer.

The worked example is a Mac with Apple silicon. The pattern isn't tied to one Mac, and [much of it applies to other systems](architecture/technology_architecture.md#6-using-another-platform).

It has four aims:

1. **Protect the computer** from everyday threats such as malware, phishing, theft and network attacks, with or without an agent.
2. **Let me connect securely** from anywhere.
3. **Keep everyone else out.**
4. **Contain the agent**, whether its model is local or in the cloud.

Any AI agent can be tricked by what it reads. So this project doesn't try to find a trustworthy agent. It builds a secure envelope around one, on the assumption that the agent will eventually be hijacked.

**The envelope** is everything wrapped around the agent to contain it: its own VM, one guarded way out, keys kept outside, and my review of its work. The envelope is what this project builds. The agent inside can be swapped.

**Status**: working on a development Mac, with a local model. Not ready for real keys or sensitive work, because the sandbox there isn't the MicroVM the design calls for. [What is open](docs/planning/status.md) · [what was rehearsed](docs/testing/rehearsal_guide.md).

![The whole design](architecture/diagrams/overview.png)

This is the design, explained in [ARCHITECTURE.md](ARCHITECTURE.md). What has been tested is in the [progress picture](docs/results/rehearsal/progress.png).

### The whole trip, from sign-in to result

![Sequence: getting in, giving a task, calling the model, getting the result](architecture/diagrams/flow_end_to_end.png)

The sign-in part in more detail: [signing in through the Guard](architecture/diagrams/flow_guard_sign_in.png).

### How the agent gets into its VM

Podman builds the image, then it is copied into a new OpenShell VM. The agent is never installed inside a running VM. This is the design, not built yet: [the steps](architecture/technology_architecture.md#how-the-agent-gets-into-its-vm).

![Sequence: pin a release, build it in Podman, copy it into a new VM, test it](architecture/diagrams/flow_agent_install.png)

All diagrams are listed in [architecture/](architecture/README.md#diagrams).

## How it works

- **Separate VMs.** The agent runs in its own small virtual machine, not on the computer itself.
- **One way out.** The agent can't reach the model or any site directly. OpenShell's supervisor checks and logs every request, and blocks everything that isn't approved.
- **One way in, for me only.** A private tunnel, then sign-in with a second proof. No port is open to the internet.
- **No real keys.** The agent sees placeholders. Real keys are added outside its VM. The model's key is held only by a small relay.
- **Work on a copy.** I review the agent's changes before they reach my files.
- **Tested by attack.** A failed security test blocks use.

## What it uses

| Part | Choice |
| :--- | :--- |
| Envelope | [OpenShell](https://github.com/ai-openshell/openshell) with its MicroVM driver |
| Way in | Tailscale, then Nginx with oauth2-proxy and a Microsoft Entra sign-in |
| First agent | [Hermes Agent](https://github.com/NousResearch/hermes-agent) with a local model. Chosen and [pinned](agent/Containerfile). Runs on a development Mac, in a Podman sandbox. Not approved for real keys or sensitive work |
| Host | Any Mac with Apple silicon that can run it, in a separate macOS account |

All choices and alternatives: [technology matrix](architecture/technology_matrix.md).

## Build stages

| Stage | Goal |
| :--- | :--- |
| 0 | [Discover, then harden](docs/guides/discovery_and_hardening.md) the host and home network |
| 1 | Prove the envelope, with no agent and no real keys |
| 2 | Run the first agent, only while at the host |
| Remote access | Reach it from my phone, with everyone else blocked |
| Add-ons | Only what is needed: web reading, memory, a cloud model or other agents |

**Now** ([status board](docs/planning/status.md)): Hermes runs on a development Mac under four separate accounts, and the owner reaches it from a phone through Tailscale and Entra. Its sandbox there is a Podman container, not the MicroVM the design calls for, so **real keys and sensitive work stay blocked**. To set up a new computer, follow the [end-to-end guide](plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/references/setting-up-end-to-end.md) and the [plan](docs/planning/plan.md).

## The skills

One plugin, [`secure-agent-host`](plugins/secure-agent-host/README.md), holds the skills for setting up and running this host. They run on the owner's computer, never inside the agent's VM. Several are still drafts: the plugin's README gives each one's status.

| I want to | Skill |
| :--- | :--- |
| Check and harden the Mac | [`hardening-mac-hosts`](plugins/secure-agent-host/.apm/skills/hardening-mac-hosts/SKILL.md) |
| Set up, choose or upgrade the agent and its sandbox | [`building-agent-sandboxes`](plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/SKILL.md) |
| Test it, or do the practice run | [`testing-agent-sandboxes`](plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/SKILL.md) |
| Start, stop or reach it from my phone | [`running-agent-sandboxes`](plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/SKILL.md) |
| Have the agent work on my code, and review the changes | [`delegating-code-to-agents`](plugins/secure-agent-host/.apm/skills/delegating-code-to-agents/SKILL.md) |
| Export notes from Hermes, back it up, restore or move it | [`exporting-and-backing-up-hermes`](plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/SKILL.md) |
| Search and review my ideas and research | [`managing-digital-brain`](plugins/secure-agent-host/.apm/skills/managing-digital-brain/SKILL.md) |
| Write the skills that run inside Hermes | [`authoring-hermes-skills`](plugins/secure-agent-host/.apm/skills/authoring-hermes-skills/SKILL.md) |

## Where things are

| Path | Contents |
| :--- | :--- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | The whole design on one page. Start here |
| [architecture/](architecture/README.md) | Why, what and how: intent, vision, threats, design, technology and diagrams |
| [Two-computer variant](architecture/variants/two-computers/README.md) | Optional idea to compare: the agent on one computer, my files and the local model on another |
| [docs/](docs/README.md) | Guides, testing, results and planning, listed by what you want to do |
| [status.md](docs/planning/status.md) | What is in progress, waiting, to do and done |
| [owner_verified_acceptance_2026-12-27.md](docs/results/owner_verified_acceptance_2026-12-27.md) | Historical owner-verified security acceptance report for the `mac-apple-silicon-dev` Podman trial |
| [independent_testing_guidebook.md](docs/testing/independent_testing_guidebook.md) | Reusable, owner-operated independent testing guidebook, daily two-terminal startup workflow, and blank acceptance checklist |
| `plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_environment.py`, `scripts/owner_acceptance_test.py` | Idempotent daily startup/operations entry point and automated owner acceptance test runner |
| [plan.md](docs/planning/plan.md) | Build steps and tests |
| [rehearsal_guide.md](docs/testing/rehearsal_guide.md) | Every rehearsal step: what, why, who makes it, how to run it and how to undo it |
| [local_model.md](docs/guides/local_model.md) | What a local model server must do before the agent may use it |
| [discovery_and_hardening.md](docs/guides/discovery_and_hardening.md) | How to check the Macs and routers, then fix them |
| [persistence_and_migration.md](docs/guides/persistence_and_migration.md) | What Hermes keeps, backups, restoring, and moving to another Mac |
| [remote_access.md](docs/guides/remote_access.md) | Connecting from outside, and home router settings |
| [operational_policy_matrix.md](docs/guides/operational_policy_matrix.md) | What the agent may do |
| [operational_workflows.md](docs/guides/operational_workflows.md) | Daily use and emergency stop |
| [plugins/](plugins/secure-agent-host/README.md) | The `secure-agent-host` plugin: [the skills](#the-skills) above, with their scripts and tests |
| `scripts/`, `tests/` | The stop script, the request checker with its relay, the script that starts the model, the commit checks, and their tests |

Details of the owner's own computers, home and network are kept outside this repo.
