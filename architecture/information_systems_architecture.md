# Information Systems Architecture

Which applications exist, how they interact, and what data they handle. Products and machines are in [technology_architecture.md](technology_architecture.md).

# Application architecture

## 1. Applications

![Application components](diagrams/application_components.png)

[Diagram source](diagrams/application_components.mermaid)

The Guard also writes to the audit service, and the Red Agent tests every component. Both are left off the diagram for clarity.

| Application | Responsibility | Trust |
| :--- | :--- | :--- |
| Guard | Signs in the owner | Trusted |
| VM manager | Starts and stops the VMs, passes on the owner's tasks | Trusted |
| Policy service | Decides which requests are allowed | Trusted |
| Credential service | Holds the relay's pass and any other keys, but never the model's. Adds them to approved requests | Trusted |
| Egress service | The only path out: filters, forwards | Trusted |
| Request checker | The only way to the model. Refuses anything it doesn't recognise, and adds the model's real key | Trusted |
| Start check | Stops a VM from starting unless the version, rules, checker and logs are right | Trusted |
| Audit service | Records requests, decisions and approvals | Trusted |
| Integrity check | Verifies skills and memory before the agent starts | Trusted |
| Agent | Plans and requests actions | Untrusted |
| Chat page | Lets me use the model without the agent. Has no tools and no files *(spike)* | Untrusted |
| Scout | Reads websites | Untrusted, disposable |
| Exec | Runs code | Untrusted, disposable |
| Model service | Cloud or local inference | External, or local and protected |
| Red Agent | Tests the controls | Test only |

## 2. Interfaces

| From | To | Purpose | Rule |
| :--- | :--- | :--- | :--- |
| Owner | Guard | Tasks, never approvals | Private network and passkey |
| Guard | VM manager | Pass on tasks | Signed-in owner only |
| VM manager | Agent | Tasks and results | Through the egress service, which has the only channel into a VM |
| Agent | Egress | Model, tool and API calls | Placeholder keys, allowlist |
| Chat page | Egress | Chat requests to the model | The model only, no sites *(spike)* |
| Egress | Request checker | Chat requests to the model | With the relay's pass. Never straight to the model |
| Request checker | Model service | A clean copy of each request | One fixed address, with the model's real key |
| Agent | Scout, Exec | Delegate work | One direction only *(spike)* |
| Scout | Egress | Fetch pages | Approved sites, logged |
| Exec | Egress | None at first | Everything blocked |
| Any untrusted application | Policy, credentials, audit log | None | No access |

# Data architecture

## 3. Where data lives

![Data zones](diagrams/data_zones.png)

[Diagram source](diagrams/data_zones.mermaid)

Every diagram uses these zones. They are **trust zones**: how far I trust what is inside. They aren't separate networks, because the VM, the computer's accounts and OpenShell's rules keep them apart.

| Zone | Usually called | What it holds | What the agent can reach |
| :--- | :--- | :--- | :--- |
| **Zone 1: Restricted** | Restricted zone, highest security zone, Zone A in some layered models | My own files, passwords and the local model | None, except the local model's chat, through zone 2 |
| **Zone 2: Management** | Management zone, control plane | The controls: gateway, rules, keys, log, request checker and the Guard | Can't change it. Its requests pass through |
| **Zone 3: Sandbox** | Sandbox zone, isolated workload zone | The VMs: agent, chat, Scout and Exec, with a copy of the work | It lives here |
| **Zone 4: External** | External zone, untrusted zone, internet | The internet, cloud services and the home network | Approved destinations only, through zone 2 |

The local model is in zone 1 because it is something to protect, not a control. The reasons for each choice are in [why it is arranged this way](../ARCHITECTURE.md#why-it-is-arranged-this-way).

Zone 2 has two segments, the way a network zone is divided into VLANs or security groups. They have the same trust level but different jobs:

- **Guard segment:** the way in. It takes requests from my devices, so it is the most likely to be attacked.
- **OpenShell segment:** runs the agent and controls the way out. It holds the relay's pass, the rules and the log.

The **request checker** is also in zone 2, but outside both segments. It is our own program, it holds the model's real key, and it doesn't run in OpenShell's account ([0006](decisions/0006-model-relay.md)).

By default the segments must not talk to each other. The one path between them is from the Guard to the OpenShell gateway. This separation is designed, not built: the Guard gets its own Mac account ([0005](decisions/0005-approvals-at-the-host.md)), and the gateway must require its own sign-in.

The names come from [terminology.json](terminology.json), which also lists the common names for each part. A test checks the diagrams against it. Architecture diagrams colour zone 1 light red, zone 2 light green, zone 3 light orange and zone 4 light grey. In the progress diagram, bright green and bright red boxes mean passed and failed.

Microsoft Entra and Tailscale are internet services, so they are in zone 4. I rely on them to say who I am and which devices are mine, but they get none of my files. Tailscale also has an app on each of my devices, and the traffic between those devices is encrypted.

There is no DMZ, because nothing here is open to the internet. The Guard does the job a DMZ server would do, but only my own devices can reach it.

## 4. Data and its handling

| Data | Class | Lives in | Agent access | Keep |
| :--- | :--- | :--- | :--- | :--- |
| Personal files, Keychain, SSH keys | Critical | Zone 1 | Never | Not managed here |
| Real API keys and tokens | Critical | Zone 2 | Never; sees placeholders | Until rotated |
| Policy | High | Zone 2 | None | Versioned in git |
| Approved skills and memory baseline | High | Zone 2 | Gets a checked copy | Versioned |
| Audit log | High | Zone 2 | None | To decide |
| Workspace files | High | Zone 3, as a copy | Read and write | Until the task ends |
| Conversations, tasks and scheduled jobs | High | Zone 3, with backups in zone 1 | Read and write; no access to the backups | Until deleted. Daily backups |
| Working memory | High | Zone 3, with backups in zone 1 | Proposes; the owner approves | Until removed |
| Exported documents | Untrusted | Zone 1, the owner's workspace | None. Fetched by the host | Up to the owner |
| Prompts and responses | High | Zones 3 and 4 | Read and write | Depends on the provider |
| Web content | Untrusted | Zone 3 | Read | Until the task ends |

**Rules**
- Moving data to a less trusted zone needs the owner or a policy decision.
- Data coming from a less trusted zone is untrusted until reviewed.
- Anything in the workspace may reach an approved model provider. Don't put data there that a provider must not see.
- Logs must not contain real credentials.

## 5. Main flows

"Supervisor" is the OpenShell control outside the VM. Every flow into or out of a VM passes through it, over one private channel. The agent's requests to sites and models don't go through the gateway.

### The whole trip, from sign-in to result

![The whole trip](diagrams/flow_end_to_end.png)

[Diagram source](diagrams/flow_end_to_end.mermaid)

The sections below show parts of this in more detail.

### I give the agent a task

![Owner gives the agent a task](diagrams/flow_owner_task.png)

[Diagram source](diagrams/flow_owner_task.mermaid)

### The agent reads the web

![Agent reads the web](diagrams/flow_web_reading.png)

[Diagram source](diagrams/flow_web_reading.mermaid)

The agent-to-Scout link is unproven *(spike)*.

### What Hermes keeps, and how it gets out

![What is kept, and where](diagrams/flow_persistence.png)

[Diagram source](diagrams/flow_persistence.mermaid)

Notes, research and briefings are fetched by the host on a timer, checked, and placed as plain documents. Code still takes the [workspace flow](#6-workspace-flow) below. Backups go to a separate folder ([0019](decisions/0019-persistent-assistant-and-owner-workspace.md)).

### A hijacked agent tries to leak data

![Hijacked agent tries to leak data](diagrams/flow_blocked_leak.png)

[Diagram source](diagrams/flow_blocked_leak.mermaid)

## 6. Workspace flow

The agent works on a copy. Nothing it changes reaches my real files until I accept it.

1. **Copy in.** Export only the project's tracked files (`git archive`), without the `.git` folder, and upload them. A shallow clone isn't enough, because it still carries the latest commit and the repository's details. First check for `.env`, key, token and cloud configuration files, and for keys inside ordinary files.
2. **Work.** The agent edits its copy freely inside the VM. Builds and tests run there too, not on the host.
3. **Copy out.** Download the result to a separate review folder, never over the original.
4. **Review as text.** Read the changes as a diff before opening the folder in an editor or running anything.
5. **Try it in a clean VM.** Build and run the changed project in a new sandbox with no agent, no keys and no network. If the changes add dependencies, include them in that sandbox's image.
6. **Accept.** Apply the reviewed changes to the real project myself. The agent never pushes.

The likeliest way onto the host is code I accept and then run. So the copy-out script checks before I read:

- **Refuse** links that point elsewhere (symlinks, hard links) and new executable files.
- **List first, with a warning**:
  - files that run by themselves: git hooks, `.husky/`, `.pre-commit-config.yaml`, `.claude/`, `.mcp.json`, `.vscode/`, `.envrc`, `mise.toml`, `.npmrc`, `Makefile` and other build files
  - new or changed dependencies and lockfiles, because installing them can run code
  - CI workflows, because they run with the repository's secrets once pushed
- **Block hidden characters that could disguise code** until I approve that exact file. Show every hidden character in the diff.
- **Leave out** the `.git` folder.

Use a terminal that doesn't let programs write to the clipboard.

**What this can't catch.** Harmful code can sit in an ordinary source file and look fine in a diff, and a clean VM only shows what happens during that run. So the first run is never on the host, and I keep changes small enough to read properly. If I don't understand a change, I don't accept it.

Steps 1, 3 and 5 should each be one short script, so the safe way is also the easy way.
