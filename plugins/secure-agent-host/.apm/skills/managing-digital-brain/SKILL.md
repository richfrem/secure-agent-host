---
name: managing-digital-brain
description: Manages persistent Personal and Research records in partitioned local SQLite files (~/DigitalBrain). Use when capturing private ideas, importing files or host-verified receipts (import-receipt), enabling automatic launchd WatchPaths ingestion, searching or deduplicating Research records, adding aliases or evidence links, recording decision history, generating searchable HTML snapshots (view.html), launching the read-only loopback Research viewer (brain_web.py) for local or owner-only Tailscale/Guard access, or exporting, backing up, and restoring the Digital Brain. Not for exporting files from the sandbox or backing up Hermes state (use exporting-and-backing-up-hermes), or for authoring Hermes in-sandbox skills (use authoring-hermes-skills).
---

# Managing the Digital Brain

Stores Personal and Research records in separate local SQLite files under `~/DigitalBrain/` on the host Mac (Zone 1: Restricted).

## Contents

- [Constraints](#constraints) • [Quick start](#quick-start) • [Workflow](#workflow) • [Verification](#verification) • [References](#references)

## Constraints

1. **Run only on the host Mac.** Never install this skill or open `~/DigitalBrain/` inside the Hermes VM.
2. **Keep Personal strictly local.** Personal (`~/DigitalBrain/personal/brain.sqlite`) is the default; never send Personal text to agent chat, command-line `--query` flags, cloud tools, or remote viewers.
3. **Research imports only.** `import` and `import-receipt` accept `--research` only and verify file bounds and SHA-256 digests before writing.
4. **Owner-only review.** Imported records arrive as `draft`; only the owner accepts, rejects, links, or records decisions.
5. **Read-only remote viewer.** `brain_web.py` binds to loopback (`127.0.0.1`) only, opens `research/brain.sqlite` in `mode=ro`, and never serves `Personal`.

## Quick start

Python 3.11 or newer (standard library only). Run from this skill's directory.

```sh
cd plugins/secure-agent-host/.apm/skills/managing-digital-brain
python3 scripts/knowledge_schedule.py install                           # auto-ingest + auto-embed on export
python3 scripts/knowledge.py --research import-receipt                  # import latest host receipt
python3 scripts/knowledge.py --research find --mode hybrid --query "qwen" # or keyword, phrase, semantic
python3 scripts/knowledge.py --research reindex                         # backfill/rebuild vectors.sqlite
python3 scripts/knowledge.py --research page                            # build searchable view.html
python3 scripts/brain_web.py                                            # live read-only viewer (127.0.0.1:18775)
```

## Workflow

1. **Capture or ingest:** Capture private thoughts in Terminal (`knowledge.py capture`), or let `knowledge_schedule.py` auto-ingest verified Research exports when `latest-receipt.json` updates. Plain `python3` automatically uses `brain-venv` (when present) to update per-partition `recall/vectors.sqlite` embeddings on capture, import, reject, and dedupe.
2. **Review and curate:** List drafts (`--research drafts`), inspect provenance (`show`), remove same-origin duplicates (`dedupe`), add search phrases (`alias`), link evidence (`link`), and record decisions (`decide`).
3. **Browse and search:** Query with `--mode hybrid|keyword|phrase|semantic` (`--research find --query`), open `view.html` (`--research page`), or run `brain_web.py` (optionally behind Guard + Tailscale per ADR 0024).
4. **Protect:** Back up each partition separately (`backup`) and verify restore (`restore`) into an empty destination.

## Verification

```sh
python3 -m unittest discover -s tests -v
python3 tests/test_recall.py
python3 tests/test_recall_benchmark.py
python3 scripts/knowledge_schedule.py status
```

## References

- [daily_workflow.md](references/daily_workflow.md): capture, receipt import, auto-ingest schedule, review, deduplication, and backup/restore
- [viewer_and_remote_access.md](references/viewer_and_remote_access.md): searchable `view.html`, read-only `brain_web.py` endpoints, security invariants, and ADR 0024 Guard + Tailscale access
- [baseline.md](tests/fixtures/baseline.md): fictional 20-prompt retrieval baseline used by `tests/test_recall.py`
