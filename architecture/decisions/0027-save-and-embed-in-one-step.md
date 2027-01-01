# 0027: Save and embed in one step, inside Hermes too

**Status:** The requirements are set by the owner. The design choices are proposed, and wait for the owner's yes. Built; progress is in the [plan](../../docs/planning/digital_brain.md#implementation-status)  
**Date:** 2027-01-01  
**Replaces parts of:** [0019](0019-persistent-assistant-and-owner-workspace.md): "No other database" in the sandbox. The rest of 0019 stands.  
**Adds to:** [0023](0023-digital-brain-storage.md), [0025](0025-sqlite-vector-backend.md) and [0026](0026-local-fastembed-embedding-model.md)

Names in the text are from before [0029](0029-one-plugin.md): `managing-hermes-knowledge` is now `managing-digital-brain`, in the `secure-agent-host` plugin.

## Why

An idea or a research report saved in Hermes is only text until the Mac fetches it. Until then it can't be found by meaning, and Hermes can never search by meaning. The owner wants saving to be one step, with nothing to run afterwards.

## Required by the owner

- **One shared set of Python files in `scripts/`** (`knowledge_store.py`, `knowledge_vectors.py`, `knowledge_search.py`) does the embedding, keyword, phrase, semantic and hybrid search, and SQLite record handling. The Mac command line, the Mac web app, and Hermes all use those exact files. No second version anywhere.
- The shared code takes the database path, vector database path, and **local model folder (`model_dir`)** as explicit inputs. It contains **no `~/DigitalBrain` path**, **no Mac-only assumption** (such as macOS venv re-exec or `~/Library/Application Support/...`), and **never downloads** a model at runtime (a missing local model is reported as `"unavailable"`).
- Shared saving takes `origin`, `source_id`, and `status` as explicit inputs. Only the Mac's owner command may save as `origin="owner"` and `status="accepted"`. Hermes notes are always `draft` and keep their existing 12-character `source_id`.
- Shared code accepts only known partition names (`personal`, `research`, `sandbox`). The Mac wrapper still refuses anything except `personal` and `research`. Read-only opening (`read_only=True`) must never create or modify any file or directory.
- `dedupe`, `_dedupe_rank`, `relate`, `alias`, `review`, and `decide` stay Mac-only in `managing-hermes-knowledge/scripts/brain.py` so shared code never depends on `brain.py`.
- Saving an idea or research writes it to SQLite and creates its embedding in the same action, using Python. This holds for desktop chat and for the phone over Tailscale.
- Search offers four modes (`keyword`, strict `phrase`, `semantic`, and `hybrid`): `keyword` and `phrase` match numbers/durations strictly; `phrase` requires exact words in exact order; `semantic` returns similarity scores; `hybrid` ranks exact/keyword/phrase matches first and follows with semantic matches labelled as `semantic`. If nothing matches, `hybrid` returns nothing. A caller that shows the label can ask for records that share some of the words, marked `partial`.
- **In Hermes, `/search` covers only what was saved through Hermes.** Chosen by the owner on 2027-01-01 over a checked copy of the whole Research library, because Hermes can use the web. The model gets the same answers through a `search_notes` tool. `/search` opens the only result, or lists several. `/show` and the `show_note` tool open another.
- **`/search` and `/show` answer as normal chat.** Requested by the owner on 2027-01-01, because Hermes shows a slash command's answer as small grey plain text. They are Hermes skills, so the owner's words appear as a message. The plugin's `pre_llm_call` hook answers it and ends the turn, so the model is not called and can't reword a result. Later in the chat the model sees the reply, which can hold web text marked as not checked, but not the command itself. Web text is escaped, so a saved page can't add pictures, links or Hermes's own tags to the chat.
- Permanent deletion (`forget`) comes later. Real notes are accepted before it exists.

## Section embeddings for research

Requested by the owner on 2027-01-01, after words such as "hacking" and "cybersecurity" failed to find a saved report about cyber models.

- **Notes** keep one embedding (`chunk_id = 'full'`). A note too long for the model is split into parts.
- **Research reports** get one embedding for the title (`'full'`) and one for each section (`'section-1'`, `'section-2'`, ...). Links, addresses and formatting marks are removed first. The stored text is not changed.
- **Searches** put the model's recommended instruction in front of the query. Stored text does not get it. A record's score is that of its best section.
- **The cutoff is 0.57**, down from 0.62. It was measured on 59 related and 20 unrelated queries against a 14-record library. The right record ranked first for 51 of 59 queries, up from 36. It passed the cutoff for 57, and no unrelated query returned anything. The library is small, so measure again as it grows.
- **A change to these rules** raises `CHUNK_VERSION`. The next sync then replaces every embedding, so old and new ones are never mixed for long.

The `embeddings` table did not change: its primary key was already `(idea_id, chunk_id)`. Generated summaries and keywords are still to come, and a summary can be added as another row.

## Proposed design

| Question | Choice | Why |
| :--- | :--- | :--- |
| What does the saving? | One Python function in `agent/hermes_owner_workspace_plugin`. `/idea`, `/research`, overnight research and the `save_idea` tool all use it | A slash command always runs its code. A skill runs only if the model chooses it |
| What do Hermes's own skills do? | Call those tools. They never hold a second copy of the code | One place to fix and test |
| Where is the sandbox's database? | In `/sandbox/hermes-data/library`, outside `/sandbox/work` | The export accepts plain documents only, and that rule stays |
| Are the text files still written? | Yes, first: `ideas.jsonl` and `research/*.md`. After each save and before each search, the database catches up from them, with the same import code as the Mac. A record whose text was edited or deleted is no longer found | The Mac fetches them. Older notes, overnight research, a failed embedding and a rebuild all need no separate code |
| What if embedding fails? | The text is saved first. The note is kept, marked as not embedded, reported and tried again automatically | A search feature must never lose an idea |
| When is overnight research embedded? | When the report is written, not when the topic is queued | There is nothing to embed before that |
| How does the Mac get its copy? | It fetches the text, checks the receipt, then imports and embeds in one run. It makes its own embeddings | Everything from the sandbox is untrusted |
| Where does search code used by both sides live? | In the project's `scripts/`, which [0021](0021-where-scripts-live.md) already sets aside for shared code. Provisioning places it in the sandbox with the plugin | No skill loads another skill's file, and there is one source to maintain |
| How does the model get into the sandbox? | The embedding packages (`agent/embedding-requirements.txt`) and a copy of the model are built into the image under `/opt/hermes`, which the agent can't change. Both are pinned by fingerprint. Nothing is downloaded at run time | No new way out, and no silent change |

## What doesn't change

- Hermes has no access to the owner library, Personal, or the Research viewer.
- The Mac starts every transfer. There is no shared folder and no return route.
- Hermes's `skills` toolset stays off.
- Imported records are drafts until the owner reviews them.

## Limits

- In ordinary chat, the model must choose to call the save tool. Slash commands are the reliable way.
- A hijacked agent can change or delete its own database. The Mac's copy is the one to keep.
- A note reaches the Mac only after the next export. If the sandbox is lost before then, so is the note.
- Until `forget` exists, rejecting a record hides it but doesn't erase it.

## To settle before building

- Settled on 2027-01-01 in a throwaway image: the embedding library runs in the pinned Hermes image. It added about 180 MB to the image. The model is about 190 MB more. The test, model included, used about 215 MB of memory, and saved 12 notes in 0.6 seconds. The live sandbox is not tested.
- Whether Hermes's backup includes the new database, and that a rebuild from the text files gives the same records.
- That two saves at the same moment don't lose or damage either one.

## Accepted when

The owner saves one idea and one research report from desktop chat, and one of each from the phone. Each has its text in SQLite, its embedding, and a search result by meaning, before any export runs. The Mac then imports and embeds them from the timer alone.

## Undo

Provision the earlier plugin and image. The text files stay, so nothing saved is lost.
