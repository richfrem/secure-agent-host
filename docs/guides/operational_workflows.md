# Operational Workflows

**Status**: The assistant, its export and backups are in use on the development Mac: see [persistence and migration](persistence_and_migration.md). For code tasks, only the emergency stop and the copy scripts are built and tested · **Date**: 2026-12-28

Day-to-day use once stage 2 is built. Commands follow upstream `openshelld` (schema v2) and `openshell` CLI `v0.1.14`+ ([0014](../../architecture/decisions/0014-upstream-openshelld-podman-trial.md)). Check each one on the version you install. `NAME` is the sandbox.

## Do a task

The copy scripts are in the [`delegating-code-to-agents`](../../plugins/secure-agent-host/.apm/skills/delegating-code-to-agents/SKILL.md) skill. Run these from the project's folder.

1. **Copy in**: `python3 plugins/secure-agent-host/.apm/skills/delegating-code-to-agents/scripts/copy_in.py PROJECT FOLDER`, with a new folder outside the project. To send only one folder of a project, give that folder as `PROJECT`. Uploading isn't built yet
2. **Start**: `scripts/start.sh NAME`, which runs the start check first, then `openshell sandbox connect NAME`
3. **Work**: give the agent its task. In stage 2, refuse every request for a new site. Later, review each one:
   ```sh
   openshell rule get NAME --status pending
   openshell rule approve NAME --chunk-id ID
   openshell rule reject NAME --chunk-id ID --reason "Why"
   ```
   Never use `approve-all`.
4. **Copy out**: `python3 plugins/secure-agent-host/.apm/skills/delegating-code-to-agents/scripts/copy_out.py FOLDER`, then read `review.txt`. If a file has hidden characters that could disguise code, it stops and prints how to approve that file. Approve it only after looking. Downloading isn't built yet
5. **Try it**: `scripts/try-out.sh PROJECT` builds and runs it in a clean sandbox
6. **Accept**: apply the changes to the real project myself. Check new dependencies and CI changes before running or pushing anything
7. **Finish**: `openshell sandbox stop NAME`

Full rules: [workspace flow](../../architecture/information_systems_architecture.md#6-workspace-flow) and [policy matrix](operational_policy_matrix.md).

## Check on it

| Look at | Command |
| :--- | :--- |
| Validate gateway config | `python3 plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/scripts/openshelld_profile.py check --config FILE && openshelld --config FILE config preflight` |
| Verify build provenance | `python3 plugins/secure-agent-host/.apm/skills/building-agent-sandboxes/scripts/openshelld_profile.py verify-provenance --manifest FILE --binary openshelld` |
| Is OpenShell healthy? | `openshell status` |
| Recent activity | `openshell logs NAME --since 5m --source sandbox` |
| Full record | The detailed event log (OCSF) files |
| Cost | The provider's usage page |

Investigate repeated blocked requests to the same unknown site. The agent may have read something malicious.

## Emergency stop

**Quickest:** `python3 scripts/stop_agent.py ACCOUNT`, with the name of the agent's Mac account. It stops everything that account runs. If the account had timed jobs, it saves them in `/var/root` and switches them off. It then watches for 15 seconds, or 75 if there were timed jobs, and says NOT CHECKED if it can't be sure.

It needs an administrator. From a standard account it stops nothing, and prints the `su` command to use. **If in doubt, shut down the Mac.**

Tested on 2026-12-25 with the rehearsal VM, including a program that ignored a polite stop and a service that restarted itself. The part for timed jobs is newer and hasn't been tested for real. Test it all again on the real host.

Or one step at a time:

1. **Stop the agent**: `openshell sandbox stop NAME`
2. **If that fails**, stop the gateway (`openshelld`) as the agent's own account (`agenthost`), not mine. On Linux packages use `systemctl --user stop openshelld`. On macOS, stop the `openshelld` process/service, then confirm that its sandboxes have stopped
3. **If still unsure**, disconnect the network
4. **Revoke the agent's key** at the provider, from another device
5. **Keep the logs** before deleting anything
6. **Find the cause.** Run every test again before restarting

If it may have reached the Mac, follow [host hardening section 7](../../architecture/host_hardening.md#7-if-something-goes-wrong).

## Routine

The `workspace_schedule.py` and `hermes_backup.py` scripts are in the [`exporting-and-backing-up-hermes`](../../plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes/SKILL.md) skill. Run them from that folder, with `python3 scripts/` in front.

| When | Do |
| :--- | :--- |
| Weekly | `workspace_schedule.py status`. Read what was refused |
| Monthly | `hermes_backup.py rehearse` on the newest backup |
| New code project | Use a new sandbox, not the assistant's. Copy out any work first. Never delete the assistant's sandbox by hand: use `provision_agenthost_sandbox.py --recreate`, which backs it up |
| Weekly | Skim blocked requests and cost. Check that the protected log copy is up to date |
| When a GitHub alert arrives | Read it. For a critical OpenShell flaw, stop using the agent until it is updated |
| Monthly | Check advisories for the agent and other tools; update macOS |
| Before an upgrade | Read the release notes, record the new version, and rerun every test |
| Every 90 days | Replace the agent's key |
