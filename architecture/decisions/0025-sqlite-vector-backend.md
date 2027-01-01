# 0025: SQLite vector backend for incremental Digital Brain embeddings

**Approved for local pilot.** Extends [0023](0023-digital-brain-storage.md) and supersedes the earlier batch-NPZ assumption in `docs/planning/digital_brain.md`.

## Problem

The Digital Brain requires incremental embedding updates on capture, import, auto-ingestion, deduplication, and rejection (`row-updates`). A batch-only NumPy `.npz` store rewrites the entire matrix file on every change, while ChromaDB introduces an extra server/adapter stack without concurrent-writer requirements.

## Decision

Use the **SQLite vector backend** (selected by `managing-vector-db/scripts/select_vector.py --updates row-updates --records 10000 --search exact --deployment local-only`), stored as one separate, rebuildable, owner-only file per partition:

- `~/DigitalBrain/personal/recall/vectors.sqlite` (for `personal/brain.sqlite`)
- `~/DigitalBrain/research/recall/vectors.sqlite` (for `research/brain.sqlite`)

Each vector database records its partition identity in `meta`, stores opaque `idea_id`, content `sha256`, and packed float32 vectors, performs exact cosine similarity, and re-verifies every candidate ID against its own partition's `brain.sqlite` (`status != 'rejected'`) before returning results. Do not add NumPy NPZ or ChromaDB alongside SQLite.

## Consequences

- Both durable records (`brain.sqlite`) and derived embeddings (`recall/vectors.sqlite`) use SQLite with zero background database service.
- Row-level updates on capture, auto-ingest, `reject`, and `dedupe` update only changed records.
- `personal` and `research` remain strictly isolated in separate directories and separate SQLite files.
- `recall/vectors.sqlite` is private, rebuildable from `brain.sqlite`, and excluded from `brain.sqlite` backups.
