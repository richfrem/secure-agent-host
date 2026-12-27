# Implementation

How the design gets built, what is done and what comes next. The design itself, and the reasons for it, are in [architecture](../architecture/README.md).

**Start with [status.md](status.md).** It says what is being worked on, what comes next and what is waiting for the owner.

| Where | What it holds | Changes |
| :--- | :--- | :--- |
| [status.md](status.md) | The board: in progress, waiting for the owner, to do, blocked, done | Whenever work starts or finishes |
| [plan.md](plan.md) | The stages of the real build, in order, with the gate that ends each one | When the plan changes, or a real gate passes |
| [guides/](guides/) | How to do one part of the work: [checks and hardening](guides/discovery_and_hardening.md), a [local model](guides/local_model.md) and [remote access](guides/remote_access.md) | Sometimes |
| [operations/](operations/) | Using it day to day: what the agent [may do](operations/operational_policy_matrix.md) and the [routines](operations/operational_workflows.md), including the emergency stop | Sometimes |
| [rehearsal/](rehearsal/) | The practice run with made-up data: its [guide](rehearsal/rehearsal_guide.md), picture, results and test log | After every test run |

**One place for each fact**
- `status.md` holds the state of the work. It doesn't repeat test results.
- `rehearsal/progress.json` and `rehearsal/test-log.jsonl` hold test results. The scripts write them. Never edit them by hand.
- `plan.md` holds the steps. A box is ticked only when that step is done on the real host, or in the early test.
