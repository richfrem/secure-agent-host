# agent-sandbox

Looks after the untrusted agent: its VM, limits, tests and work. It depends on OpenShell, which may be replaced.

| Skill | Does | Status |
| :--- | :--- | :--- |
| [`building-agent-sandboxes`](.apm/skills/building-agent-sandboxes/SKILL.md) | Start here. Guides choosing, building, configuring and looking after the sandbox | Draft. The real build is mostly a plan. [What passed](../../docs/testing/rehearsal_guide.md#the-steps) in the practice run |
| [`testing-agent-sandboxes`](.apm/skills/testing-agent-sandboxes/SKILL.md) | The practice run, security and isolation checks, regression and evidence | Draft. Practice run and `evidence.py` are built |
| [`running-agent-sandboxes`](.apm/skills/running-agent-sandboxes/SKILL.md) | Sets up, starts, checks, stops, updates and moves this project's host | Draft. Holds the start-up programs. The skill isn't yet tried on a real task. Needs this project |
| [`transferring-agent-work`](.apm/skills/transferring-agent-work/SKILL.md) | Moves projects in and out safely | Draft. Packing and review work. Moving files into and out of the VM isn't built |

**Never install this plugin inside the agent's VM.** The practice run can be used now. Don't rely on the rest for a real agent.

**Setting up a new computer?** Follow the [end-to-end guide](.apm/skills/building-agent-sandboxes/references/setting-up-end-to-end.md).

The whole process also needs the [host-security](../host-security/README.md) plugin, and a few practice tests need this repository. `phases.py` shows any skill that isn't installed. To stop a misbehaving agent, use [`stop_agent.py`](../../scripts/stop_agent.py). It works without a skill or an assistant.
