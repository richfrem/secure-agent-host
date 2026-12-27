# Status

**Updated**: 2026-12-26 · **Phase**: practice run. The real build hasn't started

One line for each piece of work. Move a line when its state changes, and add the date when it is done. Steps and gates are in the [plan](plan.md).

![Rehearsal progress](rehearsal/progress.png)

Green means a practice test passed, not that it's safe for real use. For the latest result of every test: `sh scripts/run_tests.sh --list`.

## In progress

Nothing. Joining the Guard to Tailscale and the gateway is next.

## Waiting for the owner

- [ ] Confirm decision [0002](../architecture/decisions/0002-review-fixes.md): the request checker, a clean trial VM and no start when a check fails
- [ ] Choose how to force MFA at every sign-in, before the real build. Conditional Access is paid and can insist on a passkey. Per-user MFA is free and can't
- [ ] Confirm the design's [proposed answers](../architecture/design.md#2-answers-to-the-open-tensions)

## To do, in order

- [ ] Join the Guard to Tailscale and the gateway
- [ ] Check and harden the host Mac and the routers: [plan, stage 0](plan.md#stage-0-discover-then-harden)
- [ ] Create the four accounts on the real host with `agent_accounts.py`. Built and tested with pretend accounts only
- [ ] Start the model and the request checker in their own accounts with `start_model.py` ([0013](../architecture/decisions/0013-model-server-and-its-key.md)). Tested with a pretend model and no other accounts
- [ ] Write the other setup scripts for the real host, with its [four accounts](plan.md#accounts-on-the-real-host). The practice scripts must not be reused as they are
- [ ] Prove the real envelope, with no agent and no real keys: [plan, stage 1](plan.md#stage-1-prove-the-envelope)
- [ ] First agent, Hermes with a local model: [plan, stage 2](plan.md#stage-2-first-agent)
- [ ] Direct chat with the local model, from a small VM of its own ([0011](../architecture/decisions/0011-two-ways-to-the-model.md)). First prove that the gateway can show a page from inside a VM
- [ ] Before remote access: MFA enforced by Entra, the Guard's own account, and a designed link from the Guard to the gateway

## Blocked

- **The real envelope, on a Mac.** The design needs OpenShell 0.1.13 or later, because 0.1.12 has two critical flaws. But 0.1.12 is the last release with a ready-made Mac VM driver (checked 2026-12-24), so it is for the rehearsal only. Stage 1 waits for a driver in a fixed version: check the [releases](https://github.com/ai-openshell/openshell/releases). If it takes too long, use the [fallback](../architecture/design.md#if-stage-1-fails). **Hermes waits for this too**, apart from the rehearsal tests in a container and practice VM ([0008](../architecture/decisions/0008-hermes-compatibility-test.md)–[0010](../architecture/decisions/0010-hermes-in-openshell-practice-vm.md))

## Done

| Date | What |
| :--- | :--- |
| 2026-12-26 | The [end-to-end guide](../plugins/agent-sandbox/.apm/skills/building-secure-agent-environments/references/setting-up-end-to-end.md) for a new computer. Its later stages say what isn't built |
| 2026-12-26 | Decided: four separate accounts on the real host ([0012](../architecture/decisions/0012-four-accounts.md)) |
| 2026-12-26 | The Guard no longer refuses me after I type my password at Microsoft. All my tests repeated |
| 2026-12-26 | Work in and out: only the chosen folder is sent, and a file with hidden characters that could disguise code is blocked until I approve it |
| 2026-12-26 | Written down, not built: [two ways to use the local model](../architecture/decisions/0011-two-ways-to-the-model.md), both through the supervisor and the request checker |
| 2026-12-26 | The real Hermes inside the practice VM does three small jobs with a local model, through the supervisor and our request checker. With the relay stopped, it can't work ([0010](../architecture/decisions/0010-hermes-in-openshell-practice-vm.md)). Rehearsal only |
| 2026-12-25 | The real Hermes, alone in a sealed container, does four small jobs through our checker ([0009](../architecture/decisions/0009-hermes-test-changes.md)). Without OpenShell or the Guard |
| 2026-12-25 | Everything together: a small harmless script does one job inside the VM, from project to reviewed patch |
| 2026-12-25 | Join 5: files go into the VM and come back as a reviewed patch |
| 2026-12-25 | A small stand-in agent, not Hermes, does three jobs with the tiny model through our checker |
| 2026-12-25 | The findings of the second review fixed, and the owner's tests repeated |
| 2026-12-25 | Written down, not built: [how the agent gets into its VM](../architecture/technology_architecture.md#how-the-agent-gets-into-its-vm) |
| 2026-12-25 | Chosen: a local model first, with Hermes Agent ([0007](../architecture/decisions/0007-local-model-and-hermes.md)). Neither is installed. A guide and script to choose or switch the agent |
| 2026-12-25 | Join 4: the VM reaches the model only through our relay ([0006](../architecture/decisions/0006-model-relay.md)) |
| 2026-12-25 | The Guard with the real Entra: lets the owner in, refuses an account without the role |
| 2026-12-25 | Checks for keys and household details before each commit, script scans in the regression, and the same scans on GitHub |
| 2026-12-25 | Test chooser, test log and the full regression |
| 2026-12-25 | The findings of the code audit fixed, apart from what is listed above |
| By 2026-12-25 | The VM joined to the network rules, a tiny model and a made-up key |
| By 2026-12-25 | Each part tried alone: VM, model, request checker, sign-in, work in and out, Guard, tunnel, stop script |
