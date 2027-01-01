# Backups and restoring

## Contents

- [What a backup holds](#what-a-backup-holds) • [Make and prove one](#make-and-prove-one) • [Restore](#restore) • [When it fails](#when-it-fails)

## What a backup holds

| Kept | Left out |
| :--- | :--- |
| Conversations, memory, tasks, scheduled jobs (paused) and files in `/sandbox/work` | Passes, keys and settings. Setting up the sandbox writes new ones |
| | Links, special files, and files that can't be read or are over 256 MB. Each is named in a `NOTE` |

A backup is **private**: it holds whole conversations. It is one file, readable only by the owner, in `~/Library/Application Support/secure-agent-host/backups/`. It isn't encrypted by itself, so keep any other copy on an encrypted disk.

The newest 14 automatic backups are kept. A labelled one is never deleted automatically.

## Make and prove one

```bash
python3 scripts/hermes_backup.py create --label before-update --rehearse
python3 scripts/hermes_backup.py verify FILE
```

| Check | Proves |
| :--- | :--- |
| `verify` | The file is complete and its databases open. The sandbox isn't needed |
| `rehearse` | Hermes can load it. It is restored into a scratch folder in the sandbox, compared, and deleted |

## Restore

A restore **replaces** the live data. Get the owner's yes for the exact file and sandbox first.

1. `hermes_backup.py verify FILE`, and tell the owner its date
2. `hermes_backup.py rehearse FILE`
3. `hermes_backup.py restore FILE --yes`. It stops Hermes, backs up what is there, then restores
4. Check that an old conversation opens and a known memory is there
5. The owner turns the scheduled jobs back on, in Hermes. They come back paused, so nothing runs by surprise

To practise on another sandbox, put `--sandbox NAME` before the action.

## When it fails

| Message | Do |
| :--- | :--- |
| `OpenShell can't reach the sandbox` | Start it with the host's own tools, then try again |
| `the contents don't match the manifest` | Don't use that file. Take the one before it |
| A failed restore | It names the safety copy it made first. Restore that one |
| `NOTE: it holds a copy of a disposable pass` | Tell the owner which pass to replace. The backup is still good |
