# Freeing memory while you do other work

Shuts down the local model, Hermes and its virtual machine, and starts them again later. For the four-account services. Nothing is deleted. Run it in the project's folder. The owner types every `sudo` command.

This is not the emergency stop. If something looks wrong, use [Stop](../SKILL.md#stop).

## Contents

- [Shut down](#shut-down) • [Check](#check) • [Start again](#start-again) • [While it is off](#while-it-is-off)

## Shut down

Let running chats and jobs finish first. The sizes are from one Mac on 2027-01-01, and depend on the model.

1. Stop the services. The local model frees the most, about 4.5 GB.

```bash
sudo python3 scripts/install_four_account_daemons.py stop
```

2. Stop the virtual machine, about 0.8 GB. Step 1 leaves it running.

```bash
B="/Users/agenthost/Library/Application Support/secure-agent-host"
(cd / && sudo -u agenthost env HOME=/Users/agenthost TMPDIR="$B/tmp" \
  XDG_CONFIG_HOME="$B/xdg-config" XDG_DATA_HOME="$B/xdg-data" XDG_STATE_HOME="$B/xdg-state" \
  PATH=/opt/homebrew/bin:/usr/bin:/bin /opt/homebrew/bin/podman machine stop hermes-test)
```

Podman needs those settings to find the `agenthost` account's machine.

## Check

This changes nothing. No output means they are all stopped. A virtual machine from another program also shows here: look at the account name.

```bash
ps axo rss,user,comm | grep -E "llama-server|openshell|vfkit|gvproxy|Virtualization.VirtualMachine"
```

## Start again

```bash
sudo python3 scripts/install_four_account_daemons.py start
```

This starts the virtual machine too. Then run this skill's `scripts/start_environment.py --remote-status`. If the sandbox isn't `Ready`, follow step 3 of [applying-changes.md](applying-changes.md#steps).

**Not tested:** starting again after the virtual machine was stopped this way. Both stop steps worked on 2027-01-01.

## While it is off

| Part | What happens |
| :--- | :--- |
| Hermes chat, on the Mac and the phone | Doesn't answer |
| Export and backup timers | Stay on, and can show a "failed" message. A backup due while it is off isn't made |
| Saved notes and the Digital Brain viewer | Still work |
| Restarting the Mac | The services are set to start by themselves. Shut down again if you still need the memory |
