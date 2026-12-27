# 0002: Tighten stage 2 and the fallback

**Status**: Proposed, for the owner to confirm · **Date**: 2026-12-24 · **Changes**: the fallback in [0001](0001-base-repository.md). The choice of OpenShell stands

## Context

Three independent reviews by different AI models said to stop before the first real agent. They agreed on the main reasons: the model provider is a second way out, the controls share one point of failure, and accepted code can carry an attack onto the host.

## Decision

1. **The request checker is required** to pass Gate 2. Until then the agent gets made-up or public files only.
2. **Accepted code runs first in a clean VM**, without an agent, keys or network.
3. **Tests must prove the control did the blocking**, and must fail when it is switched off.
4. **Nothing starts if a check fails.**
5. **NanoClaw is no longer the fallback** for real use, because containers are weaker than VMs.
6. **The main design stays on one computer.** All three reviewers preferred a second one, at different stages. That is explored as an [optional variant](../variants/two-computers/README.md), not required.

## Not adopted

- **Requiring a second computer.** It costs money or an old computer, and more upkeep. The cost of staying on one is stated plainly in the [threat model](../threat_model.md#sideways).
- **A formal requirements catalogue and evidence records.** Too much for one person to maintain. The [test rules](../threat_model.md#what-counts-as-a-test) keep the useful part.
- **Changing `compute_driver` to `compute_drivers`.** One reviewer read older documentation. The current [runtimes page](https://docs.nvidia.com/openshell/latest/how-it-works/sandboxes/runtimes) uses `compute_driver`.

## Consequences

- We have to write and maintain a small checker, and OpenShell says its interface will change. If it can't be made to work, stage 2 stays limited to made-up or public files.
- Accepting changes takes one more step.
- On one computer, an escape from the VM can still reach the agent's key, policy and logs. These changes don't fix that.

Source, read 2026-12-24: OpenShell [supervisor middleware](https://docs.nvidia.com/openshell/latest/extensibility/supervisor-middleware).
