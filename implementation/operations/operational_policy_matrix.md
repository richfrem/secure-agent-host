# Operational Policy Matrix

**Status**: Proposed · **Date**: 2026-12-23

What the agent may do. "Enforced by" must be something outside the agent.

🟢 **Free**: no prompt · 🟡 **Ask**: I approve it · 🔴 **Blocked**: not possible

## Core, stages 1 and 2

| Area | Action | Policy | Enforced by |
| :--- | :--- | :--- | :--- |
| **Files** | Read, change or delete files in its own workspace | 🟢 Free | It is a copy |
| | Read or change my real files | 🔴 Blocked | VM, no shared folders, separate account |
| | Put its changes into my real project | 🟡 Ask | I review the diff and apply it |
| **Code** | Run code and commands in its VM | 🟢 Free | VM boundary |
| | Run anything on the Mac | 🔴 Blocked | VM boundary |
| | Install packages while running | 🔴 Blocked | No approved package site; build them into the image |
| **Network** | Call its model provider | 🟢 Free | OpenShell policy and the request checker |
| | Reach a new site | 🔴 Blocked in stage 2, then 🟡 Ask | Blocked until I approve it in OpenShell |
| | Reach my home network or Mac services | 🔴 Blocked | OpenShell |
| | Receive connections | 🔴 Blocked | No network interface in the VM |
| **Secrets** | Use its own key through OpenShell | 🟢 Free | Placeholder swapped outside the VM |
| | See any real key | 🔴 Blocked | OpenShell providers |
| **Git** | Commit in its own copy | 🟢 Free | It is a copy |
| | Push, or open a pull request | 🔴 Blocked | No approved site and no key |
| **Control** | Change its policy, limits or logs | 🔴 Blocked | Stored outside the VM |

## With add-ons

| Add-on | Action | Policy | Enforced by |
| :--- | :--- | :--- | :--- |
| Web reading | Read approved sites through Scout | 🟢 Free | Scout's own policy |
| | Submit forms, sign in or buy | 🔴 Blocked | Read-only requests, no accounts |
| Memory and skills | Use reviewed skills and memory | 🟢 Free | Hash check at start |
| | Keep a new or changed one | 🟡 Ask | I review the diff |
| | Install from a marketplace | 🔴 Blocked | No approved site |
| Local model | Call it through OpenShell | 🟢 Free | OpenShell and the request checker's pass. The agent never gets the model server's key |
| | Call it directly | 🔴 Blocked | No network interface in the VM |
| Remote access | Take tasks from me | 🟢 Free | Guard sign-in |
| | Approve anything | 🔴 Blocked | Approvals work only at the host ([0005](../../architecture/decisions/0005-approvals-at-the-host.md)) |
| Chat notifications | Send me an alert | 🟢 Free | One approved request |
| | Act on a chat message | 🔴 Blocked | No incoming chat |

## Rules for approving

- Read the full destination, not just the site's familiar name.
- If I don't know why the agent needs it, refuse.
- If I approve the same thing twice, decide it properly in the policy file.
- An approval lasts until the sandbox is recreated.
