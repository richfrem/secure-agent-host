# 0013: Splash runs the local model, with a new key at every start

**Status**: Chosen by the owner. Not tested on the real host · **Date**: 2026-12-26 · **Adds to**: [0006](0006-model-relay.md), [0007](0007-local-model-and-hermes.md) and [0012](0012-four-accounts.md)

## Context

0006 left open how the request checker gets the model's key when it starts. The model server has to know the same key. The practice runs used Ollama, which asked for no key, so any program on the computer could use the model without the checks.

## Decision

1. **Splash runs the local model.** It is a model server for Apple silicon, like Ollama, and it can require a key. Which model it runs is still open.
2. **I start both with one command**, `scripts/start_model.py`, after each restart of the computer. It runs Splash as `agentmodel` and the request checker as `agentrelay`.
3. **The key is new at every start.** The command makes it and hands it to those two programs only, through a pipe. It is never saved, printed or put on a command line. The checker's own pass is made the same way.
4. **Splash gets the key as a start-up setting (`SPLASH_API_KEY`)**, because it has no safer way to take one. macOS hides these settings from other standard accounts, and the command checks that each time. 0006 still holds for the request checker, which reads its key from the pipe.
5. **If any check fails, both are stopped.**

## Options not chosen

- **Start by itself, with the key saved on disk.** More convenient, but leaves a key file to steal, and the model runs without me choosing it.
- **Ollama.** Widely used, but it asked for no key.
- **A private socket in place of a port.** Splash can do this, and then no other account could even connect. It needs a change in the request checker and careful folder rights. Worth another look if the port ever becomes a problem.

## Consequences

- After a restart, the agent can't use the model until I run the command.
- An administrator can still read the key from a running program. That is true of any key.
- Splash is young: its first release was in September 2026. Check its releases and advisories before each update.
- OpenShell must be given the checker's new pass at every start. **Not built yet**, because the real OpenShell is blocked.
- **To prove first:** that Splash can use the graphics chip from an account that isn't signed in at the screen.
