# Digital brain · optional architecture

The owner library keeps Personal and Research records in separate SQLite files. The [plan](../docs/planning/digital_brain.md) covers delivery and [testing](../docs/planning/digital_brain.md#testing). The [host design](README.md) and [technology matrix](technology_matrix.md) take precedence. [0019](decisions/0019-persistent-assistant-and-owner-workspace.md) covers agent state, [0023](decisions/0023-digital-brain-storage.md) (proposed) covers owner storage, [0024](decisions/0024-owner-remote-digital-brain-viewer.md) (proposed, phone access not wired) covers owner-only remote Research viewing and in-sandbox workspace search, [0025](decisions/0025-sqlite-vector-backend.md) covers the per-partition SQLite vector backend, [0026](decisions/0026-local-fastembed-embedding-model.md) covers the local FastEmbed embedding model, and [0027](decisions/0027-save-and-embed-in-one-step.md) (proposed) covers the single shared Python engine in `scripts/` for SQLite record handling, embeddings, and 4-mode search across Mac CLI, Mac web viewer, and Hermes's own sandbox DB.

## Logical design

![Owner library, transfer boundary and optional knowledge tools](diagrams/digital_brain.png)

[Mermaid source](diagrams/digital_brain.mermaid)

The agent keeps its conversation history, jobs and native memory. The owner keeps a separate library outside the export folder and repository. The library works with the VM off. Changing agents requires a new input converter and approved transfer route. No agent receives a library path, query endpoint or credentials.

| Layer | Durable information | Who may change it |
| --- | --- | --- |
| Intake | Host receipt, origin, original text, source ID, revision and digest | The host verifies and stores a copy. Changes under an existing ID wait for review. |
| Owner library | Ideas, runs, evidence passages, reviewed relationships, decisions, corrections and access rules | The owner confirms or supersedes a decision. A bot supplies drafts only. |
| Views | Linked pages, summaries, search indexes and offline graph | Rebuild from permitted revisions. Preserve authored layouts, model definitions and human corrections separately. |

The managing-digital-brain skill in the secure-agent-host plugin guides manual work. The owner runs local terminal commands. Only Research is eligible for later tool trials. Arrows show response data and local copies. Only the host starts the request, as shown in the sequence below. Follow [0021](decisions/0021-where-scripts-live.md) for installed programs. Manual import reads an owner-selected local file. Only a protected host receipt can establish transfer coverage.

## Physical design

![Option 1 with local database and separate passage trial](diagrams/digital_brain_physical.png)

[Mermaid source](diagrams/digital_brain_physical.mermaid) · [Storage choices and alternatives](../docs/planning/digital_brain.md#storage-and-embedding-choices)

One local program uses two fixed files under the owner account. Choose one before opening a database. Reject invalid selections. Never attach both files, fall back to the other partition or accept a destination from a bot.

| Partition | Local path | Inputs |
| --- | --- | --- |
| Personal | `~/DigitalBrain/personal/brain.sqlite` | Direct owner entry only. Default for capture and search. |
| Research | `~/DigitalBrain/research/brain.sqlite` | Verified bot drafts and explicit owner research entries. |

Each partition owns its links, aliases, exclusions, backup set and restore target. Bind the partition identity to each backup and reject a mismatch before writing. Keep the directories owner-only on encrypted storage outside sync folders. Keep personal text out of command arguments, logs, cloud assistants and agent workspaces. Use an interactive local prompt. Keep sample records under tests.

Separate files prevent accidental mixing in the workflow. A process with owner filesystem access could still read both. Keep agent processes outside that account’s private storage. The importer receives only the Research destination. Use no database server.

- **Durable store.** Python sqlite3 writes `brain.sqlite`. Idea imports retain original words and source IDs. Same-origin repeats with identical content digest are recognized as unchanged; a changed record with the same source ID goes to conflict review. A changed report creates a separate record. Import outcomes commit with the records. Owner decisions link to their predecessors.
- **Protected host receipts and automatic ingestion.** `exporting-and-backing-up-hermes` writes an atomic, owner-only (`0o600`) receipt (`latest-receipt.json`) outside the editable workspace on every export. `managing-digital-brain` watches `latest-receipt.json` via a macOS `launchd` `WatchPaths` agent (`knowledge_schedule.py`), verifies per-file SHA-256 digests against the receipt, imports new Research ideas and `# Research: ` reports idempotently into `research/brain.sqlite`, and refreshes `view.html` without cross-skill code imports ([0021](decisions/0021-where-scripts-live.md)).
- **Local lookup and owner-only viewer.** Select one partition before searching. Match IDs, project names, aliases and literal text first. Rank additional matches by word forms, word order and equivalent durations. Generate a template-driven offline HTML snapshot (`view.html`) with CSP-hash-locked local filtering or a versioned JSON export on demand. For owner-only remote Research search from a phone, `brain_web.py` serves `research/brain.sqlite` read-only (`mode=ro`) on `127.0.0.1` only, intended to sit behind the existing Guard (`agentguard` Nginx + Entra MFA + private Tailscale Serve, [0024](decisions/0024-owner-remote-digital-brain-viewer.md)) and never reachable from Zone 3. Use the SQLite backup API to make a consistent copy. Restore verifies integrity, schema and partition identity before creating a new database.

### Per-partition semantic vector index and deferred ontology experiment

- **SQLite vector backend ([0025](decisions/0025-sqlite-vector-backend.md)) and local FastEmbed model ([0026](decisions/0026-local-fastembed-embedding-model.md)).** For row-level embedding updates on capture and auto-ingest, `managing-vector-db` (`select_vector.py --updates row-updates`) selects the **SQLite vector backend** (not NumPy NPZ) with local `FastEmbed` (`BAAI/bge-small-en-v1.5`, 384 float32 dimensions, exact cosine ranking, zero cloud calls). Store rebuildable embeddings in a separate private file per partition (`~/DigitalBrain/personal/recall/vectors.sqlite` and `~/DigitalBrain/research/recall/vectors.sqlite`) keyed by opaque record ID and content digest (`sha256`), never mixing partitions. Update or remove vectors on capture, `import-receipt`, `knowledge_schedule.py`, `reject`, and `dedupe`. Always re-verify visibility and non-rejected status in the partition's `brain.sqlite` before returning any semantic hit. If optional embedding dependencies are absent, fall back cleanly to literal + lexical search.
- **Space limits and current embedding limits.** Keep each `recall/vectors.sqlite` private and rebuildable from its partition's `brain.sqlite`, and exclude derived vector files from library backups. Long text is embedded in sections that fit the model's 512-token input limit (`BAAI/bge-small-en-v1.5`); summary embeddings are still planned, both in [0027](decisions/0027-save-and-embed-in-one-step.md). The 38-question recall benchmark (`tests/test_recall_benchmark.py`) does not run the real FastEmbed model yet. Include vector files and backups in future deletion reviews.

## How an idea becomes an answer

The sequence includes the target protected host import and exclusion checkpoint. The manual path starts with an owner-selected copy.

![Private capture or host pull followed by review and local recall](diagrams/digital_brain_sequence.png)

[Mermaid source](diagrams/digital_brain_sequence.mermaid)

A private idea goes straight to local storage. For an export, the host initiates the pull through OpenShell. Verify the receipt against the same bounded bytes that the importer parses. Reject unsafe paths, conflicts and invalid records. Treat every excerpt as inert text. A receipt establishes what arrived. It cannot establish the truth or completeness of the bot's account.

Before writing, verify the configured origin and permitted scope. Check the current exclusion history against the independent checkpoint. Stop if it is unavailable or behind. Forgetting a reference blocks its origin and ID while retaining other permitted references. Forgetting content removes every reference in that scope and blocks its digest even after an ID change. Hold ambiguous replays outside search. Isolate uncertain matches and unknown scopes. Retry validation if permissions or exclusions change before commit.

Store each accepted revision once, acknowledge only after durable read-back and advance the complete checkpoint only after reconciliation. A gap stays visible across retries. An owner can connect two reports to one idea without counting a duplicated source twice. A decision cites the evidence revisions used at the time. A later contradiction creates a review item and leaves the decision intact.

## Rebuilding future Research views

Search only the selected partition. Limit all external plugin experiments to approved Research material. For a selected topic, map reviewed records into an ontology through a validated handoff. Retain a mapping from each claim to its source revision and locator. Keep graph vectors disabled. A similar saved question still requires an evidence check. Passage recall operates independently of graph coverage.

The Research partition holds the authoritative correction history for graph claims. Treat changes in the ontology workspace as proposals. On owner confirmation, record the stable claim ID, prior revision, corrected statement, evidence IDs and reason in the library. Export those records as reviewed overrides when rebuilding the working copy. Hold a changed base revision for reconciliation. A rebuild must preserve every approved correction and citation.

Use the offline graph to trace dependencies and inspect the review queue. Record decisions in the library. Keep optional wiki editing, file summaries and procedural memory separate. The agent-memory skill memory-management handles working practices. No cloud processing or return of library material to the VM is part of this design.

## Recovery requirements for automation

Apply permissions before retrieval or generation. Build each view for one allowed scope. Escape untrusted text and disable active embeds and external loading. Keep managed snapshots in private storage. Before a permission change or correction takes effect, withdraw affected snapshots from readable locations, including direct HTML paths, and block caches and vectors. Fail closed if withdrawal cannot be verified. Serve an older view after a failed rebuild only if its access rules, deletion history and source revisions still match. A failed optional index can leave authorized original search available. Unknown permissions or deletion history block even original search.

Back up owner records, import progress and authored material separately from agent state. Restore in isolation. Compare deletion and permission history with an independent durable checkpoint, apply exclusions, verify IDs and digests, then rebuild. Keep transfers paused until the owner reconciles any gaps. An exported copy already shared elsewhere cannot be recalled.
