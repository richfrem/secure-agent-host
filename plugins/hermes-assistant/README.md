# hermes-assistant

Looks after what is particular to one agent product, Hermes. The host and the sandbox don't depend on it. If Hermes is replaced, this plugin is replaced with it.

| Skill | Does | Status |
| :--- | :--- | :--- |
| [`managing-hermes-data`](.apm/skills/managing-hermes-data/SKILL.md) | Sets up the owner's workspace, brings finished notes out, backs up, restores, and moves the data to another Mac | Its scripts and tests are in the skill. The timers run an installed, reviewed copy |

**Never install this plugin inside the agent's VM.** It holds the owner's side of the work.

It needs the `secure-agent-host` project on the same Mac, for the connection to OpenShell. The two Hermes extensions that run inside the sandbox stay in that project's `scripts/`, because no skill may be installed there.
