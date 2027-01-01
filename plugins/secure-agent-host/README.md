# secure-agent-host

The skills for setting up and running this host. They harden the Mac, run the untrusted agent, and look after what it produces. One APM package, which needs the `secure-agent-host` project on the same Mac for most of its work.

**Never install this plugin inside the agent's VM.** It holds the owner's side of the work.

| Skill | Does | Status |
| :--- | :--- | :--- |
| [`hardening-mac-hosts`](.apm/skills/hardening-mac-hosts/SKILL.md) | Checks a Mac, then fixes one thing at a time. Useful on any Mac, with or without an agent | Draft. The audit works. The accounts script is built, not yet used on a real host |
| [`building-agent-sandboxes`](.apm/skills/building-agent-sandboxes/SKILL.md) | Start here. Guides choosing, building, configuring and looking after the sandbox | Draft. The real build is mostly a plan. [What passed](../../docs/testing/rehearsal_guide.md#the-steps) in the practice run |
| [`testing-agent-sandboxes`](.apm/skills/testing-agent-sandboxes/SKILL.md) | The practice run, security and isolation checks, regression and evidence | Draft. Practice run and `evidence.py` are built |
| [`running-agent-sandboxes`](.apm/skills/running-agent-sandboxes/SKILL.md) | Sets up, starts, checks, stops, updates and moves this project's host, and covers the owner's way in from outside | Draft. Holds the start-up programs. Used on live start-up and model switches. The general [remote access plan](.apm/skills/running-agent-sandboxes/references/remote-access-plan.md) has no commands of its own |
| [`delegating-code-to-agents`](.apm/skills/delegating-code-to-agents/SKILL.md) | Gives the agent a copy of a project to work on, and checks the changes before the owner accepts them | Draft. Packing and review work. Moving files into and out of the VM isn't built |
| [`exporting-and-backing-up-hermes`](.apm/skills/exporting-and-backing-up-hermes/SKILL.md) | Sets up the owner's workspace, brings finished notes out, backs up, restores, and moves the data to another Mac | Its scripts and tests are in the skill. The timers run an installed, reviewed copy |
| [`managing-digital-brain`](.apm/skills/managing-digital-brain/SKILL.md) | Stores Personal and Research records, links and decisions in separate SQLite files | Local commands, manual and receipt-verified import, export, backup and restore |
| [`authoring-hermes-skills`](.apm/skills/authoring-hermes-skills/SKILL.md) | Creates, inspects and updates the skills inside Hermes, so their outputs flow into the owner workspace and Digital Brain | Guidance and formatting contract for in-sandbox skills |

**To install the skills for an assistant:** run `apm install` in the project's folder. It installs them for that project only.

Don't rely on a draft for a real agent. The practice run can be used now.

**Setting up a new computer?** Follow the [end-to-end guide](.apm/skills/building-agent-sandboxes/references/setting-up-end-to-end.md).

**To stop a misbehaving agent**, use [`stop_agent.py`](../../scripts/stop_agent.py). It works without a skill or an assistant.

## If a product is replaced

- **Hermes:** replace `exporting-and-backing-up-hermes` and `authoring-hermes-skills`, and the Hermes import in `managing-digital-brain`. Hermes's two add-ons run inside the sandbox, so they are in the project's `agent/` folder, not here.
- **OpenShell:** the sandbox skills depend on it.

Why this is one plugin: [0029](../../architecture/decisions/0029-one-plugin.md).

## Not skills

Three things are deliberately **not** skills:

- **Stop script**: one command that stops the agent without needing an AI assistant. Built as `scripts/stop_agent.py`, and tested in the rehearsal.
- **Emergency checklist**: one page for a misbehaving agent, malware or a stolen Mac, readable on a phone. Not built.
- **Request checker**: security software with its own tests. `scripts/request_checker.py` makes the decision, and `scripts/model_relay.py` is the only way to the model. Both work in the rehearsal, with a tiny model's format only.

The checklist must exist, and the stop script must be tested on the real host, before the first real key is used.

Results belong to the owner and are never written here. The router skill, `reviewing-home-routers`, and the key skill, `managing-keychain-secrets`, live in other repositories.
