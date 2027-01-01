# Digital brain for ideas and research

## Implementation status

**Updated 2027-01-01.** Decisions are linked rather than repeated here: [0019](../../architecture/decisions/0019-persistent-assistant-and-owner-workspace.md) (proposed), [0023](../../architecture/decisions/0023-digital-brain-storage.md) (proposed), [0024](../../architecture/decisions/0024-owner-remote-digital-brain-viewer.md) (proposed), [0025](../../architecture/decisions/0025-sqlite-vector-backend.md), [0026](../../architecture/decisions/0026-local-fastembed-embedding-model.md), and [0027](../../architecture/decisions/0027-save-and-embed-in-one-step.md) (proposed).

The [owner guide](../../plugins/secure-agent-host/.apm/skills/managing-digital-brain/SKILL.md) lists the Mac commands. **Known limits:** summaries are not generated or embedded yet, and the 38-question benchmark (`tests/test_recall_benchmark.py`) does not run the real FastEmbed model yet.

| Capability | Status |
| --- | --- |
| Shared Python engine in `scripts/` (`knowledge_store.py`, `knowledge_vectors.py`, `knowledge_search.py`, [0027](../../architecture/decisions/0027-save-and-embed-in-one-step.md)) | Ready for owner test on the Mac. On 2027-01-01 the same files gave the same records, rebuild and 48 search results in a throwaway image built from the pinned Hermes image, without network. That isn't the live Hermes, which has not changed |
| Persistent partitioned SQLite storage (`personal` & `research`, [0023](../../architecture/decisions/0023-digital-brain-storage.md)) | Implemented on Mac |
| Per-partition SQLite vector embeddings (`recall/vectors.sqlite`, [0025](../../architecture/decisions/0025-sqlite-vector-backend.md)) + local FastEmbed (`BAAI/bge-small-en-v1.5`, [0026](../../architecture/decisions/0026-local-fastembed-embedding-model.md)) | Implemented on Mac (one vector per note; one for the title and each section of a research report) |
| 4-mode search (`keyword`, strict `phrase`, `semantic`, `hybrid`) + duplicate grouping in results | Implemented on Mac CLI, API, and local viewer. An empty hybrid search there shows labelled partial matches. Known misses on 23 short queries: two right answers ranked second. One unrelated query of 9 returned a note |
| Protected host receipts (`hermes_workspace_sync.py`) & receipt-verified import (`import-receipt`) | Implemented in repo (installed Dec 28 export timer predates receipts; manual export only until merged & reinstalled) |
| Automatic post-export Research ingestion & embedding (`knowledge_schedule.py`, `WatchPaths`) | Live since 2027-01-01: an export on the installed timer program wrote a receipt, and the import job picked it up by itself. It runs from the repository's files; an installed reviewed copy is planned |
| Template-driven offline HTML viewer (`view.html`) & local read-only server (`brain_web.py`, `127.0.0.1`) | Implemented on Mac |
| In-sandbox Hermes skill authoring & CLI (`authoring-hermes-skills`) | Implemented on Mac (interim templates; draft shared-tool templates not usable yet) |
| Review, aliases, links, decision history, JSON export, SQLite backup & restore | Implemented on Mac |
| Frozen 38-question benchmark (`test_recall_benchmark.py`) | Implemented for literal/lexical/alias/Hermes baseline (does **not** run the real FastEmbed model yet) |
| **Remaining:** Summaries and keyword indexes for long reports | Planned (not started; see [0027](../../architecture/decisions/0027-save-and-embed-in-one-step.md)) |
| Hermes `/search` and the `search_notes` tool, with saved ideas and research embedded ([0027](../../architecture/decisions/0027-save-and-embed-in-one-step.md)) | Live by words only since 2027-01-01; the owner opened a report with it. Search by meaning is not live, and neither are the chat-style replies, which passed with Hermes's own plugin and skill loader on made-up notes, but not yet in the web page. On 2027-01-01 saving, embedding and searching passed in a throwaway copy of the hardened Hermes image, loaded by Hermes itself, without network. That copy used `fastembed` 0.10.0, because the image refuses packages newer than 3 days and the pinned 0.10.1 came out on 2026-12-30 |
| **Remaining:** Search by meaning in the live sandbox, then a test through real chat on the desktop and phone | Waiting for the owner. Needs `provision_agenthost_sandbox.py --recreate`, which backs up, deletes and restores the sandbox, once the image accepts `fastembed` 0.10.1 |
| **Remaining:** Phone access to `brain_web.py` via Guard + Tailscale ([0024](../../architecture/decisions/0024-owner-remote-digital-brain-viewer.md)) | Planned (not started; not wired) |
| **Remaining:** Request checker daily limits ([0028](../../architecture/decisions/0028-local-model-request-limits.md) proposed) | Implemented in `scripts/` (unit-tested; higher local-only limits require `--local-model` + verified `127.0.0.1` HTTP; installed on the live daemons on 2027-01-01; the decision still waits for the owner's yes) |
| **Remaining:** One shared sandbox connection helper, and hidden-character checks when pushing/pulling Hermes skills | Planned (not started) |
| **Remaining:** Permanent deletion (`forget`) and independent exclusion checkpoint | Deferred by owner (real notes accepted before `forget` exists; [0027](../../architecture/decisions/0027-save-and-embed-in-one-step.md)) |
| One plugin in place of three ([0029](../../architecture/decisions/0029-one-plugin.md)) | Done in the repository on 2027-01-01. The import job and the export and backup timers were reinstalled from the new path the same day |
| **Remaining:** Owner decisions on whether to remove `dedupe` and whether to remove `view.html` | Open owner decision (not started) |
| Full host VM regression | Blocked · owner setup (`trial_vm.py trial`) and dedicated rehearsal model required |

## Testing

Automated unit and integration tests cover the shared engine in `tests/test_knowledge_engine.py`, the application boundary in `tests/test_application_boundary.py`, and the `managing-digital-brain` skill suite under `plugins/secure-agent-host/.apm/skills/managing-digital-brain/tests/`. See the [test log](../results/rehearsal/test-log.jsonl) for recorded run outcomes rather than repeating pass counts here.

| Test area | Scope | Open limits |
| --- | --- | --- |
| [Shared engine tests](../../tests/test_knowledge_engine.py) | Shared `scripts/knowledge_*.py` save/embed, idempotent retries, conflicts, partition/origin rules, ONNX failure handling, 4-mode search, and plain-text rebuild. | Runs under both system `python3` and `brain-venv/bin/python`. |
| [Storage, CLI, schedule, viewer and render tests](../../plugins/secure-agent-host/.apm/skills/managing-digital-brain/tests/) | `test_brain.py`, `test_knowledge.py`, `test_knowledge_schedule.py`, `test_brain_web.py`, `test_render.py`, `test_vectors.py`, `test_recall.py`. | Uses isolated temporary directories and test copies; never touches live `~/DigitalBrain`. |
| [38-question recall benchmark](../../plugins/secure-agent-host/.apm/skills/managing-digital-brain/tests/test_recall_benchmark.py) | Frozen retrieval benchmark across literal, lexical, alias, and Hermes baseline paths. | Does **not** run the real FastEmbed model yet; real-model side-by-side measurement across all four modes remains pending. |
| Throwaway Hermes container check | Runs the exact `scripts/knowledge_*.py` files with `--network=none` and read-only model mount against test data. | Run by hand on 2027-01-01, not part of the automated suites: Python 3.14.9, `fastembed` 0.10.1, `onnxruntime` 1.32.0. The pinned image lacks only `fastembed`. A throwaway test image is not the live Hermes image; live Hermes chat save/search is not built yet. |
| Full host VM regression | Full `regression.py` suite against the trial VM and dedicated rehearsal model. | Blocked until owner runs `trial_vm.py trial` with the rehearsal model. |
| Owner acceptance | Independent owner walkthrough of capture, import, search, review, and recovery. | Open. No automated test grants deployment approval. |

### Run the checks

From the repository root, run the root shared-engine tests and skill tests under both system `python3` and `brain-venv/bin/python`, then `regression.py --quick`. Run full `regression.py` (requires the trial VM) after changes to scripts, tests, rules or settings. Exit 3 means some checks were skipped.

```sh
python3 -m unittest tests/test_knowledge_engine.py tests/test_application_boundary.py -v
python3 -m unittest discover -s plugins/secure-agent-host/.apm/skills/managing-digital-brain/tests -v
python3 plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/scripts/regression.py --quick
python3 plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes/scripts/regression.py
```

### Owner acceptance checklist

Use an isolated test account with non-sensitive records. Record the expected source IDs and the observed results in the test evidence.

- [ ] Save an idea in Personal. Close the terminal, reopen it and find the original words. Confirm Research cannot find them.
- [ ] Import the same ideas and report twice into Research. Verify the second import creates no duplicate and that a changed idea under the same ID remains a conflict.
- [ ] Link evidence, accept a draft, record two decisions and verify the newest decision points to the earlier one. Check that rejected material disappears from search and regenerated pages.
- [ ] Back up each partition. Restore to separate empty destinations. Compare IDs, decision history and links. Check that swapping backups or overwriting a populated destination fails.
- [ ] Complete the [remaining recall and safety tests](#remaining-recall-and-safety-tests). Record blocked tests as untested. Stop release on any cross-partition disclosure, lost record or false approval.

## Local design decisions

| Decision | Effect |
| --- | --- |
| One owner program with two SQLite files | Personal is the default. Research requires explicit selection. Imports cannot target Personal. No combined search or database server. |
| Local terminal and Python standard library | The owner enters text locally. No model receives the content through these commands. |
| Owner-controlled intake | Direct captures are accepted. Imported records are drafts. Only the owner reviews them and records decisions. Local receipts cannot certify upstream coverage. |
| Keyword, strict phrase, semantic and hybrid lookup | Local lookup combines SQLite keyword/phrase matching, aliases, typed links, and per-partition SQLite vector embeddings (`FastEmbed` `BAAI/bge-small-en-v1.5`, [0025](../../architecture/decisions/0025-sqlite-vector-backend.md), [0026](../../architecture/decisions/0026-local-fastembed-embedding-model.md)). Ontology publication remains deferred. |
| Separate recovery per partition | SQLite backups support recovery to an empty destination. JSON exports contain visible records. Rejection hides records and retains the original. |

See the [architecture](../../architecture/digital_brain.md), [logical view](../../architecture/diagrams/digital_brain.png), [physical design](../../architecture/diagrams/digital_brain_physical.png) and [target transfer sequence](../../architecture/diagrams/digital_brain_sequence.png).

## What I want

I want to say an idea once and find it months later, even if I forget my words or which bot did the research. Show me the original, what was tried, what changed, which sources disagree, what I decided and what I could try next. I want to keep that history if I change agents.

**Put the owner workflow in the [secure-agent-host plugin](../../plugins/secure-agent-host/README.md).** Use the skill called `managing-digital-brain` next to `exporting-and-backing-up-hermes`. The first helps the owner use exported work. The second keeps doing transfers and recovery. Keep the library outside both the repository and the export folder, under the owner's control in Zone 1: Restricted.

## Personal and Research

Keep two local partitions under one owner. “Research” includes non-personal project work. It remains private to the owner. The split grants no agent read access.

- **Personal** is the default for local capture and lookup. Enter private ideas, reflections and personal decisions directly in the terminal. Keep them out of agent prompts, shell history, research imports and generated graphs.
- **Research** is the only destination for verified sandbox exports. Select it explicitly for local research entries, search and review. An untrusted label cannot select Personal. Hold unknown origins outside both.
- **Moving between topics** requires a separate action. For a private idea, write a fresh question safe for research. Never copy the original, its ID or context automatically. The owner may record a research reference as plain text in Personal. Do not resolve it automatically or create a backlink.

Use one local program and two SQLite files with the same schema. Projects are labels within a partition. Keep search, deletion, backups and recovery independent. No combined search or shared index. The first release uses Python’s sqlite3 module. Verify it in the target interpreter. Follow the dependency steps in [AGENTS.md](../../AGENTS.md) for any later third-party package and its lockfile.

## Target workflow across agents

This example shows the target end-to-end flow. Host-receipt export, automatic post-export Research ingestion and embedding, and 4-mode local search are implemented in the repository; receipts from the installed export program work since 2027-01-01; resurface alerts remain planned.

1. For an idea I can share with a web-enabled bot, I send `/idea Let me listen to my overnight reading over breakfast`. Hermes reports a sandbox save. I use owner-side capture instead for private or irreplaceable ideas. The owner library later shows when the export arrived and whether I reviewed it.
2. I ask two bots to investigate. One finds a source about audio summaries. The other tries playback offline. Their records link to the same idea. The first is a lead. The second is a test with conditions and a result.
3. I ask “Could I take my morning briefing on a walk?” The owner selects Research. The search shows the original quote, each finding with a source, and “No decision recorded.” A suggested experiment appears separately.
4. I decide to try a five-minute version. Later I change my mind. The page shows my current decision, the earlier decision and why it changed.
5. A new finding challenges an assumption. My next review shows the changed evidence once, with the affected decision. I can dismiss it, defer it or reopen the question.

The local program answers on the owner's computer. Answering inside Hermes needs a separate, reviewed way to send a limited copy back.

## Capture before sharing

Choose the route before typing. [Decision 0017](../../architecture/decisions/0017-controlled-web-search-parallel-keyless.md) enables web search on normal startup. An offline session can leave history behind when web access returns.

- **Private or irreplaceable** — save directly in the owner library. Return a local ID after a durable write and read-back. Keep the original out of Hermes, including its history, jobs and backups. If research is useful, draft a separate public question for owner review. Never copy private context into it automatically.
- **Safe for the bot to retain and search** — use the existing Hermes command. Show “saved in sandbox” until the host verifies and stores the record. Show “received by owner library” with time and ID only after that write. Track owner confirmation and last checked backup separately. None implies the others.

For future scheduling, warn on the owner side after two missed 15-minute exports. Show the last complete transfer and any gaps. A host cannot detect a capture it never heard about. A missing host receipt means the item may be lost if the sandbox disappears. Test a failed first export followed by sandbox loss. The owner copy must survive and the system must never claim it recovered an unseen idea.

## Where each responsibility belongs

| Location | Responsibility |
| --- | --- |
| [Owner workspace add-on](../../agent/hermes_owner_workspace_plugin/workspace_tools.py) inside Zone 3: Sandbox | Keep existing commands. Later add stable research IDs, links to ideas and bounded capture files. Never grant approval here. |
| [exporting-and-backing-up-hermes](../../plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/SKILL.md) | Keep host-initiated export, conflict handling, Hermes backups and restore. Report refusals and incomplete exports. |
| managing-digital-brain in the same plugin | Handle capture, import, review, search, links, decisions and recovery. Corrections and digests remain planned. Own the Hermes format conversion, examples, manual tools and their tests. Run only on the owner side. |
| Separate agent-memory plugin | Reuse summary, wiki and search capabilities through documented data formats where suitable. Keep reusable improvements there. |
| Separate agent-ontology plugin | Model selected claims, review evidence, query dependencies and produce private views if needed. |
| Project scripts/ and tests/ | Own any installed runtime, shared code or independent security control. Keep sandbox provisioning and regression in their existing skills. |

Follow [0021](../../architecture/decisions/0021-where-scripts-live.md). Skills may name other skills. They must never load or run each other's files. Exchange ordinary documented records. The local program must work without either external plugin installed. Never install owner skills in the VM. A second agent should need only a new converter and its own approved transfer path.

## Existing limits and decisions

- Hermes keeps its own conversations, tasks, jobs and native memory. The separate owner library uses the SQLite design in [0023](../../architecture/decisions/0023-digital-brain-storage.md). Owner acceptance of [0019](../../architecture/decisions/0019-persistent-assistant-and-owner-workspace.md) and 0023 remains open. Neither local implementation nor passing tests authorize a return channel or deployment.
- The [workspace guide](../guides/persistence_and_migration.md) describes capture and export. The [exporter](../../plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/scripts/hermes_workspace_sync.py) limits a file to 2 MiB, the stream to 64 MiB and entries to 5,000. A growing ideas.jsonl can be refused. One file per idea inside the VM would eventually hit the count limit too.
- Current research notes contain search results. A snippet alone cannot establish what the linked page says. The current briefing lists recent work. Keep that list available when synthesis fails.
- The [copy-in tool](../../plugins/secure-agent-host/.apm/skills/delegating-code-to-agents/scripts/copy_in.py) packs committed Git content. Never commit private notes to use it. Do not add a vault mount, a listening search service or a new route from the VM.

## Storage and embedding choices

Storage, vector backend, embedding model, and shared-engine decisions are recorded in dedicated decision records rather than repeated here:

- **Partitioned SQLite records:** [0023](../../architecture/decisions/0023-digital-brain-storage.md) (proposed) — separate `personal` and `research` SQLite databases with atomic commits, backups, and plain-text/JSON export.
- **SQLite vector backend:** [0025](../../architecture/decisions/0025-sqlite-vector-backend.md) — one rebuildable `recall/vectors.sqlite` per partition with row-level incremental updates (`--updates row-updates`) and exact cosine search.
- **Local FastEmbed model:** [0026](../../architecture/decisions/0026-local-fastembed-embedding-model.md) — pinned local `BAAI/bge-small-en-v1.5` (384 float32 dimensions, 512-token input limit, offline read-only cache, SHA-256 recorded).
- **Shared save-and-embed engine:** [0027](../../architecture/decisions/0027-save-and-embed-in-one-step.md) (proposed) — one shared engine in `scripts/knowledge_*.py` used by Mac CLI, Mac viewer, Mac auto-ingest, and planned Hermes tools.

Measure keyword, strict phrase, semantic, and hybrid ranking side by side on the held-out 38-question benchmark with the real FastEmbed model before tuning. Keep embeddings private, per-partition, and rebuildable from the SQLite records or plain-text exports.

## Records and trust

| Record | Stored today | Remaining design work |
| --- | --- | --- |
| Capture | Local ID, origin, source ID, text, time, project, digest and status | Separate source revisions and structured corrections |
| Research | Whole report, filename, digest and import time | Bot run identity, structured citations and evidence locators |
| Links and aliases | Local IDs, typed relations and search phrases | Claim-level review and evidence revisions |
| Decision and review | Decision text, time, predecessor and review events | Structured next steps and revisit dates |
| Receipt | Import run ID, digest, counts and time | Protected host origin, paths, transfer coverage and checkpoints |
| Views | Linked HTML and versioned JSON export | Independent revocation and stale-view checks |

The host assigns collection permissions. Unknown scope stays outside both partitions. Source IDs, labels and hashes from a bot cannot prove authorship. A captured quote is what the sandbox reported. Confirm consequential wording with the owner. Only an owner action can record approval. Never import a bot's claim of approval or silently promote a draft to Hermes memory.

### Protected host import requirements

These requirements govern receipt-verified automatic import (`import-receipt` and `knowledge_schedule.py`). The installed export job on the host still predates receipts until merged and reinstalled, and private-copy staging (so owner edits in the workspace cannot block import) is planned next.

The current exporter can preserve an owner's edited file, place a conflict beside it or leave a deleted file absent on a repeat. Its latest digest alone cannot tell an importer which local bytes belong to a run.

Have the host exporter write a protected receipt outside the editable workspace. Record new, unchanged, updated, conflicted, missing and refused items. Mark interrupted runs incomplete. For each eligible item, validate the exact bytes being imported against the receipt, including on an unchanged repeat. Hold conflicts and mismatches for review. Never infer approval from a filename. A receipt proves what the host received, not that a bot sent everything.

The manual importer makes a local receipt. Before automated transfer, test owner edits, deletion, a conflict beside the original, a partial transfer and a file changed after receipt. Import verified items from a partial run only with a visible coverage warning. Never advance the last complete checkpoint across a gap.

### Import and repair

1. Read only accepted exports. Check file type, bounds, encoding and record structure again. Keep raw web text inert. Never execute links, instructions, embeds or templates. Keep rejected material out of search and show the reason without logging private text.
2. Import ideas from the JSONL record. Daily notes, project copies, handovers and briefings add no independent evidence. For older research without IDs, record the origin, relative path and digest. Flag ambiguous duplicates for review.
3. Before writing, verify the configured origin, allowed scope and current deletion history against the independent checkpoint. Block import if the history is unavailable or behind. For a forgotten reference, exclude its origin and ID. For content forgotten across the scope, block its digest under any ID. Hold ambiguous replays for owner review. Hold uncertain matches and unknown scopes outside search. Match origin and ID. An identical repeat changes nothing. Different content under one ID goes to review. Preserve prior versions and owner edits. Leave uncertain project matches in the inbox.
4. Recheck the permission and deletion revision at commit. If it changed, restart validation. Write records atomically. Record progress after durable writes. On interruption, replay safely. Report imported, unchanged, conflicted, refused and missing items. An absent file is never a deletion request.
5. Reconcile old exports against the source inventory before migration. If a file was refused, mark coverage incomplete. Recover from a checked copy in a scratch area. Never raise limits to force it through.
6. For future capture, rotate bounded batches before the file limit. Track batch IDs, counts and accepted ranges. Warn before total limits. Design a bounded export window with replay and verified archival before retiring old batches. Rotation alone cannot solve the stream limit. Never delete originals automatically.

## Target lifecycle for knowledge

- **Identify** — assign stable host IDs to runs, sources and evidence. Keep each revision with its digest, locator, date and predecessor. For legacy research, separate overnight logs from findings. Parse only recognizable reports. Quarantine ambiguous files, including multiple reports appended under one timestamp, until reviewed.
- **Consolidate** — group repeated references to the same underlying publication. Preserve each bot's trail. Two bots quoting one article count as one source. Mark uncertain independence explicitly. Keep experiments separate from commentary and record their conditions.
- **Review** — move drafts through owner review, confirmation or rejection. Record corrections as new revisions. Supersede earlier decisions without erasing them. Distinguish accepting a citation from endorsing its conclusion. Archive inactive topics without expiring historical decisions.
- **Resurface** — when a new finding supports or challenges an older idea, show the relevant quote, changed evidence and affected decision. Suggest links for review. Deduplicate by idea, evidence revision and decision. Dismissal suppresses that suggestion, deferral sets a date, and a changed revision can reopen it. A replay must never recreate a dismissed alert.
- **Forget** — apply the deletion procedure below across all copies under owner control. Do not treat an archive as deletion.

Bind origin to the configured host route. Bots sharing a route have one trusted origin and only reported bot labels. Bots cannot approve a claim, select a partition or read either library. Keep drafts visibly labelled.

## How recall improves

Start with exact text, aliases, dates, project and source links. Restrict the collection **before** searching or generating a summary. Rank direct evidence above repeated summaries. Follow only permitted links. Show the original passage, date and source for each material claim. Distinguish “no evidence found” from “export incomplete.” Ask for clarification when two ideas fit.

| Capability | Use it when | Constraint |
| --- | --- | --- |
| memory-management | A bot learns a reusable working practice | Keep procedural lessons separate from personal history. An old decision remains a historical event. |
| managing-rlm-cache | Long reports slow review | Its ledger summarizes files. Produce one derived file per item on the owner side. Invalidate it when the source changes. |
| managing-obsidian-vaults | I want to browse and edit linked pages | Keep owner prose separate from regenerated material. Its cloud CLI distillation and lint steps stay off for private material. |
| managing-vector-db | Ordinary lookup misses reworded ideas | Compare one local index plus keyword search against the baseline. Treat embeddings as private and rebuildable. |
| building-ontologies | I need to trace evidence, contradictions and later decisions | Model only a topic with a real question. Keep inferred links pending review. |
| querying-ontologies | I ask which decisions depend on a disputed claim | Trace the answer to evidence. A saved answer is never evidence. |
| publishing-ontologies | A graph helps me inspect those dependencies | Generate a scoped local snapshot. Check free text and outgoing links before sharing. |

### Optional graph evaluation

Per-partition SQLite embeddings are already chosen ([0025](../../architecture/decisions/0025-sqlite-vector-backend.md), [0026](../../architecture/decisions/0026-local-fastembed-embedding-model.md)). Evaluate the optional ontology graph separately, keeping its built-in vector indexes off, only if the owner needs to trace claim-to-decision dependencies.

1. Pick one fictional topic. Agree on five questions in `ontology-area.yaml` and check the design with `area_checklist.py`. What was proposed? What did we test? Which sources disagree? Which decision changed? What remains open? Link claims to the questions they serve. Keep the 20 evaluation prompts separate.
2. Keep individual captures outside the schema. Build a converter for the structured handoff. Have the owner validate and import the bundle with `structured_handoff.py` in a separate working copy. Check IDs and revisions before accepting it. Register sources in `sources.yaml`. Retain locators and excerpts. Treat bot analysis as secondary evidence and use the review workflow for it. Only the owner can confirm a decision.
3. Export the scoped graph and use lexical claim search. Check evidence revisions and visibility before reusing saved answers. Block stale views. A similar question alone cannot justify reuse.

Use file summaries for long reports, ontology summaries for registered sources and wiki pages for concepts. Avoid generating all three for every capture. The wiki's Python build and query tools can run without the desktop app. Keep the local library independent of cloud processing.

Evaluate a Hermes memory provider separately only if native conversation recall proves inadequate. Record product choices in the [technology matrix](../../architecture/technology_matrix.md) before adoption.

## Which visualization earns its place?

Start with a linked idea page and search. Neither Obsidian nor a formal ontology is required for capture or recall. Keep views within Research. Treat visualizations as optional views that can be discarded and regenerated.

| Owner question | First choice | Why |
| --- | --- | --- |
| What did I say and where are the sources? | Linked Markdown page | One readable history with dates, quotes, decisions and open questions. |
| Which decisions depend on this disputed finding? | Existing agent-ontology offline HTML/D3 report | Its knowledge graph filters by question, type and status. The inspector, sources, claims and review queue let me check the reasoning. |
| What other notes link here? | Optional [Obsidian Graph view](https://obsidian.md/help/plugins/graph) | Browse note links and jump into an editable note. |
| How might these ideas fit together? | Optional [Obsidian Canvas](https://obsidian.md/help/plugins/canvas) | Arrange and group cards by hand while brainstorming. Keep authored layouts in backups. |

For the first graph experiment, use the agent-ontology publishing skill's report viewer on one fictional topic. Map ideas, evidence, claims and decisions to its supported model. Preserve IDs. Use `evidence_refs` for support and validate relationships such as `contradicts` and `supersedes` against the model. The offline viewer shows the review queue and saved answers and can prepare a prompt to copy. It cannot record decisions or query Hermes live. Record owner actions in the library. Quarantine old HTML copies on revocation because they can still contain the original text. A converter and validation tests are still needed. Check the underlying report payload for excluded records before opening it. Viewer filters do not enforce access. A graph sample can omit relevant nodes.

Keep the graph if the owner can trace a disputed source to the affected decision faster than with the page while finding the same evidence. Add Obsidian only if daily editing or free-form visual planning provides separate value. Never use diagram placement or a note link as proof of a claim.

## Delivery order and gates

Follow the [host plan](plan.md) first, including the throwaway early test, discovery, Stage 1, Stage 2 and two weeks of use. Record the unmet need. Resolve the pending owner acceptance work in [status](status.md). For each add-on, settle the decision, write its tests first, build it and rerun earlier checks. Stop at any failed gate.

| Step | Deliverable | Evidence required to continue |
| --- | --- | --- |
| 0. Baseline | Review the decisions below. Prepare fictional records and expected answers. Compare existing session search, briefing and handover. | Record misses by question and the source IDs a good answer needs. |
| 1. Local workflow | Persistent private capture, manual import, review list, text search and a linked page. | Replaying twice and restarting mid-import produce one idea and no lost edits. Unknown and conflicting records stay separate. |
| 2. Reliable capture | Host receipts, bounded exports, stable IDs, explicit idea links and migration report. | Exercise file, stream and count limits, missing batches, delayed export, duplicate bots and older files. Reconcile expected IDs and test the overdue warning and sandbox loss. |
| 3. Daily use | Review changes, record decisions, restore the library. Permanent `forget` is deferred by owner decision; real notes are accepted before `forget` exists ([0027](../../architecture/decisions/0027-save-and-embed-in-one-step.md)). | Rehearse restore; owner can search and review without Hermes running. |
| 4. Semantic search and shared engine | Incremental per-partition SQLite vectors (`FastEmbed BAAI/bge-small-en-v1.5`, [0025](../../architecture/decisions/0025-sqlite-vector-backend.md), [0026](../../architecture/decisions/0026-local-fastembed-embedding-model.md)) and one shared engine in `scripts/` ([0027](../../architecture/decisions/0027-save-and-embed-in-one-step.md)). | Measure all 4 modes (`keyword`, strict `phrase`, `semantic`, `hybrid`) on the 38-question benchmark with real FastEmbed. Evaluate ontology graph separately. |
| 5. Separate future design | Exclude Hermes recall from this architecture. Require a new decision and transfer review before returning selected excerpts. | Review the exact payload, destination and exposure. Prove denial for wrong scope, stale approval, changed payload and secrets. |
| 6. Optional automation | Run a reviewed installed copy after export. Offer a digest of changes since the last successful review. | After failure, serve a previous view only if permissions, deletions and source revisions still match. Otherwise block it. Report gaps and retry without duplicate notices. Prove stop, restart and rollback. |

**Next implementation boundary.** Prove exclusion after restore before promising deletion. Keep deployment separate from manual local operations.

## Rollout plan (proposed, not built)

Each step waits for the owner's yes.

| Step | What changes | Decisions to update |
| --- | --- | --- |
| 1. One reviewed installer | Move the installer in `workspace_schedule.py` to shared code in `scripts/`. The export and the import both run from a checked copy of `origin/main`, never from the working folder. The import uses the `brain-venv` Python. | [0021](../../architecture/decisions/0021-where-scripts-live.md), [0022](../../architecture/decisions/0022-root-scripts-that-stay.md) |
| 2. Private copy for import | The export also writes accepted files to an owner-only folder, and the import reads those. Edits in the workspace folder named in `workspace.json` can then never block new notes. | [0019](../../architecture/decisions/0019-persistent-assistant-and-owner-workspace.md), [0023](../../architecture/decisions/0023-digital-brain-storage.md) |
| 3. Skip unchanged receipts | Check the fingerprints of the receipt and every private file. Skip the database work only when all match the last clean run and no embedding is missing. | [0023](../../architecture/decisions/0023-digital-brain-storage.md) |
| 4. Turn on the timer | Merge, pull `main`, then reinstall both jobs. The installed exporter dates from 2026-12-28 and updates workspace files without a receipt, so those files no longer match the last one. The first new export must therefore write a receipt covering every file, including unchanged ones. Confirm by comparing every idea ID and report file in the workspace with the library. Then save one new idea and let the timer do the rest. | None |
| 5. Hermes saves and searches | Build the pinned embedding library and a checked copy of the model into the image. The sandbox never gets a path to the owner's files. `/idea`, `/research`, overnight research and the save tools write the text file and call `knowledge_vectors.save_and_embed`, with the same ID and time in both. Add `/search`, which calls `knowledge_search.search` without the chat model. To rebuild, delete Hermes's two database files, then replay `ideas.jsonl` with `import_idea_row` and `research/*.md` with `import_report`. Test from desktop chat and from the phone. To undo, provision the earlier image and plugin. The text files stay. | [0020](../../architecture/decisions/0020-where-hermes-files-live.md), [0026](../../architecture/decisions/0026-local-fastembed-embedding-model.md), [0027](../../architecture/decisions/0027-save-and-embed-in-one-step.md) |

## Protection, recovery and rollback requirements

Automatic revocation, deletion checkpoints and scheduled jobs remain outstanding.

- Keep owner-only records away from any bot able to send searches externally. Never turn private text into a public query automatically. Apply the same scope to excerpts, metadata, summaries, indexes, backups and logs. A mixed summary inherits the tightest restrictions.
- Any later return copy is a disclosure. Show exactly what will leave, bind approval to its contents and destination, and send only that copy. Expiry can prevent a later transfer. It cannot recall text already sent. Keep the existing OpenShell supervisor and Request checker in the model path. No new real keys in the VM.
- Back up originals, owner edits, reviews, access rules, import progress and deletion history separately from Hermes backups. Restore to a scratch location, apply current deletions and permissions before indexing, compare IDs and digests, then rebuild views. Keep scheduled work paused.
- Keep a separately recoverable history of deletions and permission changes outside the ordinary backup cycle. Record a monotonic revision and verify the latest revision against an independent durable checkpoint. Mark changes pending until protected. If the current state cannot be established, keep the restore isolated and block indexing, search and sharing pending owner reconciliation. Test loss of the primary library and restoration of a backup made before a deletion and access revocation. Neither the item nor the old grant may return.
- On correction, retain dated history and invalidate affected views. On deletion, remove searchable copies, links, cached answers and embeddings. Keep a minimal exclusion record to prevent reimport. Explain retained backup copies and previously shared material before promising erasure.
- To roll back, stop the new job, disable return transfers, preserve owner work and revert to the existing export and briefing. Never wipe Hermes, remove original notes or change permissions to fix a failed import.

## Remaining recall and safety tests

Use the 20 baseline questions. Use four each for exact recall, paraphrases, combining bots, changing decisions over time, and missing or conflicting evidence. Save expected IDs and acceptable abstentions. Use the same questions where applicable. Mark later capabilities as deferred. Record top-five evidence hits, correct citations, unsupported claims, time to answer and owner corrections.

| Stage | Acceptance criterion |
| --- | --- |
| 0 | Record what the existing tools can find and where they fail. No minimum score. |
| 1 | Use seeded records. Find all four exact quotes and source IDs. Verify private capture stays local and replay preserves edits. Measure owner lookup separately from generated answers. |
| 2 | Reconcile every known fixture, including refusals and conflicts. Distinguish overnight logs, repeated sources and independent tests. |
| 3 | Create, change and revoke decisions through owner actions. Record all 20 baseline answers. Require citations for every factual claim. Recall misses can trigger step 4. Rehearse restore. |
| 4–6 | Repeat the baseline after each addition. Score generated answers separately when available. Test scope, changed evidence, dismissed alerts and rollback. |

The working recall target is 18 of 20 after evaluation. A lower baseline permits fictional retrieval experiments. It never waives privacy, citation or recovery checks. Keep acceptance testing isolated until those checks pass and the owner accepts the measured recall.

Monthly during a trial, repeat the fixed questions and add fresh examples of actual misses. Compare retrieval time, missed evidence, unsupported claims, useful suggestions, duplicate alerts and minutes spent maintaining the library. Remove optional features that add work without measurable benefit.

Verify the partition boundary with fictional records. Put distinct markers under the same title in both databases. Confirm each search, page, export and restored backup contains only its own marker. Reject a swapped backup. Attempt a bot import labelled Personal. Confirm no Personal file is opened or changed. A missing Research database must never redirect an import to Personal.

Test these failures before relying on derived views.

- Import identical text from two origins. Forget one reference, restore and replay both. Only the other origin should remain. Verify one vector and only the surviving citation.
- Revoke access and attempt rollback to the previous index. Block it before ranking.
- Forget the content across the scope, replay its old export and repeat with a changed ID. Neither copy may reappear. Repeat with a stale deletion checkpoint and verify import stops.
- Revoke access and force a rebuild failure. Try opening the previous managed HTML file directly and querying its cached answer. Neither may reveal the revoked text.
- Correct a claim, discard the graph and rebuild it. Compare claim IDs, owner corrections and evidence links with the library.

Review every miss. Separately test forbidden collections, fabricated approvals, hostile web text, deleted records after restore and stale summaries. Any disclosure, false approval or silent data loss blocks release regardless of score. The local tests alone cannot establish production safety.

Run the repository quick suite while editing and the full regression for code, tests, rules or settings. Repeat owner acceptance for affected live paths. Update the guides, plugin README, architecture and diagrams together when the design is adopted. Keep results in the normal test records.

## Decisions still open

- Owner acceptance of [0019](../../architecture/decisions/0019-persistent-assistant-and-owner-workspace.md), [0023](../../architecture/decisions/0023-digital-brain-storage.md), [0024](../../architecture/decisions/0024-owner-remote-digital-brain-viewer.md), and [0027](../../architecture/decisions/0027-save-and-embed-in-one-step.md), plus the working recall threshold after measuring the 38-question benchmark with real FastEmbed.
- Retention periods for source material, backups and deletion records.
- Whether measured recall gaps justify an optional evidence graph.
- Whether to schedule review reminders.

## References

The [pinned Hermes memory guide](https://github.com/NousResearch/hermes-agent/blob/v1.1.1/apps/docs/content/en/user-guide/features/memory.md) and [provider guide](https://github.com/NousResearch/hermes-agent/blob/v1.1.1/apps/docs/content/en/user-guide/features/memory-providers.md) describe the baseline. [LongMemEval](https://proceedings.iclr.cc/paper_files/paper/2025/hash/d813d324dbf0598bbdc9c8e79740ed01-Abstract-Conference.html) informs the questions about dates, updates, multi-session recall and abstention. The recall targets are project benchmarks.
