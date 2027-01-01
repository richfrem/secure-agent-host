# Architecture on One Page

**This is the design, not what is built.** What has been tested so far is in the [progress picture](docs/results/rehearsal/progress.png). If this page disagrees with a file in [architecture/](architecture/README.md), that file wins.

![The whole design](architecture/diagrams/overview.png)

## The idea

Any AI agent can be tricked by what it reads. So the agent is treated as untrusted and locked in its own VM. Everything that decides what it may do, and every real key, stays outside that VM.

## Four zones

| Zone | Holds |
| :--- | :--- |
| **Zone 4: External** | The internet, Tailscale, Microsoft Entra and the home network |
| **Zone 2: Management** | The controls: the Guard (way in), OpenShell (VM, rules, log and way out) and the request checker (the only way to the model) |
| **Zone 3: Sandbox** | The VMs, with the agent inside one |
| **Zone 1: Restricted** | My own files, passwords and the local model |

## Why it is arranged this way

Read this before suggesting a change. Zones say how much something is trusted and what it is for. They don't say where it runs.

| Choice | Why | If it were changed |
| :--- | :--- | :--- |
| **The local model is in zone 1, with my files** | It is something to protect, not a control. It runs on my computer and sees everything it is asked | In zone 2 it would sit beside the controls, not behind them. A flaw in the model server would then be next to the rules and keys |
| **The supervisor and the request checker are in zone 2** | They stand between the agent and what I protect | In zone 3 the agent could change them. In zone 1 a break-in there would be next to my files |
| **A model request passes both, in that order** | The supervisor checks where a request goes. The request checker checks what is in it | Without the supervisor, a VM could go anywhere. Without the checker, a request could carry another key, or ask the model provider to fetch an address |
| **The request checker is separate from OpenShell** | It alone holds the model's real key | An attacker who broke into OpenShell would get the key too |
| **The agent has no path to my files, only a copy** | A copy is all it needs | A tricked agent could read or change the originals |
| **Direct chat has a VM of its own** | The supervisor only guards what leaves a VM | A chat page outside a VM would skip the supervisor |

## What hosts what

**The computer** → a separate account that isn't an administrator → **OpenShell** → a small Linux VM → **Hermes**, the agent.

The local model runs on the computer, outside the VM. A model is only a large file, so it needs a **model server**: a program that loads it and answers requests. This design supports two explicitly approved, authenticated local model servers selected by host capability profile in `architecture/baseline.json` with no automatic fallback ([0013](architecture/decisions/0013-model-server-and-its-key.md), [0015](architecture/decisions/0015-authenticated-inference-profiles.md)): **Splash** on Apple M3+ Macs, and **`llama-server`** (`llama.cpp`) on earlier Apple Silicon Macs (development) and Linux hosts. Plain Ollama is not approved because it lacks native local API authentication. The model server can't be reached from the network. For the **production MicroVM target** (Linux with KVM via `ai-openshell/packages`), Podman only builds the package that OpenShell loads into the VM and never runs the agent. For **controlled Apple Silicon integration trials** only, `openshelld` uses the Podman driver ([0014](architecture/decisions/0014-upstream-openshelld-podman-trial.md)). [How the agent gets into its VM](architecture/technology_architecture.md#how-the-agent-gets-into-its-vm) shows each step.

## In and out

**My way in:** my device → Tailscale → Nginx, which asks oauth2-proxy whether I'm signed in through Entra with the owner role → OpenShell gateway → supervisor → VM. Approvals happen only at the host, never remotely.

**The agent's way out:** VM → OpenShell supervisor → the model or an approved site. The supervisor checks and logs each request, and blocks anything else. A model request then goes through the request checker, which refuses content it doesn't recognise and adds the real key. It is the only part that holds that key.

**Notes and backups:** the host fetches the agent's documents on a timer, checks them, and keeps daily backups. The agent has no shared folder and can't start a transfer ([0019](architecture/decisions/0019-persistent-assistant-and-owner-workspace.md)).

**Two ways to use the model:** through the agent, or by direct chat from a small VM of its own. Both go through the supervisor and the request checker ([0011](architecture/decisions/0011-two-ways-to-the-model.md)).

## Skills that set it up and run it

They are in one plugin, [`secure-agent-host`](plugins/secure-agent-host/README.md), and run on the computer, never in the agent's VM. The installed controls never depend on a skill ([0021](architecture/decisions/0021-where-scripts-live.md), [0029](architecture/decisions/0029-one-plugin.md)).

| Part of the design | Skill |
| :--- | :--- |
| The computer itself | `hardening-mac-hosts` |
| The sandbox and its controls | `building-agent-sandboxes`, `testing-agent-sandboxes`, `running-agent-sandboxes` |
| My way in | `running-agent-sandboxes` |
| Code sent to the agent and back | `delegating-code-to-agents` |
| Notes and backups | `exporting-and-backing-up-hermes` |
| My library of ideas and research, in zone 1 | `managing-digital-brain` |
| Skills that run inside the agent | `authoring-hermes-skills` |

## Names that are easy to mix up

| Name | What it is |
| :--- | :--- |
| **Model** | The brain. Text in, text out. It can't do anything by itself |
| **Agent** | The worker. A program that asks the model what to do, then runs tools |
| **VM** | The locked room the agent runs in. It has no network interface |
| **OpenShell gateway** | Manages the VMs, and keeps the rules and keys, but never the model's real key |
| **OpenShell supervisor** | The VM's only way out, over a private channel |
| **Request checker** | Our own program outside the VM. The only way to the model, and the only part that holds the model's real key |
| **Guard** | Nginx and oauth2-proxy together: the front door for me, not for the agent |

The full list is in [terminology.json](architecture/terminology.json).

## Known limits

- Rules, keys and logs all depend on OpenShell and one Mac account. One serious flaw there could defeat them together.
- If the Mac itself is taken over, none of this helps, so [the Mac is hardened too](architecture/host_hardening.md).
- An approved cloud model sees everything the agent sends it.

## Read more

| Question | File |
| :--- | :--- |
| Why does this exist? | [intent.md](architecture/intent.md) |
| What can go wrong, and what stops it? | [threat_model.md](architecture/threat_model.md) |
| How do the machines and networks fit together? | [technology_architecture.md](architecture/technology_architecture.md) |
| Which products, and why? | [technology_matrix.md](architecture/technology_matrix.md) |
| Everything else, in reading order | [architecture/](architecture/README.md) |
