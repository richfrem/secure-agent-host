# 0028: Higher daily request limits for a verified local model only

**Status:** Proposed. Waiting for the owner's yes. Implemented in `scripts/` and unit-tested. The owner installed it on the live LaunchDaemons on 2027-01-01  
**Date:** 2027-01-01  
**Adds to:** [0006](0006-model-relay.md), [0012](0012-four-accounts.md), [0013](0013-model-server-and-its-key.md)

## Why

The original request-checker allowance (`20` requests a minute, `500` requests a day, `400,000` reply tokens a day, `8,000,000` bytes of text a day) protects a cloud model key against runaway spending and bulk abuse. On a local model running inside the host, inference has no per-token API bill, and multi-step agent sessions with long context routinely hit `500` requests or `8,000,000` bytes in a day.

Raising the limits globally would weaken protection for future remote/cloud models. Higher limits must apply **only** when the host operator explicitly starts the relay for a verified local loopback model server.

## Decision

1. **Keep the lower limits as `DEFAULT_LIMITS` in `scripts/request_checker.py`:**
   - `20` requests a minute (`PER_MINUTE`)
   - `500` requests a day (`PER_DAY`)
   - `400,000` reply tokens a day (`TOKENS_PER_DAY`)
   - `8,000,000` bytes of text a day (`BYTES_PER_DAY`)
   - `limits_for(provider_kind)` returns `LOCAL_LIMITS` only when `provider_kind == "local"`, and fails closed to `DEFAULT_LIMITS` for `"remote"`, `None`, empty strings, or any unclear value. `Allowance()` defaults to `DEFAULT_LIMITS`.

2. **Add `LOCAL_LIMITS` for a verified local model:**
   - `20` requests a minute (`LOCAL_PER_MINUTE`) — keeps the same per-minute burst cap
   - `2,000` requests a day (`LOCAL_PER_DAY`)
   - `8,200,000` reply tokens a day (`LOCAL_TOKENS_PER_DAY`)
   - `100,000,000` bytes of text a day (`LOCAL_BYTES_PER_DAY`)

3. **Gate `LOCAL_LIMITS` in `scripts/model_relay.py` behind two host-only checks:**
   - The relay must be started with the `--local-model` CLI flag (`local_model=True` in `Relay.__init__`), **and**
   - The configured `--provider` must be plain HTTP on loopback (`not self.secure and self.host == "127.0.0.1"`).
   - If `--local-model` is omitted, or if `--provider` uses `https://` or any non-loopback host, or if anything is unclear, `Relay` fails closed to `DEFAULT_LIMITS`.

4. **Never let agent requests alter limits:**
   - `Allowance` fixes its tuple at relay startup. Any HTTP header or JSON field sent by the sandboxed agent (such as `X-Local-Model` or `"local_model"`) is either dropped (`model_relay.py` forwards only `SEND_HEADERS`) or refused as `unknown_field` (`request_checker.py`).

5. **Enable `--local-model` in the four-account launcher (`scripts/install_four_account_daemons.py`):**
   - The `root:staff`-owned `launch_relay.py` launcher targeting `http://127.0.0.1:18001` passes `--local-model`.

## Consequences

- Local-model sessions get higher daily throughput (`2,000` requests/day, `8,200,000` reply tokens/day, `100,000,000` bytes/day) without lowering the per-minute flood cap (`20`/min).
- Any cloud/remote `https://` relay keeps `DEFAULT_LIMITS` even if `--local-model` is mistakenly passed.
- Live LaunchDaemons keep the older code until the owner approves this decision, merges the change, and runs `install`, `stop`, and `start` on `scripts/install_four_account_daemons.py`.

## Limits

- `Allowance` counts in memory and resets when the relay restarts, so external provider spending limits remain necessary for cloud models ([0006](0006-model-relay.md)).
- Passing `--local-model` with a local mock/tunnel on `http://127.0.0.1` grants `LOCAL_LIMITS`; only the root-owned `launch_relay.py` or host operator controls `--provider` and `--local-model`.

## Accepted when

The owner reviews and accepts this record, merges the branch, reinstalls and restarts the four-account LaunchDaemons, and confirms `model_relay` runs with `--provider http://127.0.0.1:18001 ... --local-model` while remote/default unit tests fail closed to `DEFAULT_LIMITS`.

## Undo

Remove `--local-model` from `launch_relay.py` (or revert this change) and reinstall/restart the LaunchDaemons so `model_relay.py` reverts to `DEFAULT_LIMITS`.
