# 0011: Two ways to use the local model, both through the same checks

**Status**: Chosen by the owner, apart from the proposed part below. Not built or tested · **Date**: 2026-12-26 · **Adds to**: [0006](0006-model-relay.md)

## Context

I want to use the local model from my other devices in two ways: through the agent, and by chatting with the model directly. The model stays in zone 1 with my files. Nothing may reach it except through the OpenShell supervisor and the request checker.

The supervisor only guards traffic that leaves a VM. So a chat page that runs straight on the computer would skip it.

## Decision

1. **Through the agent:** my device → Tailscale → Guard → OpenShell gateway → agent's VM → supervisor → request checker → local model.
2. **Direct chat:** the same path, with a small chat VM in place of the agent's VM. It holds only a chat page. It has no agent, no tools, no files of mine and no access to any site.
3. **The model never gets an address that my devices or a VM can reach.** Only the request checker talks to it.
4. **The request checker is drawn on its own in zone 2**, outside the OpenShell segment. It is our own program, and it must not run in OpenShell's account ([0006](0006-model-relay.md)).

## Proposed, not decided

On the real host, the model server gets its own Mac account that isn't an administrator. It stays in zone 1. A flaw in the model server then wouldn't open my files.

## Options not chosen

- **A chat page behind the Guard, with no VM.** Simpler, but it skips the supervisor.
- **A chat page inside the agent's VM.** One VM less, but an agent that was tricked could read or change my chats.
- **Opening the model to my devices through Tailscale.** Skips every check.

## Consequences

- One more VM to run, update and test. It uses memory only while it is on.
- The chat VM gets the same tests as the agent's VM before it is used.
- **To prove first:** whether the gateway can show me a web page that runs inside a VM. If it can't, this decision needs another look.
- **Still open:** which chat page to use, whether chats are kept, and a separate pass for the chat VM, so either one can be stopped alone. The relay knows only one pass today.
