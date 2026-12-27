# 0006: Reach the model only through our own relay

**Status**: Chosen by the owner · **Date**: 2026-12-25 · **Adds to**: part 1 of [0002](0002-review-fixes.md), by settling how the request checker connects

## Context

The request checker decides what may be sent to the model provider. The plan was to connect it through OpenShell's supervisor middleware. The rehearsal with OpenShell 0.1.12 showed two problems:

- A key the VM brings itself is passed on to the provider. A hijacked agent could use the attacker's own account there, and leave my files in it.
- Middleware never sees the `Authorization` header, so it can't stop that.

## Decision

A small relay of our own runs on the host: `scripts/model_relay.py`, with the request checker inside.

1. The VM may reach the relay, and never the provider. The relay listens only inside the host.
2. A request must show a pass. OpenShell keeps the pass, and the VM sees only a stand-in.
3. The relay checks the request, drops every header the agent sent, adds the provider's key and sends a clean copy to one fixed address.
4. The provider's key is given only to the relay. It never goes into OpenShell, a file, a command line or the environment.
5. The relay doesn't run in the agent's Mac account. An agent that escaped its VM could otherwise read the key from memory.

## Options not chosen

- **OpenShell middleware alone.** Can't see or stop the agent's own `Authorization` header. It also needs an extra library.
- **A ready-made model gateway.** Does much more than this needs, and would be one more large program holding the key.

## Consequences

- We maintain about 250 lines ourselves, a good part of them comments. They use only Python's standard library.
- If an attacker escapes the VM into the agent's account, they still can't read the provider's key or go around the checker.
- It must not run in my everyday account either, because it reads requests from an untrusted VM.
- Any program on the host that knows the pass can use the model, up to the limits. It can't learn the key.
- The limits start again when the relay restarts, so the provider's own spending limit is still needed.
- **Still open:** which account runs it (a standard account of its own is proposed), how it gets the key at start, and the real provider's format. Only the tiny model's chat format works now.
