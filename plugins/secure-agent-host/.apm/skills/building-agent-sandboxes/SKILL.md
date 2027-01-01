---
name: building-agent-sandboxes
description: "Guides building, configuring and looking after the locked VM and guarded exits around an untrusted AI agent on a Mac: choosing the model and agent, installing, provisioning, first settings, upgrades and rule changes. Much of the real build is a plan and isn't built. Use when setting up a new computer, creating, resizing, rebuilding or upgrading the agent's sandbox, choosing or switching the agent, or changing which sites it may reach. Not for tests or the practice run (use testing-agent-sandboxes), starting and stopping (use running-agent-sandboxes) or moving projects (use delegating-code-to-agents)."
---

# Building Agent Sandboxes

The guide to building the sandbox. It holds little code: installing and provisioning use the project's programs.

**Needs the `secure-agent-host` project** for a real build. **Status: draft.** The real envelope isn't built. Say so, follow the project's plan and its gates, and don't make up commands.

## Contents

[Constraints](#constraints) · [Quick start](#quick-start) · [Workflow](#workflow) · [Verification](#verification) · [References](#references)

## Constraints

- Never use real keys or personal files. A pass isn't a security approval.
- **Explain before asking.** Before the owner installs anything or creates an account, say what it is, why to trust it and how to undo it. The `testing-agent-sandboxes` skill has `explain.py NAME` for this. Then wait for a yes.
- **Never assume a model or an agent.** Ask, with [choosing-an-agent.md](references/choosing-an-agent.md) and today's facts.
- The owner types passwords and keys, and applies anything that changes a security limit.
- Never weaken a macOS security setting or open a router port.
- Never write real results, addresses, device names or keys into a repository.

## Quick start

```bash
python3 scripts/compare_agents.py             # facts about candidate agents
python3 scripts/openshelld_profile.py --help  # write and check OpenShell's settings
```

## Workflow

1. **A new computer:** lead the owner through [setting-up-end-to-end.md](references/setting-up-end-to-end.md), one question at a time. Stop at a gate that fails.
2. **Choosing:** [choosing-an-agent.md](references/choosing-an-agent.md), then [installing-the-agent.md](references/installing-the-agent.md).
3. **Proving it:** hand over to `testing-agent-sandboxes`. Building proves nothing.
4. **Afterwards:** [looking-after.md](references/looking-after.md). After any change, test again.

## Verification

Say what was built, what was tested by `testing-agent-sandboxes`, and what was not.

## References

- [setting-up-end-to-end.md](references/setting-up-end-to-end.md): the whole job, with the questions to ask
- [choosing-an-agent.md](references/choosing-an-agent.md): choose the model and agent, or switch
- [installing-the-agent.md](references/installing-the-agent.md): how the agent is pinned, built and loaded, a plan
- [looking-after.md](references/looking-after.md): upgrades and rule changes, a plan
