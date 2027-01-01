# Docs

How to build, use and test this project, and how the work is going. The design, and the reasons for it, are in [architecture](../architecture/README.md).

**Start with the [status board](planning/status.md).**

| I want to | Read |
| :--- | :--- |
| **Set up** a new Mac | [Harden it](guides/discovery_and_hardening.md), then the [new Mac checklist](guides/remote_access.md#setting-up-a-new-mac-fresh-bring-up-checklist) |
| **Start, stop** or sign everyone out | [Daily operations](guides/remote_access.md#daily-operations-start-phone-access-stop-revoke) |
| **Stop it in an emergency** | [Emergency stop](guides/operational_workflows.md#emergency-stop) |
| **Use** the assistant, back up, restore or move Macs | [Persistence and migration](guides/persistence_and_migration.md) |
| Find the right **skill** for a job | [The `secure-agent-host` plugin](../plugins/secure-agent-host/README.md) |
| Know what the agent **may do** | [Policy matrix](guides/operational_policy_matrix.md) |
| Connect a **local model** | [Local model](guides/local_model.md) |
| **Test** the live system | [Testing guidebook](testing/independent_testing_guidebook.md) |
| Repeat the **practice run** | [Rehearsal guide](testing/rehearsal_guide.md) |
| See **what passed** | [results/](results/) |
| See **what comes next** | [Status](planning/status.md) and [plan](planning/plan.md) |

| Folder | Holds | Written by |
| :--- | :--- | :--- |
| [guides/](guides/) | How to set up, start, use, back up and move | People |
| [testing/](testing/) | How to test, and the list of tests | People |
| [results/](results/) | What happened: reports, evidence, the test log and the progress picture | Scripts. Never edit the log or `progress.json` by hand |
| [planning/](planning/) | Work on this repository: status, plan and the [reorganisation](planning/reorganisation.md) | People |

**One place for each fact.** `status.md` holds the state of the work and doesn't repeat test results. `plan.md` holds the steps, and a box is ticked only when that step is done on the real host, or in the early test.
