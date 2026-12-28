# Design Overview

## 1. Summary

An existing agent sandbox, OpenShell, forms the envelope. It runs in its own account on the host, and starts a separate small VM for the agent (Hermes), its browser and its code. Controls outside those VMs decide what gets out and hold the real credentials.

| View | Covers |
| :--- | :--- |
| [Information systems architecture](information_systems_architecture.md) | Applications, interfaces, data and main flows |
| [Technology architecture](technology_architecture.md) | Host, settings, networks and capacity |
| [Technology matrix](technology_matrix.md) | The product for each role |

## 2. Answers to the open tensions

These are proposals for the owner to confirm.

| Tension | Proposed answer |
| :--- | :--- |
| Depth versus simplicity | One base covers five planned services. Add another only when a test shows a gap. |
| Is chat a second way in? | Start with none. Later, chat may notify and link to the Guard, but not command. |
| Where is policy enforced? | In the OpenShell supervisor, outside the agent. Its controls share one point of failure: see [topology](technology_architecture.md#1-topology). |
| How far does a quarantined model protect us? | Treat it as a bonus, not a boundary. Defer it until the envelope is proven. |
| Approve everything, or only what matters? | Free inside the sandbox. Approval for new destinations and for actions that leave it. |
| How are packages installed? | Built into the sandbox image. Runtime installs stay blocked at first. |
| Share an everyday computer, or use a separate one? | Sharing is acceptable with a separate account, starting with no sensitive data. Use a separate computer before always-on use or sensitive work. See [host hardening](host_hardening.md). An optional [two-computer variant](variants/two-computers/README.md) explores that. |

## 3. Build order

The other documents describe the full target. Build the core first, then add only what I need. Each stage is usable on its own, and its tests pass before the next one starts.

### Core

| Stage | Build | Done when |
| :--- | :--- | :--- |
| **Early test** | A throwaway try of OpenShell with one MicroVM, under a separate account. No agent, no keys, no personal files. Delete it afterwards | We know whether the base works at all. This isn't a security approval |
| **0. Discover, then harden** | A check of the host and home network, then the [baseline](host_hardening.md) against everyday threats, and a separate agent account | Its checks pass |
| **1. Prove the envelope** | OpenShell with one MicroVM. No agent, no real keys | Unapproved web and DNS requests are blocked and logged; a test key appears only as a placeholder; home network and host services are unreachable; my files can't be read |
| **2. First agent** | Hermes Agent in that VM, with a local model ([0007](decisions/0007-local-model-and-hermes.md)). Used only at the host itself, in the terminal | The request checker refuses everything the agent doesn't need, the stage 1 tests still pass with the agent running, and it completes a real task on copied, non-sensitive files |

At stage 2 the agent can reach only the local model, through the relay. The model server runs on the host, so an attack on it is an attack on the host, and the request checker still matters. So stage 2 starts with made-up or public files. Once the request checker passes its tests, it may use other non-sensitive files. It has no web browsing, remote access, chat or saved memory, and its code runs inside its own VM. The files go in and out through the [workspace flow](information_systems_architecture.md#6-workspace-flow), using one prepared image and two short scripts. The stage 1 tests become a script, which is the first version of the Red Agent.

### Add-ons, in any order

| Add-on | Add when I want to | Brings in | Must prove |
| :--- | :--- | :--- | :--- |
| **Remote access** | Use it from my phone | Native Hermes `v1.1.1` Webapp (`127.0.0.1:9120`), OpenShell authenticated ingress (`127.0.0.1:18772`), Tailscale Serve (`:443`, Funnel OFF), and the `agentguard` Guard ([0018](decisions/0018-remote-hermes-browser-access.md)) | Being on the private network isn't enough to get in; terminal/admin routes blocked (`403`) |
| **Direct chat** | Use the local model without the agent ([0011](decisions/0011-two-ways-to-the-model.md)) | A small VM with only a chat page | It reaches the model only through the supervisor and the request checker |
| **Web reading** | Let it research | Scout in its own VM, approved sites | Scout can't open a connection to the agent |
| **Separate code VM** | Run code I trust less | Exec VM with no way out | Code there can't reach the agent or its key |
| **Memory and skills** | Have it remember and reuse work | Hash checks and review | A changed file is caught at start |
| **Cloud model** | Do harder work than the local model can | A separate key with a spending limit | The request checker blocks every known way the [provider could fetch an address](technology_architecture.md#the-model-provider-as-a-way-out) |
| **Another agent** | Get something Hermes lacks | The [guide to choosing or switching](../plugins/agent-sandbox/.apm/skills/building-secure-agent-environments/references/choosing-an-agent.md) | It passes every existing test, in a new VM |
| **Chat notifications** | Get alerts in a chat app | One chat app, outbound only | Messages to it do nothing |

**Remote access** is part of the [vision](vision.md), so the project isn't finished without it. It comes after stage 2 so that nothing is reachable remotely until the envelope is proven. The rest are optional.

Add one at a time, so a failed test points to one cause.

### If stage 1 fails

In this order:

1. **Try the same OpenShell VM driver on Linux**, if only the Mac version is the problem.
2. **Wait** for OpenShell to mature, and keep using ordinary AI tools under the [rules for tools outside the envelope](host_hardening.md#27-ai-tools-outside-the-envelope).
3. **Choose another product** that keeps the same properties: a VM boundary, one filtered way out, and keys and policy outside the VM. It must pass the same tests.

NanoClaw uses containers, which is weaker isolation, so it is only for experiments with made-up data. Don't lower the standard to keep to a schedule, and don't build a custom envelope. See [decision 0002](decisions/0002-review-fixes.md).
