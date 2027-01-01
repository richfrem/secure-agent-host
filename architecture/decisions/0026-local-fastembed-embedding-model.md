# 0026: Local FastEmbed embedding model for Digital Brain semantic search

**Approved for local pilot.** Pairs with [0025](0025-sqlite-vector-backend.md) (SQLite vector backend).

Names in the text are from before [0029](0029-one-plugin.md): `managing-hermes-knowledge` is now `managing-digital-brain`, in the `secure-agent-host` plugin.

## Problem

Lexical search (`recall.py`) requires two-thirds of query terms to match verbatim or stemmed words, causing natural-language paraphrases to miss relevant ideas and reports. Cloud embedding APIs are unacceptable because Digital Brain contents are private to the owner in Zone 1.

## Decision

Use **FastEmbed** (`fastembed`) with **`BAAI/bge-small-en-v1.5`** (384 float32 dimensions, local ONNX runtime, zero cloud calls) as the Digital Brain embedding model:

- Runs strictly in-process on the host Mac (Zone 1) with no network calls; shared code takes an explicit local `model_dir` and never downloads at runtime (`local_files_only=True`). On the Mac, the permanent local model folder sits beside `brain-venv` at `~/Library/Application Support/secure-agent-host/fastembed-models/` (`models--Qdrant--bge-small-en-v1.5-onnx-Q/snapshots/aa8f8b060edb00e03bfdd08813a2949946c8ba55/model_optimized.onnx`, `66,465,124` bytes, SHA-256 `51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431`). A missing local model is reported as `"unavailable"`.
- Declared in `plugins/hermes-assistant/.apm/skills/managing-hermes-knowledge/requirements.in` and compiled deterministically into `requirements.txt` per `.agent/rules/dependency-management.md`.
- Hybrid retrieval ranks exact/literal SQLite hits first, then lexical hits, then semantic vector hits above threshold, always re-verifying partition membership and non-rejected status in `brain.sqlite`.
- If `fastembed` is not installed in the active interpreter, lookup degrades cleanly to literal + lexical SQLite search and reports the active retrieval mode (`hybrid` vs `lexical`).

## Consequences

- Natural-language paraphrase queries hit relevant ideas and reports in both `personal` and `research` partitions immediately after capture or auto-ingest, without sending any data off the Mac.
- Changing models later requires rebuilding `recall/vectors.sqlite` from `brain.sqlite` (`knowledge.py reindex`); durable records in `brain.sqlite` are unaffected.
