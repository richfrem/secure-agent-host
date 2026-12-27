# 0009: What the Hermes container test may use, and what the checker now allows

**Status**: Chosen by the owner · **Date**: 2026-12-25 · **Changes**: limit 1 of [0008](0008-hermes-compatibility-test.md), and one setting in the request checker

## Context

The owner wanted Hermes to do a real task as well: bundle the `plugins` folder with a skill. Limit 1 of 0008 allowed made-up files only. Hermes also sends settings that the checker had never seen.

## Decision

- **One exception to "made-up files only"**: a copy of `plugins`, only the files git tracks, and a copy of the `bundling-context` skill. Neither holds keys or private details. Nothing else is allowed in.
- **A small Podman machine of its own**, sharing none of the computer's folders. The usual one shares the home folder, so it isn't suitable. Every other limit in 0008 stays.
- **The checker allows `reasoning_effort`**, with four fixed values: `none`, `low`, `medium` and `high`. It only sets how long the model thinks first, and Hermes always sends it.
- **The checker still refuses `stream_options`**. Hermes doesn't send it when its streaming is off, so nothing needs to change.

## What else the first run showed

- **Hermes reaches out unless told not to.** With only the obvious extras off, it tried to download chat add-ons as soon as it started. The sealed container stopped it. These settings turn that off: `security.allow_lazy_installs`, `updates.check`, `model_catalog.enabled` and `plugins.auto_update_check_hours`.
- **It looks for a list of models** at several addresses before each job. The checker refuses them, and Hermes carries on.
- **Its tool for changing its own skills is refused**, because its description is nested too deeply. The jobs don't need it, so it stays refused.
- **It doesn't send a limit on the length of the answer**, even when its settings have one. The checker then counts the most allowed, 4,096 tokens, for each request.

## Consequences

- A pass shows that Hermes, our checker and a local model work together. It says nothing about OpenShell's gateway or the Guard, which aren't in this test, and never counts towards a gate.
- A real provider needs its own check of `reasoning_effort`: thinking costs money there.
- Stage 2 starts from the settings above, and checks again that Hermes tries no other address.
