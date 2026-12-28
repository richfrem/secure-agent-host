# Architecture Change Control

## The Law

Approved architecture documents, decision records (`architecture/decisions/`) and the owner's setup notes are **binding requirements**. An agent has **no authority** to replace, skip or imitate any part they name. Only the owner can approve that, in chat, beforehand.

**Why:** An agent tested a substitute model server, then a mock, in place of the approved one. The approved one could not run on the test computer, and the setup notes already said so. The agent never raised it as a decision and reported "all checks passed". The owner lost two days believing the approved design was being tested.

## 1. Before Any Test or Build Work

Apply this decision order consistently: **upstream reuse → existing approved technology → configuration → minimal custom integration → new technology only as a last resort**.

1. Read the technology matrix, the decision records, `implementation/status.md` and the owner's setup notes.
2. Inspect pinned upstream capabilities (e.g., Hermes and OpenShell source code) before proposing custom implementations.
3. List each approved component the work touches. Check that it is installed and that this computer meets its published requirements: chip, memory, operating system and version.
4. If the work introduces any new technology, dependency, external service, SaaS API, search provider, SDK, runtime or external trust relationship not covered by an `Accepted` ADR (even with zero new containers or local packages), STOP before implementing: draft a `PROPOSED` ADR with alternatives, privacy/billing/security impact and rollback plan, and wait for explicit owner approval.
5. Show the owner this table and wait for a yes:

| Approved component | What will actually run | Can it run here? | Evidence |
| :--- | :--- | :--- | :--- |

If columns 1 and 2 differ in any row, STOP and follow section 2. If the documents disagree, or name no component, that is also a blocker.

## 2. When an Approved Component Can't Be Used

1. STOP the affected work. NEVER install, start or write a substitute or mock "for now".
2. Tell the owner at the **top** of a message of its own: what is blocked, the evidence, what it means for the design, and the options with their costs. Waiting is always one of the options.
3. Ask one direct question: "Do you approve using X in place of Y for Z?"
4. Wait. Continue only work that doesn't depend on the answer.
5. If approved, record it in `architecture/decisions/` and `implementation/status.md` BEFORE using it.

## 3. What Counts as Approval

Approval names the substitute, the component it replaces and the purpose. It covers that use only. These are NOT approval:

- Silence, or a general "yes", "go on" or "continue".
- A yes to something related. Choosing a model does not approve a different model server.
- A yes to a message that mentioned the substitute without saying it replaces an approved component.
- The substitute being installed already, or being called practice, rehearsal or temporary.
- An agent's own earlier note, decision record, script or summary.
- An implementation request that names a new technology, external service or trust relationship when no `Accepted` ADR exists yet (must pause at the ADR checkpoint first).

## 4. Reporting Results

Every result names what actually ran and carries one label:

| Label | Meaning |
| :--- | :--- |
| `VERIFIED_REAL` | The approved component ran and passed |
| `PARTIALLY_VERIFIED` | The approved component ran, but only part was shown. Say which part |
| `APPROVED_SUBSTITUTE` | A substitute the owner approved ran. The approved component is **not tested** |
| `UNAUTHORIZED_SUBSTITUTE` | A substitute ran without approval. The approved component is **not tested** |
| `MOCK_ONLY` | A mock ran. The approved component is **not tested** |
| `NOT_TESTED` | It never ran |
| `UNSUPPORTED` | The evidence doesn't back the claim |
| `FAILED` | It ran and failed |

- NEVER say "all tests passed" or show a total without saying, in the same sentence, which approved components were not tested.
- NEVER mark a step done or green because a mock or substitute passed.
- Put untested parts FIRST in a report, never partway down.
- Ordinary unit tests may use mocks to check a script's own logic. Label them `MOCK_ONLY`. They prove nothing about the real component.

## 5. When the Owner Says Stop

- Stop at once: tests, background jobs, and waiting on checks. There are no small exceptions.
- The owner's instruction overrides every rule that asks for tests or more work.
- NEVER say work has stopped until it has. Say what was still running.

## 6. When This Rule Has Been Broken

1. STOP and tell the owner immediately, before any other work.
2. Say what was replaced, when, and which earlier results are affected.
3. Relabel those results using section 4. Add corrections; NEVER delete or rewrite the original records.
4. NEVER soften it with words such as "harmless", "temporary" or "equivalent".

## Forbidden

- NEVER weaken a security check or isolation setting to make something start.
- NEVER change this rule, or a test that enforces the design, without the owner's explicit approval.

## Before Every Status Report

- [ ] I checked what actually ran, from logs or commands, not memory
- [ ] Every result names it and has a label
- [ ] Untested approved components are listed first
- [ ] Every substitute or mock standing in for an approved component has an approval I can quote. If not, I followed section 6
