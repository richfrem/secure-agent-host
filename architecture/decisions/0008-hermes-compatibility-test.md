# 0008: One early test of Hermes in a temporary container

**Status**: Chosen by the owner · **Date**: 2026-12-25 · **Changes**: point 4 of [0007](0007-local-model-and-hermes.md), for this one test only

## Context

Hermes waits for the real envelope, which waits for a fixed OpenShell. But the request checker refuses any setting it doesn't know, and Hermes' real requests have never been tried. Finding a mismatch only in stage 2 would be late.

## Decision

Run Hermes once in a temporary Podman container, after the practice run's script has done its job from start to finish.

- **Question it answers**: do Hermes' requests get through our request checker to a local model, and can it do one small job?
- **What it doesn't answer**: whether anything is secure. A pass here never counts towards a gate.

Every limit must hold, or the test doesn't run:

1. Made-up files only, copied in. No shared folders, no real keys and no access to Podman itself.
2. No way out except our request checker. This is proved with a harmless container before Hermes starts.
3. An ordinary user inside the container, with no extra rights and limits on memory and processors.
4. Web page, chat, add-ons, scheduled jobs, updates and usage reports off.
5. The pinned release only, from `agent/Containerfile`.
6. The owner is present, and the container is deleted afterwards.
7. The owner is told the download size, and says yes, before anything is fetched.

## Options compared

| Option | Why not |
| :--- | :--- |
| Wait for stage 2 | Safest, but finds a mismatch late |
| Run it in the practice VM | That OpenShell version has known critical flaws |
| Run it directly on the Mac | No isolation at all |
| **Temporary container** | **Chosen.** Weaker than a VM of its own, so the limits above apply |

## Consequences

- The design doesn't change: OpenShell hosts the agent, and Podman only builds.
- A setting the checker refuses is allowed only after finding out what it does, with a test for it.
- The tiny model may be too weak for the job. If so, record the two results separately: requests got through, job not done. A bigger model is a separate choice.
