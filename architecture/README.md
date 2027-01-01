# Architecture

**What this describes**: a pattern for running a self-hosted AI agent safely on a personal computer. A Mac is the worked example, and it isn't tied to one model of Mac. Most of the pattern also applies to other systems: see [using another platform](technology_architecture.md#6-using-another-platform).

**Which parts are Mac-specific**
- General: intent, vision, principles, threats, applications and data.
- Mac-specific: [host_hardening.md](host_hardening.md), and the host, VM and firewall choices in the technology files. Another platform would get its own versions beside these.

**What stays out**: details of one owner's computers, memory sizes, routers or accounts. Those stay outside this repository.

For the short version, read [the design on one page](../ARCHITECTURE.md).

Read in this order. Each file answers one question. These files describe the full target; [the build order](design.md#3-build-order) says what comes first, and the [plan](../docs/planning/plan.md) has the steps.

| File | Question | Changes |
| :--- | :--- | :--- |
| [intent.md](intent.md) | Why does this exist, and what does it protect? | Rarely |
| [vision.md](vision.md) | What are we building, and what is success? | Rarely |
| [principles.md](principles.md) | What rules judge every choice? | Rarely |
| [threat_model.md](threat_model.md) | What can go wrong, what stops it, how do we test it? | With new threats |
| [design.md](design.md) | What is the solution in brief, and in what order do we build it? | Often |
| [information_systems_architecture.md](information_systems_architecture.md) | Which applications and data are there, and how do they interact? | Sometimes |
| [technology_architecture.md](technology_architecture.md) | Which machines, networks and products run it? | Often |
| [technology_matrix.md](technology_matrix.md) | What does each part do, and which product does it? | Often |
| [host_hardening.md](host_hardening.md) | How is the Mac itself protected, from everyday threats as well as the agent? | Sometimes |
| [common_practices.md](common_practices.md) | How does this compare with what others do? | Sometimes |
| [decisions/](decisions/) | Why did we choose that? | Add only; supersede, don't rewrite |
| [variants/two-computers/](variants/two-computers/README.md) | Optional: what would a second computer add? | While exploring |

**The main design runs on one computer.** Everything outside `variants/` is complete without a second one. A variant lists only what it changes, and the main design never depends on it.

**Conventions**
- These files describe the design as it should be. What is built and tested is on the [status board](../docs/planning/status.md), and why things changed is in `decisions/`.
- If two files disagree, the one higher in the table wins, except that `technology_matrix.md` always wins on products.
- Product names are decided in `technology_matrix.md` and explained in `decisions/`. `threat_model.md` names them only to say what enforces a control.
- Diagram sources are in `diagrams/*.mermaid`, plus `diagrams/overview.svg`, which is placed by hand. Edit the source, never the PNG, then re-render it.
- One file per view. Give a view its own folder only when it needs three or more files.

## Owner knowledge library

The [digital brain](digital_brain.md) keeps Personal and Research records separate. The main design stands alone.

## Diagrams

| To understand | Diagram | Explained in |
| :--- | :--- | :--- |
| Digital brain · logical view | [image](diagrams/digital_brain.png) · [source](diagrams/digital_brain.mermaid) | [Owner library](digital_brain.md) |
| Digital brain · physical view | [image](diagrams/digital_brain_physical.png) · [source](diagrams/digital_brain_physical.mermaid) | [Storage](digital_brain.md#physical-design) |
| Digital brain · capture and recall | [image](diagrams/digital_brain_sequence.png) · [source](diagrams/digital_brain_sequence.mermaid) | [Sequence](digital_brain.md#how-an-idea-becomes-an-answer) |
| The whole design on one page (one VM shown; the extra VMs are in "Machines and VMs") | [image](diagrams/overview.png) · [source](diagrams/overview.svg) | [technology_architecture.md](technology_architecture.md) |
| The three attack directions | [image](diagrams/attack_directions.png) · [source](diagrams/attack_directions.mermaid) | [intent.md](intent.md) |
| The roles, without products | [image](diagrams/roles_overview.png) · [source](diagrams/roles_overview.mermaid) | [vision.md](vision.md) |
| Applications and how they connect | [image](diagrams/application_components.png) · [source](diagrams/application_components.mermaid) | [information_systems_architecture.md](information_systems_architecture.md) |
| Where data lives and moves | [image](diagrams/data_zones.png) · [source](diagrams/data_zones.mermaid) | [information_systems_architecture.md](information_systems_architecture.md) |
| Machines and VMs | [image](diagrams/technology_topology.png) · [source](diagrams/technology_topology.mermaid) | [technology_architecture.md](technology_architecture.md) |
| Which connections are allowed or blocked | [image](diagrams/network_architecture.png) · [source](diagrams/network_architecture.mermaid) | [technology_architecture.md](technology_architecture.md) |
| The whole trip, from sign-in to result | [image](diagrams/flow_end_to_end.png) · [source](diagrams/flow_end_to_end.mermaid) | [information_systems_architecture.md](information_systems_architecture.md) |
| How the agent is pinned, built and loaded into its VM, and updated | [image](diagrams/flow_agent_install.png) · [source](diagrams/flow_agent_install.mermaid) | [technology_architecture.md](technology_architecture.md) |
| Signing in through the Guard: Nginx, oauth2-proxy and Entra | [image](diagrams/flow_guard_sign_in.png) · [source](diagrams/flow_guard_sign_in.mermaid) | [technology_architecture.md](technology_architecture.md) |
| Owner gives the agent a task | [image](diagrams/flow_owner_task.png) · [source](diagrams/flow_owner_task.mermaid) | [information_systems_architecture.md](information_systems_architecture.md) |
| Agent reads the web | [image](diagrams/flow_web_reading.png) · [source](diagrams/flow_web_reading.mermaid) | [information_systems_architecture.md](information_systems_architecture.md) |
| What Hermes keeps, and how it is exported and backed up | [image](diagrams/flow_persistence.png) · [source](diagrams/flow_persistence.mermaid) | [information_systems_architecture.md](information_systems_architecture.md) |
| A hijacked agent tries to leak data | [image](diagrams/flow_blocked_leak.png) · [source](diagrams/flow_blocked_leak.mermaid) | [information_systems_architecture.md](information_systems_architecture.md) |

These show the design. What has actually been tested so far is in the [progress diagram](../docs/results/rehearsal/progress.png).

To re-render one, from this folder: `mmdc -i diagrams/NAME.mermaid -o diagrams/NAME.png -s 2 -b white`. If `mmdc` can't find a browser, set `PUPPETEER_EXECUTABLE_PATH` to your Chrome binary.

To re-render the overview on a Mac, from this folder:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless --use-mock-keychain --user-data-dir="$(mktemp -d)" --hide-scrollbars --force-device-scale-factor=2 --window-size=1600,1174 --screenshot="$PWD/diagrams/overview.png" "file://$PWD/diagrams/overview.svg"
```
