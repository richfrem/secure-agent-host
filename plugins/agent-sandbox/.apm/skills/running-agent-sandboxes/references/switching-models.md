# Switching the Live Model

For the four-account services. `PROJECT/` is the project's folder. What has been proven so far: see [Proven and still open](#proven-and-still-open).

## Contents

[Before](#before) · [Where the model is named](#where-the-model-is-named) · [Trial](#trial-before-switching) · [Switch](#switch) · [Check](#check) · [If it fails](#if-it-fails) · [Proven and still open](#proven-and-still-open)

## Before

- Get the owner's yes for the model **and** the server. A new model is not approval of a new server. Only backends in `PROJECT/architecture/baseline.json` are allowed, and each must ask for a key.
- A model's publisher saying it "fits" says nothing about fitting beside the running VMs. Check free memory and swap with everything that will be running.
- Hermes needs a context of at least 64,000 tokens.
- Download to `~/models/NAME`, and compare the SHA-256 with the publisher's.

## Where the model is named

Change all of these together, on a branch:

| File in the project | What |
| :--- | :--- |
| `scripts/install_four_account_daemons.py` | Model file, folder, name, SHA-256, server flags, and the name the request checker allows |
| `scripts/provision_agenthost_sandbox.py` | Hermes's model name, twice |
| `scripts/owner_acceptance_test.py` | Model path and name |
| This skill's `scripts/start_environment.py` | Model path and name |

The practice tests keep their own small model. Don't change them.

## Trial before switching

Run the new model with the same server flags on a spare port on `127.0.0.1`, with a temporary key. Stop it and delete the key afterwards. Check:

1. No key, or a wrong one, is refused.
2. A tool call works.
3. A prompt of at least 15,000 tokens **gets an answer** within the output limit. Short prompts hide this.
4. Speed, and swap before and after.

A model that "thinks" can use the whole output limit and return nothing. Try `--reasoning off`, and repeat the trial with it.

## Switch

1. Run `python3 PROJECT/scripts/install_four_account_daemons.py install --dry-run --site HOST.ts.net --expected-model-sha256 SHA`.
2. Run the full regression. Report anything failed or not tested before going on.
3. Say that `--configure-only` also applies every other pending Hermes setting in the branch.
4. Give the owner these, to run in Terminal:

```bash
sudo python3 PROJECT/scripts/install_four_account_daemons.py stop
sudo python3 PROJECT/scripts/install_four_account_daemons.py install --site HOST.ts.net --expected-model-sha256 SHA
sudo python3 PROJECT/scripts/install_four_account_daemons.py start
sudo python3 PROJECT/scripts/provision_agenthost_sandbox.py --configure-only
python3 PROJECT/scripts/install_four_account_daemons.py status
```

Never leave out `--site`: without it, phone sign-in is reset to `localhost`.

## Check

- `status` says `"passed": true`.
- The running `llama-server` command names the new file.
- The owner starts a **new chat**. An existing conversation may keep old connection details.
- One short question, then one tool task. Only this shows the switch works: passing services do not.

Built-in cloud providers can appear in Hermes's model list. The sandbox can't reach them. Don't select them.

## If it fails

| What you see | Look at |
| :--- | :--- |
| `openshelld` and `hermes-ingress` not listening | `openshelld.log`. If `openshell-sandbox` is missing, `/tmp` was cleared by a restart. Re-stage the pinned ADR 0014 binary and restart the two services with `sudo python3 scripts/stage_openshell_sandbox.py --restart-daemons` (verifies the exact fingerprint fail-closed). If `hermes-test` is stuck, stop and start `agenthost`'s Podman machine first |
| `home_mode_not_0700` after a machine copy | macOS migration can reset the four agent accounts' home folders to `0755`. Tighten them back with `sudo chmod 700 /Users/agentmodel /Users/agentrelay /Users/agentguard /Users/agenthost` |
| Tailscale name changed after a machine copy | Compare `tailscale status --json` (`Self.DNSName`) with `tailscale serve status`. Either add the new callback URI in Entra and re-run `install_four_account_daemons.py install --site HOST.ts.net` plus `tailscale serve reset && tailscale serve --bg http://127.0.0.1:9444`, or rename the Mac in Tailscale to match the existing site |
| "custom rejected your API key" | The request checker's `model-relay.log`. `wrong_pass` means the caller's pass is wrong. Try a new chat before changing keys |
| `bad_header` or `wrong_address` in that log | Seen when Hermes probes addresses the checker doesn't serve |
| `provider_refused` in `model-relay.log` | `llama-server.log`. If the model's chat template rejects Hermes's default `reasoning_effort: "medium"` (HTTP 400, e.g. Qwen 4 only accepts `low`/`high`/`xhigh`), add `- reasoning_effort` to `unsupported_params` under `model_overrides.custom.<model>` in `scripts/provision_agenthost_sandbox.py` and re-run `--configure-only` |
| A request never appears in that log | It didn't reach the checker |

Logs belong to the service accounts, so the owner reads them with `sudo`. Never print a key or pass: compare fingerprints, or test whether the checker accepts it.

To go back, restore the old model lines and repeat the switch. Keep the old model file until the new one has passed.

## Proven and still open

**Proven (2026-12-31, development trial):** `qwen4-35b-a3b` (`Qwen4-35B-A3B-UD-Q4_K_M`, two SHA-256-verified shards) answered prompts and a multi-turn tool/web-search task from a phone over Tailscale through Guard (Entra MFA), OpenShell, Hermes, `model_relay`, and `llama-server` (`--reasoning off`, `reasoning_effort` listed in `unsupported_params`) at ~20.8K context with zero truncation and full KV-cache prefix reuse. `scripts/stage_openshell_sandbox.py --restart-daemons` deterministically restored `/tmp/oshell-stage/bin/openshell-sandbox` after a restart/migration.

**Still open:**

- Long multi-hour sessions and sustained memory/swap measurement across all VMs.
- A lasting home for `openshell-sandbox` outside `/tmp`, so a restart doesn't require re-staging. This needs the owner's decision.
