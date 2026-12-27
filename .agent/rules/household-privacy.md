---
trigger: always_on
description: Keeps the owner's household and network details out of this repository, because it may be shared.
globs: "**/*"
---

## The Law

This repository MUST read as if any owner could use it. Details of the owner's own home, network or devices MUST go in the local project `~/Projects/hobby-projects/device-security-scan`, NEVER here. That includes skills, tests, examples, diagrams and commit messages.

**Why:** it's on GitHub and may be shared. Together, small facts give an attacker a map of the home, and git keeps old versions after a file is fixed.

## What goes where

| Kind of detail | Write here | Keep in `device-security-scan` |
| :--- | :--- | :--- |
| Routers and internet provider | "the home router", "the internet provider" | Brand, model, firmware, settings |
| Network | "the home network" | How it's connected, Wi-Fi names, addresses |
| Cameras, locks, TVs, sensors | "smart devices" | Brand, name, location, which network |
| Other software in use, such as a VPN | "another VPN" | Which one the owner has |
| Check results | The method and the expected result | What was found, and what is still weak |
| People | "the owner" | Names, accounts, whose device it is |

**Allowed here:** products this design chose or compared, such as Tailscale or OpenShell, and public facts about a company. The test is: *does this say what the owner has at home?* If yes, it doesn't belong here.

**The owner's own computers** go in the local project `~/Projects/new-macbook-setup`, NEVER here: models, chips, memory, delivery dates and what will happen to each one. Here, write "the host Mac".

## Invariants & Forbidden Actions

- NEVER copy text from `device-security-scan` into this repository. Link to its folder instead.
- NEVER use the owner's real brands or devices as an example or test question. Use a general word.
- NEVER list the banned brands in this repository, including in this rule. That would reveal them.
- If a detail is already here, copy it to the other project, check the copy, then make this version general. Tell the owner if it was already committed.
- NEVER rewrite git history without the owner's approval.

## Evaluation Checklist

- [ ] The changes name no brand, device, address or person from the owner's home
- [ ] Examples and test questions use general words
- [ ] The commit message follows the same rule
- [ ] `python3 scripts/check_private_words.py --all` finds nothing. It only knows the words on the owner's list, so read the changes too
- [ ] A new device, brand or name has been added to that list, which stays on the owner's computer
- [ ] `temp/` is still gitignored, and nothing from it is staged
- [ ] Before sharing: the git history has been checked too
