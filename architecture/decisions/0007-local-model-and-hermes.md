# 0007: Local model first, with Hermes as the first agent

**Status**: Chosen by the owner · **Date**: 2026-12-25 · **Replaces**: Claude Code with a paid Anthropic key as the first agent and model

## Context

The plan began with Claude Code and a paid cloud key, and left a local model for later. The owner had never been asked. Asked now, the owner wants:

- a local model first
- coding, personal help, web research and scheduled jobs
- the terminal first, and a web page later
- the fewest security problems, above all else

## Decision

1. **The local model is the first path.** A paid cloud model becomes an optional add-on.
2. **Hermes Agent is the first agent.** It starts in the terminal. Its web page, chat links and add-ons stay off until each is chosen and tested.
3. **The agent stays replaceable.** The setup skill has a [guide to choosing or switching](../../plugins/agent-sandbox/.apm/skills/building-secure-agent-environments/references/choosing-an-agent.md), with a script that reads current facts.
4. **Hermes waits for the real envelope.** The practice VM runs an OpenShell version with known critical flaws, so it must not hold a real agent. The practice run ends with a small harmless script instead.

5. **Its release is pinned, and updates are proposed, not automatic.** `agent/Containerfile` holds the exact version and fingerprint. Dependabot opens a pull request for a newer one. Copying Hermes' code into this repository, or linking to it as a submodule, was rejected: it is large, and we don't change it.

## Options compared

GitHub data read on 2026-12-25. A low count can mean less reporting, not fewer flaws.

| Agent | Published flaws | Why not first |
| :--- | :--- | :--- |
| **Hermes Agent** 1.1.1 | 4 (3 high), all fixed | **Chosen**: does all the jobs, and has a web page for later |
| Goose 1.64.0 | 4 high, all fixed | Runner-up. No web page found |
| ZeroClaw 0.9.1 | 3 (2 high), one with no fix listed | Young |
| OpenCode 2.6.7 | 4 (1 critical), all fixed | Coding only |
| IronClaw 1.4.1 | None | No code updates since November 9 |
| OpenClaw | 723 (14 critical) | Fails the owner's first priority |

## Consequences

- Hermes isn't safe by itself. Two of its flaws were in its web page and chat, and the envelope must still assume it is hijacked.
- The local model is weaker than a cloud model. It must be shown to handle Hermes' tools before we rely on it.
- An attack on the model server is an attack on the host. The agent gets its own copy of the server, with its own key.
- Nothing the agent reads goes to a model company. That holds only while no cloud model is connected.
- The request checker must be tested with what Hermes really sends. It refuses any setting it doesn't know.
- Chat stays off. WhatsApp was considered: it would skip the private network and the Guard. Hermes links to it either unofficially, which risks the account, or through a public web address, which this design forbids.
