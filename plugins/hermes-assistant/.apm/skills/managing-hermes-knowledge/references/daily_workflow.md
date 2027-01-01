# Daily Workflow: Capture, Auto-Ingest, Review and Recovery

## Contents

- [Partitions](#partitions) • [Import and Auto-Ingest](#import-and-auto-ingest) • [Review, Links and Decisions](#review-links-and-decisions) • [Backup and Restore](#backup-and-restore)

## Partitions

- **Personal (default):** `~/DigitalBrain/personal/brain.sqlite`. Direct local Terminal entry only (`python3 scripts/knowledge.py capture` and `find`). Never pass Personal text in shell arguments or agent chat.
- **Research (`--research`):** `~/DigitalBrain/research/brain.sqlite`. Destination for verified Hermes exports and explicit Research entries.

## Import and Auto-Ingest

```sh
python3 scripts/knowledge.py --research import
python3 scripts/knowledge.py --research import-receipt
python3 scripts/knowledge.py --research import-receipt --file ~/path/to/receipt.json
python3 scripts/knowledge_schedule.py install
python3 scripts/knowledge_schedule.py status
python3 scripts/knowledge_schedule.py run
python3 scripts/knowledge_schedule.py uninstall
```

- `import` reads one owner-selected `ideas.jsonl` or single `# Research: ` Markdown file (≤ 2 MiB) and records a local receipt with `complete: false`.
- `import-receipt` reads `~/Library/Application Support/secure-agent-host/latest-receipt.json` with zero prompt (or `--file` for an older receipt), verifies private permissions and per-file SHA-256 digests, imports verified `inbox/ideas.jsonl` and `research/*.md` items, skips conflicts/refusals, and flags tampered or missing files in `mismatches`.
- `knowledge_schedule.py install` registers a macOS per-user `launchd` LaunchAgent (`local.secure-agent-host.digital-brain-ingest`) watching `latest-receipt.json` via `WatchPaths` (with a 15-minute fallback). It opens Research only, refreshes `~/DigitalBrain/research/view.html` when new items arrive, and writes count-only status to `~/DigitalBrain/research/ingest-status.json`.

## Review, Links and Decisions

```sh
python3 scripts/knowledge.py --research drafts
python3 scripts/knowledge.py --research find --mode hybrid --query "topic"
python3 scripts/knowledge.py --research find --mode phrase --query "exact phrase"
python3 scripts/knowledge.py --research find --mode semantic --query "paraphrased question"
python3 scripts/knowledge.py --research reindex
python3 scripts/knowledge.py --research show
python3 scripts/knowledge.py --research dedupe
python3 scripts/knowledge.py --research accept
python3 scripts/knowledge.py --research reject
python3 scripts/knowledge.py --research alias
python3 scripts/knowledge.py --research link
python3 scripts/knowledge.py --research decide
```

- `find` supports `--mode hybrid` (default: phrase and keyword matches first, then semantic hits; if none of them match, records that share at least a third of your words, labelled `partial`), `--mode keyword` (word forms, equivalent durations, aliases), `--mode phrase` (exact words in exact order), and `--mode semantic` (exact cosine similarity over `<partition>/recall/vectors.sqlite`, default threshold `0.57`). `--query` is permitted with `--research` only.
- A note gets one embedding. A research report gets one for its title and one for each section, so a search can match any part of it.
- `reindex` backfills or rebuilds `<partition>/recall/vectors.sqlite` using local `FastEmbed` (`BAAI/bge-small-en-v1.5`, locked in `requirements.in`/`requirements.txt`). Plain `python3` transparently re-execs into `~/Library/Application Support/secure-agent-host/brain-venv/bin/python` when present; if absent, `find` falls back cleanly to lexical search.
- `capture`, `import`, `import-receipt`, `knowledge_schedule.py run`, `accept`, `reject`, `dedupe`, and `alias` automatically sync incremental embedding updates or removals into `<partition>/recall/vectors.sqlite`.
- `dedupe` hides existing same-origin duplicate ideas while keeping one canonical copy (preferring accepted, decision-bearing, or earliest) and preserving audit history.
- `reject` hides a record from search without erasing the original. Permanent deletion and replay exclusion checkpoints are tracked in `docs/planning/digital_brain.md`.
- `link` connects two local IDs with `supports`, `contradicts`, `supersedes`, or `related`. `decide` chains a new decision onto its predecessor.

## Backup and Restore

```sh
python3 scripts/knowledge.py backup
python3 scripts/knowledge.py restore
python3 scripts/knowledge.py export
```

- `backup` copies the selected partition to a new private file using the SQLite backup API and verifies integrity, schema, and partition identity.
- `restore` restores a trusted owner backup only when the target database is absent, refusing overwrite or partition swaps.
- `export` writes visible (non-rejected) records to a new private `.json` file for portability, not disaster recovery.
