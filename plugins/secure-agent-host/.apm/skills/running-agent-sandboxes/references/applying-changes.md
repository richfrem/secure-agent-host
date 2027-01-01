# Applying a merged change to the live services

Merging changes nothing that is running. Use this after pulling `main`, for the four-account services. Run it in the project's folder. The owner types every `sudo` command. Browser sessions end briefly.

## Contents

- [Steps](#steps) • [Running a step twice](#running-a-step-twice)

## Steps

Stop at the first failure.

1. Back up with the `exporting-and-backing-up-hermes` skill, and check that the backup was rehearsed.
2. Install, then restart. `install` alone leaves the old files running.

```bash
sudo python3 scripts/install_four_account_daemons.py install --site HOST.ts.net
sudo python3 scripts/install_four_account_daemons.py stop
sudo python3 scripts/install_four_account_daemons.py start
```

3. Check that the sandbox is `Ready`. If it isn't, run the same command with `sandbox start hermes-dev`.

```bash
export XDG_CONFIG_HOME="$PWD/temp/podman-sandbox-trial/xdg-config"
export XDG_DATA_HOME="$PWD/temp/podman-sandbox-trial/xdg-data"
export XDG_STATE_HOME="$PWD/temp/podman-sandbox-trial/xdg-state"
temp/upstream-build/bin/openshell sandbox list
```

4. Put the settings into the sandbox. Nothing is deleted.

```bash
sudo python3 scripts/provision_agenthost_sandbox.py --configure-only
```

5. With the `exporting-and-backing-up-hermes` skill: send the project list, install the timers, then run one export. Without that export, a timer that was off reads as late.
6. Check the result: this skill's `scripts/start_environment.py --remote-status` must show `PASS` on every line.

## Running a step twice

| Step | A second run |
| :--- | :--- |
| `install` | Keeps the existing keys. Running services keep their old files |
| `start` | Says the services were already running. Restarts nothing |
| `stop` | Says they were already stopped |
| `--configure-only` | Writes the settings again and restarts Hermes. Adds only missing jobs |
