# How the agent gets into its VM

**Status: tried in the practice VM, not built for the real host.** It worked on OpenShell 0.1.12 on 2026-12-25, first with a harmless image and then with Hermes 1.1.1 ([decision 0010](../../../../../../architecture/decisions/0010-hermes-in-openshell-practice-vm.md)). The real build waits for OpenShell 0.1.13 or later with a Mac VM driver.

The agent is never installed inside a running VM. It is packed into an image on the owner's computer, and OpenShell makes a new VM's disk from that image.

| Step | Where | What happens |
| :--- | :--- | :--- |
| 1. Pin | `agent/Containerfile` in the project | Names one exact release, by version and fingerprint |
| 2. Build | The owner's computer, with Podman | Fetches that release and adds the tools the owner needs |
| 3. Hand over | From the owner's account to the agent's account | One image file, with a checksum. The owner keeps the file, and the agent's account can only read it |
| 4. Start | OpenShell, in the agent's account | Makes the disk and starts a new VM |
| 5. Test | `building-agent-sandboxes` ([testing.md](../../testing-agent-sandboxes/references/testing.md)) | Every envelope test, before any real work |

The first install follows the same steps. The only difference is step 1: the owner writes the pin, instead of Dependabot proposing it.

Why this way:

- **The fingerprint decides, not the version name.** If someone moves the name to other content, the build still gets the content that was checked. A fingerprint doesn't prove the release is safe.
- **Podman only builds.** On a Mac, its containers share one Linux VM. OpenShell gives each sandbox its own.
- **The agent can't replace itself for good.** Its rules allow no download site, and a new VM always starts from the image.

## Two ways to hand over the image

| | Image file (recommended) | Podman's own store |
| :--- | :--- | :--- |
| How | Export the image to a `.tar` file, then `--from ./rootfs.tar` | `--from localhost/NAME:VERSION` |
| Works across two accounts | Yes. The agent's account only needs to read the file | Only if that account can reach the owner's Podman, which gives it far too much control |
| If something is missing | It fails | For most names, OpenShell looks on the internet instead |
| Watch for | The file holds only the files. The image's start command and settings are lost, so set them again | OpenShell asks Docker first, then Podman |

The command and the gateway must run as the same user, so run it in the agent's account. The file may be up to 10 GB, unless the gateway's limit is changed.

## Steps to prove, in order

Copy exact commands here only after they have worked.

1. Prove the hand-over with a harmless image: export it, compare the checksum in the agent's account, and start a VM from it. **Proven 2026-12-25** with `alpine.tar` on OpenShell 0.1.12 ([0010](../../../../../../architecture/decisions/0010-hermes-in-openshell-practice-vm.md)).
2. Keep the file and its folder owned by the owner, and read-only for the agent's account. Otherwise that account could swap the file after the check. Test that it can't change, replace or delete it.
3. Check that a changed file is refused. OpenShell isn't documented to compare a checksum for a file, so our script must.
4. Build the real image. Never put a key, password or personal file in it: anyone with the file can read them.
5. Find the start command and settings that the agent's image normally supplies, and set only those it needs.
6. Check that the agent runs as an ordinary user in the VM, writing only where it should. OpenShell always uses `/sandbox` as the work folder, and the agent's image may expect another. **Proven 2026-12-25** with Hermes v1.1.1 (`uid=1000(sandbox)`, `HERMES_HOME=/sandbox/hermes-data`, `/opt/hermes` read-only in `--policy` at creation time).
7. Turn off its web page, chat links, add-ons, scheduled jobs, self-updates and usage reports.
8. Run every envelope test.

### What the 2026-12-25 rehearsal taught us

- `openshell sandbox create --from <tar>` stages the file into the gateway account's private folder (`rootfs-tar-staging`), so it must run **as the gateway account**, not the owner's account.
- OpenShell refuses `--from` tar staging unless `allow_driver_config = true` is set under `[openshell.drivers.vm]` in `gateway.toml` (not under `[openshell.gateway]`).
- Landlock filesystem policy is applied only when a VM is created (`--policy`). It cannot be changed on a live or stopped VM. Hermes needs `/opt/hermes` listed under `read_only`.
- Hermes ran cleanly inside 4 GB RAM (`mem_mib = 4096`) and 8 GB overlay disk (`overlay_disk_mib = 8192`). `trial_vm.py` gives every practice VM that disk size, because OpenShell won't start a VM whose disk differs from the setting.

**To save the image**, run `python3 scripts/save_hermes_image.py save` from this skill's folder. It copies the pinned image's files out of Podman without starting Hermes, checks the new file, then puts it and its checksum in the shared folder, read-only. Without `save` it only looks. After a changed pin, use `save --download --replace`.

**To make the practice VM again**, the owner runs `python3 scripts/make_hermes_vm.py` from this skill's folder. It is needed after `trial_vm.py trial` or a changed image, because a new trial has none of these settings. It is for the rehearsal only.

Steps 4 to 8 need an OpenShell release that is allowed to hold a real agent. Steps 1 to 3 can be practised without one.

For a newer release, see [updating the agent](looking-after.md#updating-the-agent). To change to another agent, see [switching](choosing-an-agent.md#5-switch).
