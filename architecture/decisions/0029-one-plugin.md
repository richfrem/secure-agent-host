# 0029: One plugin

**Status:** Accepted by the owner  
**Date:** 2027-01-01

Updates the names in [0020](0020-where-hermes-files-live.md), [0021](0021-where-scripts-live.md) and [0022](0022-root-scripts-that-stay.md). Their rules stand, except that replacing Hermes no longer means replacing one plugin.

## Decided

The three plugins `agent-sandbox`, `hermes-assistant` and `host-security` become one: `secure-agent-host`.

| Skill before | Skill now | Why |
| :--- | :--- | :--- |
| `managing-hermes-knowledge` | `managing-digital-brain` | It manages the owner's library on the Mac, not Hermes |
| `managing-hermes-data` | `exporting-and-backing-up-hermes` | Names the jobs. "Data" says little |
| `transferring-agent-work` | `delegating-code-to-agents` | Says what it is for: an agent works on the owner's code, and the owner reviews it |
| `securing-remote-access` | A reference in `running-agent-sandboxes` | It had no commands, and overlapped the Guard steps there |

The other five skills keep their names. Older decisions keep the old names in their text; only their links were changed. The [map](../../docs/planning/plugin-merge-map.json) lists every file's old and new path.

## Why

The skills need the same project and hand over to each other. Three plugins meant three READMEs and manifests, and links between plugins.

## What this costs

- Hermes can't be swapped by replacing one plugin. The plugin's README lists the skills that depend on it.
- `hardening-mac-hosts` can't be installed as a separate plugin for a Mac without an agent.
- Programs started from the old paths must be started again from the new ones: the Digital Brain viewer and its import job. The export and backup timers run an installed copy, and get the new one at their next install.
- Renamed skills start a new history in the test log.

## Undo

Revert the change, then reinstall the import job and restart the viewer from the old path.
