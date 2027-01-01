# AGENTS.md

## Overview
Secure Agent Host is the design and build plan for running a capable self-hosted AI agent on a personal computer without giving it the computer. A Mac is the worked example. The product is **the envelope** around the agent: its own VM, one guarded way out, real keys kept outside, and owner review of its work. The agent inside is untrusted and replaceable. The project also covers protecting the host from everyday threats, and remote access for the owner with everyone else blocked; NEVER treat it as only securing a local model. The repo holds the design, plus the skills, scripts and tests of a rehearsal with made-up data. Hermes runs on a development Mac; the production host isn't built. See [README.md](README.md) for current status.

## Architecture & Layout
- [ARCHITECTURE.md](ARCHITECTURE.md): the whole design on one page. Read it first. Keep it short, and update it when the overview diagram changes.
- [architecture/](architecture/README.md): why, what and how. Its README gives the reading order and which file wins when two disagree.
- [docs/](docs/README.md): `guides/` (set up, start, use, back up), `testing/` (how to test), `results/` (what happened, written by scripts) and `planning/` (status and plan). Put a new document in the folder that fits, and NEVER start another top-level folder for documents. ALWAYS read [status.md](docs/planning/status.md) before starting work. Move the line when work starts or finishes, and NEVER repeat test results there.
- [plugins/](plugins/secure-agent-host/README.md): one APM plugin, `secure-agent-host`, with the skills for setting up and running the host ([0029](architecture/decisions/0029-one-plugin.md)). Some are still drafts, and its README gives the status; NEVER describe a draft or stub as working, and NEVER install it inside the agent's VM.
- The superseded design, research and old reviews were removed on 2026-12-25. They aren't part of this repo. NEVER bring them back into a tracked file, because they hold household details.
- Companion folder, outside this repo: `~/Projects/new-macbook-setup`. It holds everything about the owner's own Macs: models, memory, plans for each one, and the local model runbook. NEVER put those details here. Its `README.md` summarises hardening and remote access from here; ALWAYS keep the two in step.
- Companion folder, outside this repo: `~/Projects/hobby-projects/device-security-scan`. It owns the home router checklists and the smart-device inventory. NEVER copy its results, weaknesses, router or device brands, network layout, device names, addresses or household details into this repo, because it is on GitHub.
- `agent/Containerfile`: the agent's exact release (pinned by version and SHA-256 fingerprint), watched by Dependabot. NEVER use a floating tag such as `latest`, and NEVER merge an update without the steps in the skill's [looking-after.md](plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/references/looking-after.md#updating-the-agent).
- `agent/hermes_*_plugin/`: Hermes's two add-ons, which run inside the sandbox. `provision_agenthost_sandbox.py` copies them in. Their test is in `tests/`.
- `scripts/` and `tests/`: the installed runtime, security controls, stop script, shared code and commit checks, with their tests and the diagram checks ([0021](architecture/decisions/0021-where-scripts-live.md)). The installed runtime NEVER depends on a skill. A skill's own scripts and tests stay in that skill's folder. Read [rehearsal_guide.md](docs/testing/rehearsal_guide.md) for what has been tried.
- Skills in `plugins/secure-agent-host/.apm/skills/`, and what each holds:
  - `hardening-mac-hosts`: the Mac audit and the accounts script
  - `building-agent-sandboxes`: set-up
  - `testing-agent-sandboxes`: the `check_*.py` checks, test runner and practice VM
  - `running-agent-sandboxes`: start-up, and the remote access plan
  - `delegating-code-to-agents`: the copy-in and copy-out scripts
  - `exporting-and-backing-up-hermes`: Hermes's export, backup and timers
  - `managing-digital-brain`: the owner's library of ideas and research
  - `authoring-hermes-skills`: templates and tools for skills that run inside Hermes

## Core Commands
**Testing.** Check what is due first. It shows each test's last pass, why to repeat it, and the last full regression:

```bash
python3 plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/scripts/choose_tests.py --list
```

| When | Run | Who |
| :--- | :--- | :--- |
| While editing a script | `regression.py --quick`: unit tests, about 20 seconds | Assistant |
| After any change to a script, test, rule or setting, and ALWAYS before a commit or merge that includes one | `regression.py`: the full regression, about 6 minutes. The trial VM must be running | Assistant |
| After updating OpenShell, Nginx, oauth2-proxy, Tailscale, Python or macOS | The full regression, then the owner's tests for that part | Both |
| When `--list` recommends a test marked `you`, or after a change in Entra or Tailscale | `python3 plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/scripts/choose_tests.py`: tick boxes, then one test at a time | Owner, in Terminal |
| Only documents changed | `regression.py --quick`, because some tests compare the guides with the scripts | Assistant |

```bash
python3 plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/scripts/regression.py
```

- NEVER call a change working, or merge it, while something shows Failed. Say which tests were not run.
- If the VM is off, ask the owner to start it with `trial_vm.py start`. It needs a password, so NEVER do it for them.
- Every run is added to `docs/results/rehearsal/test-log.jsonl`, full regressions included. Commit it with the change. NEVER edit it by hand.
- The page with every check is `temp/regression/report.html`.

**Skills in this project.** `apm.yml` installs the plugin's skills for assistants working here, into `.claude/skills/` and `.agents/skills/`. Git ignores those copies. Run this after a fresh clone, a pull or a skill change, then start a new session:

```bash
apm install
```

- NEVER edit an installed copy: change the skill in `plugins/`. Run tests, timers and the viewer from `plugins/`, never from a copy.

**Checks before each commit.** Gitleaks looks for keys, and `scripts/check_private_words.py` looks for household details. `scripts/refuse_direct_push.py` refuses a push straight to `main`; ALWAYS use a branch and a pull request. Turn them on once in each copy of the project:

```bash
pre-commit install
ln -sf ../../scripts/refuse_direct_push.py .git/hooks/pre-push
```

- NEVER skip them with `--no-verify`. If one stops a commit, fix the text. If it is wrong, ask the owner.
- The private word list is `~/.config/secure-agent-host/private-words.txt`. NEVER copy it or its words into this repo.
- Pull request text isn't checked by itself. Save it to a file and run `python3 scripts/check_private_words.py --message FILE` first.
- GitHub repeats the key scan, script scans and unit tests on each pull request (`.github/workflows/checks.yml`). GitHub blocks a merge into `main` until `checks` passes. NEVER turn that off.

To update Semgrep, which `checks` uses, regenerate its locked file with the new version number. NEVER edit that file by hand. Versions already in it are kept unless Semgrep needs others:

```bash
echo 'semgrep==VERSION' | uv pip compile - --generate-hashes --no-header --python-version 3.13 --python-platform x86_64-unknown-linux-gnu -o .github/semgrep-requirements.txt
```

To re-render a diagram after editing its source (set `PUPPETEER_EXECUTABLE_PATH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"` if `mmdc` can't find bundled Chrome):

```bash
cd architecture && mmdc -i diagrams/NAME.mermaid -o diagrams/NAME.png -s 2 -b white
```

## Non-Negotiable Rules / Invariants
**Don't undo these.** They are deliberate. The reasons are in [Why it is arranged this way](ARCHITECTURE.md#why-it-is-arranged-this-way).
- The local model stays in Zone 1: Restricted, with the owner's files. It is something to protect, not a control. NEVER move it to Zone 2.
- Nothing in a VM reaches the model except through the OpenShell supervisor and then the request checker. The first checks where a request goes, the second what is in it. NEVER skip or merge them.
- The request checker is in Zone 2 but outside the OpenShell segment, because it alone holds the model's real key.
- The agent NEVER gets a path to the owner's files, only a copy.
- If you think one of these is wrong, ALWAYS explain why and get the owner's yes BEFORE changing any file. Then record it as a new decision. NEVER change the `testing-agent-sandboxes` skill's `tests/test_zone_design.py` to make such a change pass.

**Design**
- ALWAYS judge a change against [intent.md](architecture/intent.md) and [principles.md](architecture/principles.md); NEVER weaken the three attack-direction defenses or owner-only access.
- NEVER remove a component because its purpose is unclear; find its purpose first.
- NEVER make the design depend on one agent product.
- ALWAYS keep `architecture/` general: no owner's computer model, memory size, router or account. Those NEVER go anywhere in this repo: Macs go in `new-macbook-setup`, the home and network in `device-security-scan`. Mac-specific sections are welcome when they are labelled and apply to any Mac.
- Product choices MUST be made in [technology_matrix.md](architecture/technology_matrix.md), with significant ones recorded in [decisions/](architecture/decisions/). Supersede decision records; DO NOT rewrite them.
- `architecture/` describes the design as it is now. NEVER add status lines, dates of change, test results or what something replaced there, except in `decisions/`. Progress goes in [status.md](docs/planning/status.md).
- ALWAYS check current sources before stating product versions, features or security advisories; this field changes quickly.

**Build**
- ALWAYS do discovery before hardening: check read-only, record the result, get approval, fix one thing, then check again.
- ALWAYS follow the order in the [plan](docs/planning/plan.md), including its throwaway early test, and stop at any gate that fails.
- NEVER describe a control as working until its test has passed; designed and tested are different claims.
- NEVER commit real keys, tokens or personal data, or put a real key or the relay's real pass inside a VM. Only `scripts/model_relay.py` holds the model's real key.
- NEVER let the local model server listen on the network, only inside the computer (`127.0.0.1` or a private socket). NEVER use one that needs no key, such as plain Ollama, for real work. The local model stays in Zone 1.
- NEVER write details of the owner's home, network or devices here, including router, provider and device brands. They go in `device-security-scan`. ALWAYS follow [household-privacy.md](.agent/rules/household-privacy.md) before writing or committing.
- DO NOT change macOS security settings, accounts or network configuration without the owner's approval.
- NEVER open a router port, use a DMZ or turn on Tailscale Funnel to make remote access work.
- Every script and test MUST start with a header (purpose, usage, inputs and a list of its functions) and keep its functions short, commented and typed. `tests/test_conventions.py` checks this; when it fails, fix the script, NEVER the check.

**Docs**
- Name documents in lower case with underscores, such as `remote_access.md`. Put a date last, as `_2026-12-27`. Only `README.md`, `ARCHITECTURE.md`, `AGENTS.md` and `CLAUDE.md` are upper case, because tools and people look for those names. Decision records keep `0001-short-title.md`.
- Write in plain, short language. The owner MUST be able to understand and maintain this alone.
- ALWAYS use the zone and part names in [terminology.json](architecture/terminology.json). Change a name there first, then in the diagrams and documents.
- NEVER edit a diagram PNG; edit the `.mermaid` source, re-render, and commit both. `architecture/diagrams/overview.svg` is placed by hand; [architecture/README.md](architecture/README.md) has its render command. The progress picture's source is `docs/results/rehearsal/progress.svg`; after editing it, run the `testing-agent-sandboxes` skill's `progress.py draw --folder docs/results/rehearsal`.
- When a design change affects several files, ALWAYS update them together, including diagrams and the README.

## On-Demand Skills & Reference Index
- Read [design.md](architecture/design.md) when you need the solution in brief, the build order or the fallback.
- Read [threat_model.md](architecture/threat_model.md) when adding or changing a control or its test.
- Read [technology_architecture.md](architecture/technology_architecture.md) when working on VMs, networks or required settings.
- Read [host_hardening.md](architecture/host_hardening.md) when working on the Mac itself.
- Use the `reviewing-home-routers` skill when opening, checking or troubleshooting a home router. It is installed globally with APM; its source is in `device-security-scan/plugins/home-network`.
- Read [discovery_and_hardening.md](docs/guides/discovery_and_hardening.md) when checking or fixing the Mac or routers. It has the method. Results are in `device-security-scan/devices/`, starting with `this-mac.md`.
- Read [remote_access.md](docs/guides/remote_access.md) when working on remote access, routers, VPNs or open ports.
- Read [operational_policy_matrix.md](docs/guides/operational_policy_matrix.md) when deciding what the agent may do.
- Read [persistence_and_migration.md](docs/guides/persistence_and_migration.md) when working on Hermes's data, backups, the workspace or a move to another Mac.
- Read [local_model.md](docs/guides/local_model.md) when connecting a local model.
