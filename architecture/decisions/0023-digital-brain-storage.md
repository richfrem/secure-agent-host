# 0023: Storage for the owner library

**Proposed for owner review.** This does not supersede [0019](0019-persistent-assistant-and-owner-workspace.md). Resolve its scope before adoption. Hermes keeps its own state. The owner library accepts selected work and direct captures only.

## Option 1

Use a local SQLite database per permission scope. Commit an accepted record, its evidence links and receipt progress together. Serialize writes. Keep originals searchable without a model. Search by meaning uses the per-partition SQLite vector store in [0025](0025-sqlite-vector-backend.md) and the local model in [0026](0026-local-fastembed-embedding-model.md).

## Consequences

The owner needs a portable export and a consistent backup. Files alone simplify direct editing but require custom recovery across related updates. A graph alone misses unmodeled material. A vector service adds operations without an established need for simultaneous writers.

Require a tested restore. The owner has accepted real notes before permanent deletion exists ([0027](0027-save-and-embed-in-one-step.md)). This proposal grants no access to the VM.
