# Local Model

**Status**: The start script supports approved authenticated profiles (`splash` and `llama-server`) per [0015](../../architecture/decisions/0015-authenticated-inference-profiles.md). Unit tests (`plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/tests/test_start_model.py`) are `MOCK_ONLY`; live `splash` and `llama-server` verification are `NOT_TESTED`. First agent's model chosen in [0007](../../architecture/decisions/0007-local-model-and-hermes.md).

How a local model joins the envelope. A model is only a large file. A **model server** is the program that loads it and answers requests. Per [0015](../../architecture/decisions/0015-authenticated-inference-profiles.md), two authenticated backends are approved via `architecture/baseline.json` with **no automatic fallback**:
- **Splash (`mac-m3plus-splash`)**: preferred on Apple M3+ Macs running macOS 26.4+.
- **`llama-server` (`mac-apple-silicon-dev` / candidate `linux-kvm-prod`)**: approved for development on earlier Apple Silicon Macs and Linux hosts.
- **Plain Ollama is not approved** because it lacks native local API authentication.

Run `python3 scripts/preflight_check.py --profile <NAME>` before starting any local inference test. Installing and running the model is the owner's own setup, kept outside this repository. The first candidate is in the [technology matrix](../../architecture/technology_matrix.md).

## What the envelope expects from the model server

| Setting | Value |
| :--- | :--- |
| Address | Inside the Mac only (`127.0.0.1` or a private socket), never open to the network |
| API key | Required on every request. Only `scripts/model_relay.py` gets it, never OpenShell |
| Memory cap | Set, so the VMs have room |
| Conversation cache across restarts | Off |

The reasons are in [host hardening](../../architecture/host_hardening.md) and [decision 0006](../../architecture/decisions/0006-model-relay.md).

## Request checker limits

`scripts/model_relay.py` enforces fixed per-minute and daily limits via `scripts/request_checker.py` ([0028](../../architecture/decisions/0028-local-model-request-limits.md), proposed). Higher local-model limits apply **only** when the relay is started with `--local-model` against a verified `http://127.0.0.1` backend; remote (`https://`) or unflagged relays fail closed to `DEFAULT_LIMITS`:

| Mode | Requests / minute | Requests / day | Reply tokens / day | Text bytes / day |
| :--- | :--- | :--- | :--- | :--- |
| **Default / remote (`DEFAULT_LIMITS`)** | 20 | 500 | 400,000 | 8,000,000 |
| **Local loopback (`--local-model`, `LOCAL_LIMITS`)** | 20 | 2,000 | 8,200,000 | 100,000,000 |

## Start it

For the real host only, after its [four accounts](../planning/plan.md#accounts-on-the-real-host) exist. Run these in the project's folder, from the administrator's account.

1. Put the model's files in a folder of their own, such as `/Users/Shared/agent-model/NAME`. Add a `SHA256SUMS` file listing every file, with the checksums from the publisher's page.
2. Run the deterministic preflight check for your explicitly chosen profile (`mac-m3plus-splash` or `mac-apple-silicon-dev`):
   ```bash
   python3 scripts/preflight_check.py --profile mac-m3plus-splash
   python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_model.py --backend splash
   ```
3. Start the model and the request checker with the approved backend (`splash` or `llama-server`). Later starts need only `start`:
   ```bash
   python3 plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_model.py start --backend splash --name NAME --folder /Users/Shared/agent-model/NAME --memory SIZE
   ```
   `SIZE` is the most memory the model may use (Splash), such as `28G`. Leave room for the VMs.
4. To stop them, run this for `agentrelay`, then for `agentmodel`:
   ```bash
   python3 scripts/stop_agent.py agentrelay
   ```

OpenShell isn't connected to it yet, so no VM can use the model this way.

## Settle before connecting the agent

- [ ] Give the agent its own copy of the model server, with its own key. The rehearsal's Ollama asks for no key and lets any program on the Mac load or send models, so don't use it for real work. Sharing mine would let an attack on it reach my zone and my conversations. It runs in an account of its own, `agentmodel` ([0012](../../architecture/decisions/0012-four-accounts.md))
- [ ] Check the model file against its publisher's checksum before loading it, as `check_tiny_model.py` and `check_bigger_model.py` do. A changed file could attack the server
- [ ] Test on the chosen OpenShell version that a VM can reach the relay, and can't reach the model server itself
- [x] How the relay gets the model server's key: `plugins/secure-agent-host/.apm/skills/running-agent-sandboxes/scripts/start_model.py` makes a new one at every start ([0013](../../architecture/decisions/0013-model-server-and-its-key.md))
- [ ] Prove that Splash can use the graphics chip when it runs as `agentmodel`, which isn't signed in at the screen
- [ ] Do the model and the VMs fit in the host's memory without swapping?
- [ ] Does the model handle Hermes' tools well enough, and read enough text at once? Check what Hermes needs in its own documentation. Hermes 1.1.1 refuses a model that holds less than 64,000 tokens at once ([source](https://github.com/NousResearch/hermes-agent/blob/v1.1.1/agent/model_metadata.py)). The tiny practice model holds 40,960, so it can't be used. The rehearsal uses Qwen3.5 2B instead
