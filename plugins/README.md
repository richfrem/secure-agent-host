# Plugins

APM packages of skills for setting up and running this host. They run on the owner's computer, never inside the agent's VM. The only files that go in are Hermes's two add-ons ([0020](../architecture/decisions/0020-hermes-files-in-one-skill.md)).

| Plugin | Looks after |
| :--- | :--- |
| [host-security](host-security/README.md) | The computer, and the owner's way in |
| [agent-sandbox](agent-sandbox/README.md) | The untrusted agent and its VM |
| [hermes-assistant](hermes-assistant/README.md) | Hermes's data: notes, backups, restoring and moving |

Three things are deliberately **not** skills:

- **Stop script**: one command that stops the agent without needing an AI assistant. Built as `scripts/stop_agent.py`, and tested in the rehearsal.
- **Emergency checklist**: one page for a misbehaving agent, malware or a stolen Mac, readable on a phone. Not built.
- **Request checker**: security software with its own tests. `scripts/request_checker.py` makes the decision, and `scripts/model_relay.py` is the only way to the model. Both work in the rehearsal, with a tiny model's format only.

The checklist must exist, and the stop script must be tested on the real host, before the first real key is used.
