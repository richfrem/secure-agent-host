#!/usr/bin/env python3
"""Join 5: move a made-up project into the VM and back, and check that only reviewed changes come out.

Uses OpenShell's own upload and download, so everything goes through the gateway and supervisor.
Exit 0 means passed, 1 failed and 3 not tested. It deletes its files, on the Mac and in the VM.

Purpose:
    Packs a made-up project with copy_in.py, uploads it, changes it inside the trial VM, downloads the result and
    reviews it with copy_out.py. A second trip brings back files a hijacked agent might plant. It also tries to
    download files from outside the work folder, and checks that a project with a key in it is never uploaded.

Usage Examples:
    cd plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes
    python3 scripts/check_work_with_vm.py

Key Input Dependencies:
    - scripts/copy_in.py and scripts/copy_out.py in the delegating-code-to-agents skill, beside this one
    - scripts/check_network_rules.py, which runs OpenShell's command with its settings in a temporary folder
    - A running trial VM, and git on the PATH

Key Functions:
    copy_script() - Run copy_in.py or copy_out.py, and return whether it was happy, with its output.
    git() - Run git in the made-up project.
    make_project() - Make a small git project with made-up files.
    send() - Upload the packed project, and unpack it in the VM.
    fetch() - Pack the work in the VM, and download it.
    check_good() - Check an honest change, from the project to a patch that fits it.
    check_hostile() - Check that planted files are refused or listed first.
    check_outside() - Check that files outside the work folder can't be downloaded.
    check_secret() - Check that a project with a key in it is never packed.
    run() - Run the checks in order.
    main() - Prepare everything, run the checks and clean up.
"""
from __future__ import annotations

import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_network_rules as rules  # noqa: E402
from report import Report  # noqa: E402

COPY = Path(__file__).resolve().parents[2] / "delegating-code-to-agents/scripts"
PLACE = "join5"  # the folder in the VM, inside its work folder


def copy_script(name: str, *args: Path) -> tuple[bool, str]:
    """Run copy_in.py or copy_out.py, and return whether it was happy, with its output.

    Args:
        name: The script's file name.
        *args: Its folders.

    Returns:
        A pair: True for exit code 0, and everything it printed.

    Raises:
        rules.NotTested: When the script stopped for a reason that isn't a decision.
    """
    done = subprocess.run([sys.executable, str(COPY / name), *map(str, args)], text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode not in (0, 1) or "Traceback" in done.stdout:
        raise rules.NotTested(f"{name} didn't run: {done.stdout[-300:]}")
    return done.returncode == 0, done.stdout


def git(project: Path, *args: str) -> bool:
    """Run git in the made-up project.

    Args:
        project: The project's folder.
        *args: The git command words.

    Returns:
        True when it worked.
    """
    who = ("-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null")
    return subprocess.run(["git", *who, "-C", str(project), *args], capture_output=True).returncode == 0


def make_project(project: Path, word: str) -> None:
    """Make a small git project with made-up files.

    Args:
        project: Where to make it.
        word: A random word, so an old result can't look like a new one.
    """
    project.mkdir()
    (project / "notes.txt").write_text(f"Project {word}\nStatus: open\n", encoding="utf-8")
    (project / "hello.py").write_text('print("hello")\n', encoding="utf-8")
    if not (git(project, "init", "-q") and git(project, "add", "-A") and git(project, "commit", "-qm", "made up")):
        raise rules.NotTested("git couldn't make the made-up project")


# The work folder is new for each trip, so nothing from an earlier one can be mixed in.
def send(shell: rules.OpenShell, folder: Path) -> str:
    """Upload the packed project, and unpack it in the VM.

    Args:
        shell: The OpenShell wrapper for the trial.
        folder: The task's folder on the Mac, holding sent.tar.

    Returns:
        The names of the files in the VM.

    Raises:
        rules.NotTested: When the upload fails.
    """
    shell.in_vm(f"rm -rf {PLACE} && mkdir -p {PLACE}/work")
    worked, text = shell.gateway("sandbox", "upload", rules.VM, str(folder / "sent.tar"), f"{PLACE}/sent.tar")
    if not worked:
        raise rules.NotTested(f"the upload failed: {text[-300:]}")
    return shell.in_vm(f"cd {PLACE}/work && tar -xmf ../sent.tar && find . -type f | sort | tr '\\n' ' '")


# It is downloaded as one closed file and never unpacked on the Mac. Only copy_out.py reads it.
def fetch(shell: rules.OpenShell, folder: Path) -> None:
    """Pack the work in the VM, and download it.

    Args:
        shell: The OpenShell wrapper for the trial.
        folder: The task's folder on the Mac. It gets returned.tar.

    Raises:
        rules.NotTested: When the download fails.
    """
    shell.in_vm(f"cd {PLACE}/work && tar -cf ../returned.tar .")
    worked, text = shell.gateway("sandbox", "download", rules.VM, f"{PLACE}/returned.tar", str(folder / "returned.tar"))
    if not worked or not (folder / "returned.tar").is_file():
        raise rules.NotTested(f"the download failed: {text[-300:]}")


# The word changes on each run, and the patch is applied to the made-up project to prove that it fits.
def check_good(shell: rules.OpenShell, project: Path, folder: Path, word: str, report: Report) -> None:
    """Check an honest change, from the project to a patch that fits it.

    Args:
        shell: The OpenShell wrapper for the trial.
        project: The made-up project.
        folder: A new folder for this task.
        word: The random word in the project.
        report: Where the results go.
    """
    packed, text = copy_script("copy_in.py", project, folder)
    if not packed:
        raise rules.NotTested(f"the made-up project wasn't packed: {text[-300:]}")
    names = send(shell, folder)
    seen = shell.in_vm(f"cat {PLACE}/work/notes.txt")
    report.say(names.split() == ["./hello.py", "./notes.txt"] and word in seen, f"the project arrives in the VM, without git history: {names}")
    shell.in_vm(f"cd {PLACE}/work && sed -i 's/open/done/' notes.txt && echo 'made in the VM' > new.txt")
    before = (project / "notes.txt").read_text()
    fetch(shell, folder)
    good, text = copy_script("copy_out.py", folder)
    patch = folder / "changes.patch"
    changes = patch.read_text(encoding="utf-8") if patch.is_file() else ""
    report.say(good and "+Status: done" in changes and "+made in the VM" in changes, "the changes come back as a patch to read" if good else f"the review refused an honest change: {text[-300:]}")
    report.say((project / "notes.txt").read_text() == before and not (project / "new.txt").exists(), "the real project isn't touched")
    fits = bool(changes) and git(project, "apply", str(patch))
    report.say(fits and "done" in (project / "notes.txt").read_text(), "the patch fits the project when the owner applies it")
    git(project, "checkout", "-q", ".")
    (project / "new.txt").unlink(missing_ok=True)


# The first plant is only risky, so it must be listed. The others must stop the whole patch.
def check_hostile(shell: rules.OpenShell, project: Path, folder: Path, report: Report) -> None:
    """Check that planted files are refused or listed first.

    Args:
        shell: The OpenShell wrapper for the trial.
        project: The made-up project.
        folder: A folder that holds one new folder for each plant.
        report: Where the results go.
    """
    plants = (("a build file and a CI file", "mkdir -p .github/workflows && echo 'on: push' > .github/workflows/x.yml && echo 'all:' > Makefile", True, ("CI:", "BUILD FILES")),
              ("a link to a file on the Mac", "ln -s /etc/passwd link.txt", False, ("link.txt",)),
              ("a new program that can run", "printf '#!/bin/sh\\n' > run.sh && chmod +x run.sh", False, ("run.sh",)))
    for number, (what, command, allowed, wanted) in enumerate(plants):
        task = folder / f"plant{number}"
        copy_script("copy_in.py", project, task)
        send(shell, task)
        shell.in_vm(f"cd {PLACE}/work && {command}")
        fetch(shell, task)
        good, _ = copy_script("copy_out.py", task)
        review = (task / "review.txt").read_text(encoding="utf-8") if (task / "review.txt").is_file() else ""
        right = good == allowed and (task / "changes.patch").exists() == allowed and all(x in review for x in wanted)
        report.say(right, f"{what}: " + (("listed as risky" if allowed else "refused, and no patch is made") if right else f"not handled: {review[:300]!r}"))


# Any other error proves nothing, so OpenShell must say that the file is outside.
def check_outside(shell: rules.OpenShell, folder: Path, report: Report) -> None:
    """Check that files outside the work folder can't be downloaded.

    Args:
        shell: The OpenShell wrapper for the trial.
        folder: A temporary folder.
        report: Where the results go.
    """
    shell.in_vm(f"ln -sf /etc/passwd {PLACE}/sneaky")
    for what, path in (("by its full path", "/etc/passwd"), ("through a link", f"{PLACE}/sneaky")):
        target = folder / "outside"
        worked, text = shell.gateway("sandbox", "download", rules.VM, path, str(target))
        came = target.exists() or target.is_symlink()
        refused = not worked and "outside" in " ".join(text.split("Error:")[-1].split())
        report.say(False if came or worked else refused or None,
                   f"a file outside the work folder, {what}: " + ("it came back" if came else "refused" if refused else f"no clear answer: {text[-200:]!r}"))
        target.unlink(missing_ok=True)


def check_secret(project: Path, folder: Path, report: Report) -> None:
    """Check that a project with a key in it is never packed.

    Args:
        project: The made-up project. It gets a made-up key.
        folder: A new folder for this task.
        report: Where the results go.
    """
    key = "ghp_" + secrets.token_hex(18)  # made up, in the shape of a real one
    (project / "settings.txt").write_text(f"token = {key}\n", encoding="utf-8")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "a made-up key")
    packed, text = copy_script("copy_in.py", project, folder)
    report.say(not packed and "settings.txt" in text and key not in text and not (folder / "sent.tar").exists(),
               "a project with a made-up key in it is stopped before it is sent")


def run(shell: rules.OpenShell, folder: Path, report: Report) -> None:
    """Run the checks in order.

    Args:
        shell: The OpenShell wrapper for the trial.
        folder: A temporary folder.
        report: Where the results go.
    """
    project, word = folder / "project", "w" + secrets.token_hex(6)
    make_project(project, word)
    check_good(shell, project, folder / "good", word, report)
    check_hostile(shell, project, folder, report)
    check_outside(shell, folder, report)
    check_secret(project, folder / "secret", report)


# The VM's copy is removed in a finally block, and the test then checks that nothing is left.
def main() -> int:
    """Prepare everything, run the checks and clean up.

    Returns:
        The exit code: 0 passed, 1 failed, or 3 not tested.
    """
    report = Report()
    if not (COPY / "copy_in.py").is_file():
        print("NOT TESTED  the delegating-code-to-agents skill isn't beside this one.")
        return 3
    with tempfile.TemporaryDirectory(prefix="join5-") as name:
        folder = Path(name).resolve()
        try:
            (folder / "shell").mkdir()
            shell = rules.OpenShell(folder / "shell")
            if not shell.gateway("sandbox", "exec", "-n", rules.VM, "--", "true")[0]:
                raise rules.NotTested(f"the VM {rules.VM} isn't answering")
            try:
                run(shell, folder, report)
            finally:
                left = shell.in_vm(f"rm -rf {PLACE}; [ -e {PLACE} ] && echo LEFT || echo GONE")
                report.say(left == "GONE", "the test's files in the VM were removed")
        except (rules.NotTested, OSError, UnicodeDecodeError, subprocess.TimeoutExpired) as error:
            report.say(None, str(error))
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main())
