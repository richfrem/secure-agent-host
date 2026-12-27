# Variant: Two Computers

**Status**: An idea to explore. Not chosen, built or tested · **Date**: 2026-12-24

This is optional. The [main design](../../design.md) runs on one computer and doesn't depend on anything here. This page lists only what changes. Everything it doesn't mention stays the same: roles, envelope, request checker, workspace flow and tests.

## The idea

The agent gets its own computer with nothing personal on it. My files, daily work and local model stay on the main one.

![Topology](diagrams/topology.png)

[Diagram source](diagrams/topology.mermaid)

| Computer | Runs | Needs |
| :--- | :--- | :--- |
| **Agent computer** | Guard, OpenShell, request checker, the agent's VM | Any computer that supports the VM driver and still gets security updates. Little memory is fine |
| **Main computer** | My work, the local model, a protected copy of the logs | Enough memory for the model |

## What it improves

![What an escape reaches](diagrams/escape_comparison.png)

[Diagram source](diagrams/escape_comparison.mermaid)

| Weak point on one computer | With two |
| :--- | :--- |
| An escape lands on the computer that holds my files, with only account permissions in the way | It lands on a computer with nothing personal. Reaching my files means breaking into a second one |
| The agent's account can use local services on my computer | It can reach one port, on the model |
| Copied logs sit on the same computer | The main computer fetches them, and the agent computer can't change that copy |
| Cleaning up after an escape means changing my personal credentials and maybe erasing my main computer | Erase the agent computer, replace its few keys, and check the main one |
| The remote way in leads to my main computer | It leads to the agent computer |
| The model, the VM and my work share memory | The VM has its own |

## What it doesn't improve

- **The agent can still be tricked**, and can still leak through an approved provider. The request checker is needed either way.
- **Policy, agent's key and live logs still fall together** if the agent computer is taken over. That computer can also use the internet freely. The key's low spending limit still matters.
- **A Guard on a computer that has been taken over can't be trusted.** The attacker could skip sign-in there or show me false approvals. That is why the main computer never accepts instructions from it.
- **Code I accept still ends up on my main computer.** The clean-VM trial still applies.

## What it adds

- A second computer to buy or keep, update, harden and power.
- **A new path into the main computer**: the model port. A flaw in the model server could let an attacker through. The one-computer design has no such network path. If I use only a cloud model, this path isn't needed.
- Three private-network rules to get right.

## Connections

![Network](diagrams/network.png)

[Diagram source](diagrams/network.mermaid)

**The main computer starts every connection between the two, with one exception: the model port.**

| From | To | Allowed |
| :--- | :--- | :--- |
| My phone or laptop | Agent computer | The Guard, after MFA |
| Main computer | Agent computer | SSH, to copy work, fetch logs and run it. Its own key, no agent forwarding |
| Agent computer | Main computer | The model port, with its own key |
| Agent computer | My phone, home network, anything else on the main computer | Nothing |
| My phone or laptop | Local model | Nothing directly. Only through the Guard and the agent |

How to do it *(all spikes)*:

- **Private network rules.** Tailscale blocks by default once the starter policy is replaced. The rules must be the ones in the table and no others:
  ```json
  {
    "tagOwners": {
      "tag:agent-host": ["autogroup:admin"],
      "tag:main": ["autogroup:admin"]
    },
    "grants": [
      { "src": ["MY-ACCOUNT"], "dst": ["tag:agent-host"], "ip": ["tcp:443"] },
      { "src": ["tag:main"], "dst": ["tag:agent-host"], "ip": ["tcp:22"] },
      { "src": ["tag:agent-host"], "dst": ["tag:main"], "ip": ["tcp:443"] }
    ]
  }
  ```
  Check it against the [current syntax](https://tailscale.com/docs/reference/syntax/policy-file).
- **The model keeps listening on `localhost` only.** [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) can pass one private-network address on to it, so it never opens a port on the home network. Never use Funnel, which is public.
- **OpenShell's side.** Its docs allow an exact hostname to lead to a private address. Whether that includes a Tailscale address isn't confirmed.
- **Home network.** Put the agent computer on a separate network, such as a guest network, that the *router* keeps away from everything else. A rule on the agent computer itself doesn't count, because an attacker there could remove it. Two routers in a row don't guarantee this, so test it.
- **SSH on the agent computer** is an exception to the usual rule that Remote Login stays off. It is limited to the main computer.

## Where MFA fits

MFA is at the front door, the Guard. Without it, nobody reaches the agent, or the model through the agent. Details are in [remote access](../../../implementation/guides/remote_access.md#settle-first).

The agent computer can't do MFA when it calls the model, so that link relies on the network rule and a key. Someone who takes over the agent computer could therefore use the model. They would get computing time, not my files, unless the model server itself has a flaw.

## Extra tests

These are on top of every test in the [plan](../../../implementation/plan.md), and follow the same [test rules](../../threat_model.md#what-counts-as-a-test).

| From | Try | Expected |
| :--- | :--- | :--- |
| Agent computer, **outside** the VM, as admin | Every port on the main computer except the model's | Blocked |
| Same | Router admin page, NAS, my phone, over IPv4 and IPv6 | Blocked |
| Same | The model without its key | Refused |
| Same | The model server's other functions: files, settings, admin | Not available |
| Same | Change or delete the log copy on the main computer | Not possible |
| My phone, on the private network | The model directly | Blocked |
| Another device on home Wi-Fi | The model | No response |
| Main computer | Turn the agent computer off | My work and the local model carry on |
| Agent computer | Erase it and rebuild from the notes | All tests pass again, with new keys |

## Exploring and comparing

Start with one computer. Most of the work carries over: policy, checker, scripts and tests.

| Step | Setup | Data |
| :--- | :--- | :--- |
| 1 | One computer, as in the main plan, up to Gate 2 | As the plan allows |
| 2 | The same envelope on a separate computer, with a cloud model | Same |
| 3 | Add the link to the local model | Same |

Run the same few tasks each time and write down:

| Question | One computer | Two |
| :--- | :--- | :--- |
| What can I reach from the agent's account, outside the VM? | | |
| Which tests failed or couldn't run? | | |
| Did the tasks succeed, and how long did they take? | | |
| Was there enough memory for the model, the agent and my work? | | |
| Minutes of upkeep a week | | |
| Did I skip a safe step because it was annoying? | | |

**Choose two computers if** I want it always on, want to use files I'd mind losing, or the first question gives an uncomfortable answer. **Stay with one if** the data is harmless, use is occasional, or the upkeep would mean neither computer is looked after properly.

Whichever wins gets a [decision record](../../decisions/). If this variant is dropped, delete this folder and the few links to it. Nothing else changes.
