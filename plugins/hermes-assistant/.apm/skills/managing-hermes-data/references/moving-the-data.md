# Moving the data to another Mac

This is the data's part only. Building the host on the new Mac comes first, and is in the `secure-agent-host` project's guide, `docs/guides/persistence_and_migration.md`.

**Move two things:** one backup file and the workspace folder. **Never move** a pass, key, certificate or the sandbox itself. They are made again on the new Mac.

1. **On the old Mac**, the owner pauses the scheduled jobs. Then:
   ```bash
   python3 scripts/hermes_workspace_sync.py export
   python3 scripts/hermes_backup.py create --label moving --rehearse
   shasum -a 256 "$HOME/Library/Application Support/secure-agent-host/backups/"hermes-*-moving.tar
   ```
2. **Copy** both over a cable or an encrypted disk. Compare the SHA-256 on the new Mac
3. **On the new Mac**, once an empty Hermes passes the host's tests:
   ```bash
   python3 scripts/hermes_workspace_sync.py init --workspace FOLDER
   python3 scripts/hermes_backup.py verify FILE
   python3 scripts/hermes_backup.py restore FILE --yes
   python3 scripts/hermes_workspace_sync.py push-index
   python3 scripts/workspace_schedule.py install
   ```
4. Open an old conversation, check a memory, and resume the jobs. Wait for one export and one backup from the timers
5. Turn the timers off on the old Mac with `workspace_schedule.py uninstall`. **Only one Mac may run the live copy**, or the two drift apart

A move between two Macs has not been tested. Backup, delete, recreate and restore on one Mac has.
