# Status

**Updated**: 2027-01-01 · **Phase**: four-account LaunchDaemon isolation ([0012](../../architecture/decisions/0012-four-accounts.md)), Parallel keyless web search ([0017](../../architecture/decisions/0017-controlled-web-search-parallel-keyless.md)), and remote Hermes browser access ([0018](../../architecture/decisions/0018-remote-hermes-browser-access.md)) on Apple Silicon Podman trial ([0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md))

One line for each piece of work. Move a line when its state changes, and add the date when it is done. Steps and gates are in the [plan](plan.md).

![Rehearsal progress](../results/rehearsal/progress.png)

Green means a practice test passed, not that it's safe for real use. For the latest result of every test: `python3 plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/scripts/choose_tests.py --list`.

## In progress

- [Reorganising](reorganisation.md) the documents, scripts and skills. One `docs/` folder and the Hermes skill are done. The sandbox skills are split into building, testing and running ([0021](../../architecture/decisions/0021-where-scripts-live.md)); `running-agent-sandboxes` is now exercised on live bring-up and model switches. The three plugins are now one, `secure-agent-host` ([0029](../../architecture/decisions/0029-one-plugin.md)).
- Persistent assistant, workspace export and backups ([0019](../../architecture/decisions/0019-persistent-assistant-and-owner-workspace.md), proposed). Built, and tried by an assistant in a rehearsal sandbox. The timers run on the development Mac. The live sandbox still has the older settings until the owner runs the steps below.

- Keeping Linux KVM MicroVM isolation (`ai-openshell/packages`, [0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md)) and Apple M3+ Splash (`incoai/splash`, [0015](../../architecture/decisions/0015-authenticated-inference-profiles.md)) as explicitly documented production hardware targets.

## Verification snapshot of 2026-12-27, before the four accounts

Historical. Later results are under [Done](#done), and they replace some lines here: the four accounts now run, and the Guard is joined to the live Hermes.

- **`OWNER_VERIFIED` (scoped, `mac-apple-silicon-dev` Podman trial, single-account):** non-root UID/GID `1000`, `/opt/hermes` read-only write denial, autonomous workspace file creation & recovery (`owner_test.txt`, `owner_recovery.txt`), `/Users` and container socket absence, Linux hardening (zero caps, `NoNewPrivs: 1`, `Seccomp: 2`), `lo`-only networking & empty IPv4 route table, direct backend (`18001`) and external HTTPS (`api.github.com:443`) denial, relay (`18085`) `401 wrong_pass` rejection, live `llama-server 1.2.0` executable/SHA-256 & mapped `Qwen3-0.6B-Q8_0.gguf` identity, and live inference activity. Full inventory: [owner_verified_acceptance_2026-12-27.md](../results/owner_verified_acceptance_2026-12-27.md).
- **`AGENT_VERIFIED` (Podman trial, single-account):** upstream `openshelld` (`v0.1.14-pre.2`, `driver-podman`) admission controls, narrow `192.168.127.254/32` port-`18085`-only egress check, `request_checker.py` prohibited-tool (`400 bad_tool`) and unknown-field (`400 unknown_field`) rejections, and `verify_inference_runtime.py` live attestation + 11 fail-closed verifier unit tests.
- **`REVIEW_REQUIRED`:** four sensitive sandbox directories (`/.openshell/channel`, `/.openshell/channel/control`, `/run/secrets`, `/run/openshell-supervisor-ca`) report readable/writable under DAC checks while `ls` enumeration fails with `Permission denied`; requires upstream Landlock/mount review.
- **`PARTIALLY_VERIFIED`:** authentication denial audit correlation (UTC timestamps match `live-model-relay.log`, but `model_relay.py` does not log unique request IDs); Guard + Entra MFA rehearsals (real Entra, simulated backend gateway).
- **`MOCK_ONLY` / `SIMULATED`:** `tests/test_start_model.py` (Python pretend server); `tests/test_stop_agent.py` & `tests/live_test_stop_agent.py` (mocks/stubs; the second is now `check_stop_agent.py` in `testing-agent-sandboxes`); `tests/test_verify_inference_runtime.py` (synthetic verifier fixtures).
- **`UNAUTHORIZED_SUBSTITUTE` (preserved historical record, invalidated):** Dec 27 `model_relay.py` → plain Ollama `11435` live test; Dec 25–26 Ollama rehearsal runs (`model`, `hermesmodel`, `hermesvm`) do **not** verify Splash.
- **`NOT_TESTED` / `BLOCKED`:** Real Splash (`incoai/splash`, `mac-m3plus-splash`), 4-account isolation ([0012](../../architecture/decisions/0012-four-accounts.md)), Guard wired to live `openshelld` + Hermes, full-stack emergency stop, and production MicroVM isolation ([0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md) Option A).

## Waiting for the owner

- [ ] Finish the one-plugin change ([0029](../../architecture/decisions/0029-one-plugin.md)): restart the Digital Brain viewer from the new path, because it stopped showing pages when the files moved. Once merged, reinstall the import job and the export and backup timers

- [ ] Review and accept proposed decision [0028](../../architecture/decisions/0028-local-model-request-limits.md) (higher local-model chat limits in `request_checker.py` / `model_relay.py`, unit-tested, and installed on the live daemons on 2027-01-01)
- [ ] [Digital brain](digital_brain.md#implementation-status): shared `scripts/` SQLite + FastEmbed engine, 4-mode search, protected receipts, `WatchPaths` auto-ingester (paused during edits), and local `brain_web.py` are built, for owner test. Waiting on owner to review and accept proposed decisions [0023](../../architecture/decisions/0023-digital-brain-storage.md), [0024](../../architecture/decisions/0024-owner-remote-digital-brain-viewer.md) (phone access not wired), and [0027](../../architecture/decisions/0027-save-and-embed-in-one-step.md), and to coordinate VM trial / rehearsal model setup.

- [ ] Accept or change decision [0019](../../architecture/decisions/0019-persistent-assistant-and-owner-workspace.md)
- [ ] Put the new settings into the live services, then do the [acceptance session](../testing/independent_testing_guidebook.md#5-persistent-assistant-one-acceptance-session)
- [ ] Restart the Mac once and check that Hermes comes back with its data. Not tested

- [ ] Confirm decision [0002](../../architecture/decisions/0002-review-fixes.md): the request checker, a clean trial VM and no start when a check fails
- [ ] Choose how to force MFA at every sign-in, before the real build. Conditional Access is paid and can insist on a passkey. Per-user MFA is free and can't
- [ ] Confirm the design's [proposed answers](../../architecture/design.md#2-answers-to-the-open-tensions)

## To do, in order

- [ ] Make the OpenShell programs, `gateway.toml` and certificates reproducible. They exist only in the untracked `temp/` folder, so a new Mac can't be built from this repository alone
- [ ] Fix the known issues between scripts and skills ([0021](../../architecture/decisions/0021-where-scripts-live.md))
- [ ] Check memory and persona files for changes at start. Approval alone doesn't stop a hijacked agent
- [ ] Check and harden the host Mac and the routers: [plan, stage 0](plan.md#stage-0-discover-then-harden)
- [ ] On the production host: create the four accounts. Done on the development Mac only
- [ ] Start the model and the request checker in their own accounts with `start_model.py` ([0013](../../architecture/decisions/0013-model-server-and-its-key.md)). Tested with a pretend model and no other accounts
- [ ] Write the other setup scripts for the real host, with its [four accounts](plan.md#accounts-on-the-real-host). The practice scripts must not be reused as they are
- [ ] Prove the real envelope, with no agent and no real keys: [plan, stage 1](plan.md#stage-1-prove-the-envelope)
- [ ] First agent, Hermes with a local model: [plan, stage 2](plan.md#stage-2-first-agent)
- [ ] Direct chat with the local model, from a small VM of its own ([0011](../../architecture/decisions/0011-two-ways-to-the-model.md)). First prove that the gateway can show a page from inside a VM
- [ ] MFA enforced by Entra at every sign-in

## Blocked

- **Automatic 15-minute Digital Brain ingestion via installed export timer:** Confirmed on 2027-01-01 that the installed export runtime (`~/Library/Application Support/secure-agent-host/runtime/installed.json`, commit `d06a49c8`, Dec 28) has no `write_receipt` or `latest-receipt.json` logic, so the 15-minute export timer never updates `latest-receipt.json` and never triggers `local.secure-agent-host.digital-brain-ingest`. Unblocked only after merging receipt support to `origin/main` and running `workspace_schedule.py install` with owner approval.

- **The real envelope (MicroVM isolation), on a Mac.** OpenShell `v0.1.13`+ split compute drivers out of core releases into `ai-openshell/desktop` and `ai-openshell/packages`. On Apple Silicon, upstream CI builds `openshelld` with Docker and Podman drivers only—not the `libkrun` MicroVM driver. Controlled integration trials proceed on Apple Silicon with `openshelld` + Podman ([0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md)). Production MicroVM isolation waits for either a Linux KVM host (`ai-openshell/packages`) or an upstream macOS MicroVM release. **Real credentials and sensitive workloads remain blocked** until the mandatory acceptance gates in [0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md) pass.
- **Real `hermes-agent:v1.1.1` image under `openshelld` strict admission:** Hardened non-root, volume-free image (`localhost/hermes-agent:v1.1.1-hardened`) built and admitted (`PHASE: Ready`) and running on the development Mac with authenticated local inference. Only the MicroVM boundary is still missing.
- **Splash (`incoai/splash`) on earlier Apple Silicon:** Upstream Splash requires Apple M3+ on macOS 26.4+. Splash remains `NOT_TESTED` until compatible hardware is available.

## Done

| Date | What |
| :--- | :--- |
| 2026-12-31 | Switched the live development trial model to `qwen4-35b-a3b` (`Qwen4-35B-A3B-UD-Q4_K_M`, 2 SHA-256-verified shards), suppressed `reasoning_effort` in Hermes `model_overrides` to match Qwen 4's Jinja template with `--reasoning off`, added `stage_openshell_sandbox.py` for deterministic post-restart `/tmp` recovery, and verified phone chat + tool/web-search end-to-end over private Tailscale Serve |
| 2026-12-28 | Verified Remote Hermes Browser Access live on iPhone Safari ([0018](../../architecture/decisions/0018-remote-hermes-browser-access.md)): private Tailscale Serve (Funnel OFF) → `agentguard` Nginx (`worker_connections 1024`, upstream keepalive/rate-queued asset cache, zero JS rewriting) + `oauth2-proxy` (Entra MFA + `Agent.Owner`) → `agenthost` `openshell forward service` (`127.0.0.1:18772`) → native Hermes `v1.1.1` Webapp (`webapp.public_url` + `SessionTokenProvider`), with live local Qwen3 inference and Parallel `web_search` |
| 2026-12-27 | Completed ADR 0012 four-account LaunchDaemons (`agentmodel`, `agentrelay`, `agentguard`, `agenthost`), Parallel keyless web search & fetch (`web_gateway.py`, ADR 0016/0017), and 28/28 owner-verified PASS consolidated acceptance (`T00`–`T34`, zero failures) |
| 2026-12-27 | Completed live `openshelld` + `hermes-test` Podman sandbox trial using the approved narrow read-only `sandbox_runtime_path` staging mount, verified container isolation, egress denial, OCSF audit logs, lifecycle stop/restart/delete, and request-checker `web_search` refusal; documented upstream `hermes-agent` UID 0 and anonymous volume findings ([0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md)) |
| 2026-12-27 | Aligned architecture docs, diagrams, `docs/planning/plan.md`, `docs/guides/operational_workflows.md`, and `status.md` with upstream `openshelld` (schema v2) and decision [0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md); built unmodified `openshelld` for Apple Silicon Podman integration trials; added `scripts/openshelld_profile.py`, `tests/test_openshelld_profile.py`, and `tests/test_advisory_regressions.py` |
| 2026-12-26 | The [end-to-end guide](../../plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/references/setting-up-end-to-end.md) for a new computer. Its later stages say what isn't built |
| 2026-12-26 | Decided: four separate accounts on the real host ([0012](../../architecture/decisions/0012-four-accounts.md)) |
| 2026-12-26 | The Guard no longer refuses me after I type my password at Microsoft. All my tests repeated |
| 2026-12-26 | Work in and out: only the chosen folder is sent, and a file with hidden characters that could disguise code is blocked until I approve it |
| 2026-12-26 | Written down, not built: [two ways to use the local model](../../architecture/decisions/0011-two-ways-to-the-model.md), both through the supervisor and the request checker |
| 2026-12-26 | The real Hermes inside the practice VM does three small jobs with a local model, through the supervisor and our request checker. With the relay stopped, it can't work ([0010](../../architecture/decisions/0010-hermes-in-openshell-practice-vm.md)). Rehearsal only |
| 2026-12-25 | The real Hermes, alone in a sealed container, does four small jobs through our checker ([0009](../../architecture/decisions/0009-hermes-test-changes.md)). Without OpenShell or the Guard |
| 2026-12-25 | Everything together: a small harmless script does one job inside the VM, from project to reviewed patch |
| 2026-12-25 | Join 5: files go into the VM and come back as a reviewed patch |
| 2026-12-25 | A small stand-in agent, not Hermes, does three jobs with the tiny model through our checker |
| 2026-12-25 | The findings of the second review fixed, and the owner's tests repeated |
| 2026-12-25 | Written down, not built: [how the agent gets into its VM](../../architecture/technology_architecture.md#how-the-agent-gets-into-its-vm) |
| 2026-12-25 | Chosen: a local model first, with Hermes Agent ([0007](../../architecture/decisions/0007-local-model-and-hermes.md)). Neither is installed. A guide and script to choose or switch the agent |
| 2026-12-25 | Join 4: the VM reaches the model only through our relay ([0006](../../architecture/decisions/0006-model-relay.md)) |
| 2026-12-25 | The Guard with the real Entra: lets the owner in, refuses an account without the role |
| 2026-12-25 | Checks for keys and household details before each commit, script scans in the regression, and the same scans on GitHub |
| 2026-12-25 | Test chooser, test log and the full regression |
| 2026-12-25 | The findings of the code audit fixed, apart from what is listed above |
| By 2026-12-25 | The VM joined to the network rules, a tiny model and a made-up key |
| By 2026-12-25 | Each part tried alone: VM, model, request checker, sign-in, work in and out, Guard, tunnel, stop script |
