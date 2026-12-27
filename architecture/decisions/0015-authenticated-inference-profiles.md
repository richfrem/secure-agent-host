# 0015: Authenticated local inference backend profiles (Splash and llama-server)

**Status**: Approved by the owner · **Date**: 2026-12-27 · **Amends**: [0013](0013-model-server-and-its-key.md) · **Preserves**: [0006](0006-model-relay.md), [0012](0012-four-accounts.md), [0014](0014-upstream-openshelld-podman-trial.md)

## Context

Decision [0013](0013-model-server-and-its-key.md) selected Splash (`incoai/splash`) as the local model server because it enforces a local API key (`SPLASH_API_KEY`) on `127.0.0.1`, preventing processes outside `scripts/model_relay.py` from bypassing the request checker.

Authoritative upstream documentation for Splash (`v1.9.2`) requires **Apple M3 or newer on macOS 26.4+**. Earlier Apple Silicon Macs (M1/M2) and Linux hosts cannot run Splash. Meanwhile, plain Ollama has no native local API authentication and no native Unix domain socket listener; even behind a reverse proxy, its unauthenticated TCP loopback port remains reachable by other local accounts on the host.

Hermes, `scripts/request_checker.py`, and `scripts/model_relay.py` communicate over standard OpenAI-compatible HTTP (`/v1/chat/completions` with `Authorization: Bearer <key>`) and do not need to be coupled to one inference server binary.

## Decision

1. **Support two explicitly approved authenticated local inference backends**, configured as control-plane deployment profiles in [architecture/baseline.json](../baseline.json):
   - **`splash` (`incoai/splash`)** — preferred inference backend for compatible Apple M3+ macOS hosts (`mac-m3plus-splash` profile).
   - **`llama-server` (`ggml-org/llama.cpp`)** — approved development inference backend for compatible Apple Silicon (M1+) hosts (`mac-apple-silicon-dev` profile), and candidate backend for future Linux KVM hosts (`linux-kvm-prod` profile, not yet approved for production), subject to live verification of every mandatory security control below.
2. **Plain Ollama is explicitly NOT approved.** No Ollama adapter will be implemented. No additional inference providers may be added without explicit owner approval.
3. **Explicit profile selection; no automatic fallback (`allow_automatic_fallback: false`).**
   - `scripts/preflight_check.py` detects host capabilities and validates the configured profile against `architecture/baseline.json`.
   - Capability detection may recommend a compatible profile, but must **never** silently switch backends or bypass a blocked preflight check.
4. **Control-plane configuration only.** The deployment profile selects and validates the backend at startup (`scripts/start_model.py`); it is not an extra runtime proxy in the inference data path. Hermes, `request_checker.py`, and `model_relay.py` remain backend-agnostic.
5. **All original security invariants from ADR 0013 and Zone 1–4 remain mandatory for every backend:**
   - Local-only listener (`127.0.0.1` or restricted Unix domain socket); never exposed on the network.
   - Native authentication enabled and enforced (`SPLASH_API_KEY` for Splash; `LLAMA_API_KEY` / `--api-key` for `llama-server`).
   - Backend secret generated per start and delivered via pipe/private environment (never on a command line, never saved to disk, never visible to other accounts via `ps`, never inside the agent sandbox).
   - Unauthorized direct requests (missing key or wrong key, including the relay's own pass) must be rejected with `401` by the backend itself.
   - Offline operation with local checksum-verified model files; no silent cloud inference or external API calls.
   - Separate OS account isolation (`agentmodel` and `agentrelay` per ADR [0012](0012-four-accounts.md)) preserved for real-host deployment.
6. **Evidence-based verification and truthful reporting:**
   - Every test record must identify the expected component, actual component, executable/version, model identifier, deployment profile, execution kind (`real`, `mock`, or `substitute`), and verification classification.
   - Passing tests on `llama-server` (`mac-apple-silicon-dev`) verify `llama-server` only — **never** Splash.
   - Passing tests in the Podman trial (ADR [0014](0014-upstream-openshelld-podman-trial.md)) verify container-backed integration only — **never** MicroVM-equivalent production isolation.

## Mandatory live verification gates for `llama-server`

Before `llama-server` is accepted as `VERIFIED_REAL` for `mac-apple-silicon-dev`, live tests on the exact installed release must prove:

1. Native `401` rejection of missing credentials and incorrect credentials.
2. Successful authenticated inference (`200`) through `model_relay.py` and `request_checker.py`.
3. Local-only listener (`127.0.0.1` or restricted Unix domain socket) with no network exposure.
4. Prevention of unauthorized direct access around `model_relay.py`.
5. No secret leakage in process arguments (`ps`), logs, or world-readable files.
6. Offline inference from local model files with no unauthorized external network traffic.
7. Evaluation of whether Unix domain sockets provide additional meaningful isolation on the host.

If any control cannot be verified securely, stop and escalate the blocker; do not relax requirements.

## Consequences

- Development and integration testing of Hermes, `openshelld` (Podman trial), `request_checker.py`, and `model_relay.py` can proceed on earlier Apple Silicon hardware using `llama-server` without violating ADR 0013's authentication invariant.
- Splash remains the preferred backend for M3+ hosts and remains `NOT_TESTED` until verified on compatible hardware.
- ADR [0014](0014-upstream-openshelld-podman-trial.md) remains unchanged: Podman is trial-only, and macOS MicroVM availability remains an unresolved production decision.
