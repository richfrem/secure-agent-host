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

**Status**: the main design is written, with [open questions](implementation/status.md) on remote access and the model request path. The parts are being [rehearsed on a Mac](implementation/rehearsal/rehearsal_guide.md) with made-up data. The real host isn't built.

![The whole design](architecture/diagrams/overview.png)

This is the design, explained in [ARCHITECTURE.md](ARCHITECTURE.md). What has been tested is in the [progress picture](implementation/rehearsal/progress.png).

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
| First agent | [Hermes Agent](https://github.com/NousResearch/hermes-agent) with a local model. Chosen and [pinned](agent/Containerfile). Tried in a temporary container and in the practice VM, not installed for real use |
| Host | Any Mac with Apple silicon that can run it, in a separate macOS account |

All choices and alternatives: [technology matrix](architecture/technology_matrix.md).

## Build stages

| Stage | Goal |
| :--- | :--- |
| 0 | [Discover, then harden](implementation/guides/discovery_and_hardening.md) the host and home network |
| 1 | Prove the envelope, with no agent and no real keys |
| 2 | Run the first agent, only while at the host |
| Remote access | Reach it from my phone, with everyone else blocked |
| Add-ons | Only what is needed: web reading, memory, a cloud model or other agents |

**Now** ([status board](implementation/status.md)): finishing the [rehearsal](implementation/rehearsal/rehearsal_guide.md#the-steps). Every part has passed alone, and the Guard works with the real Entra sign-in. The request checker is joined too. A small harmless script has done one job from start to finish. The real Hermes has done small jobs in a sealed container and in the practice VM, through the checker but without the Guard. To set up a new computer, follow the [end-to-end guide](plugins/agent-sandbox/.apm/skills/building-secure-agent-environments/references/setting-up-end-to-end.md). The real build then starts at stage 0 of the [plan](implementation/plan.md).

## Where things are

| Path | Contents |
| :--- | :--- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | The whole design on one page. Start here |
| [architecture/](architecture/README.md) | Why, what and how: intent, vision, threats, design, technology and diagrams |
| [Two-computer variant](architecture/variants/two-computers/README.md) | Optional idea to compare: the agent on one computer, my files and the local model on another |
| [status.md](implementation/status.md) | What is in progress, waiting, to do and done |
| [OWNER-VERIFIED-ACCEPTANCE-2026-12-27.md](docs/testing/OWNER-VERIFIED-ACCEPTANCE-2026-12-27.md) | Historical owner-verified security acceptance report for the `mac-apple-silicon-dev` Podman trial |
| [INDEPENDENT-TESTING-GUIDEBOOK.md](docs/testing/INDEPENDENT-TESTING-GUIDEBOOK.md) | Reusable, owner-operated independent testing guidebook, daily two-terminal startup workflow, and blank acceptance checklist |
| `scripts/start_environment.py`, `scripts/owner_acceptance_test.py` | Idempotent daily startup/operations entry point and automated owner acceptance test runner |
| [plan.md](implementation/plan.md) | Build steps and tests |
| [rehearsal_guide.md](implementation/rehearsal/rehearsal_guide.md) | Every rehearsal step: what, why, who makes it, how to run it and how to undo it |
| [local_model.md](implementation/guides/local_model.md) | What a local model server must do before the agent may use it |
| [discovery_and_hardening.md](implementation/guides/discovery_and_hardening.md) | How to check the Macs and routers, then fix them |
| [remote_access.md](implementation/guides/remote_access.md) | Connecting from outside, and home router settings |
| [operational_policy_matrix.md](implementation/operations/operational_policy_matrix.md) | What the agent may do |
| [operational_workflows.md](implementation/operations/operational_workflows.md) | Daily use and emergency stop |
| [plugins/](plugins/README.md) | Skills for setting up and running this host. Start with `building-secure-agent-environments`, which guides the whole process. Its practice run and the Mac audit are in use. The rest are drafts or stubs |
| `scripts/`, `tests/` | The stop script, the request checker with its relay, the script that starts the model, the commit checks, and their tests |

Details of the owner's own computers, home and network are kept outside this repo.
