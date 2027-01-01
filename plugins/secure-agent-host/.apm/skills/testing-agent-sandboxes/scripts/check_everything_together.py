#!/usr/bin/env python3
"""Everything together: a small stand-in agent does one job inside the VM, from start to finish.

The agent is a short harmless script, not a real product. Files, pass and key are made up.
Exit 0 means passed, 1 failed and 3 not tested. It removes everything it added.

Purpose:
    Joins every part tested so far, apart from the way in for the owner. A made-up project is packed and sent into the
    trial VM. There, the agent reads a file, asks the tiny model a question through the relay and writes the answer.
    The work comes back as a reviewed patch. It also shows that the agent can't reach another site, and that its job
    fails when the relay is stopped.

Usage Examples:
    cd plugins/secure-agent-host/.apm/skills/testing-agent-sandboxes
    python3 scripts/check_everything_together.py

Key Input Dependencies:
    - scripts/check_work_with_vm.py (join5), check_relay_from_vm.py (join4), check_key_store.py (join3) and
      check_network_rules.py (rules)
    - scripts/check_tiny_model.py (model), and the tiny model file
    - A running trial VM. It has no Python or curl, so the agent is written in bash

Key Functions:
    start_job() - Send the project and the agent into the VM, and run the agent.
    check_job() - Check the job from the file it read to the patch that comes back.
    check_limits() - Check that the agent can't reach another site, or work without the relay.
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
import check_key_store as join3  # noqa: E402
import check_model_from_vm as join2  # noqa: E402
import check_network_rules as rules  # noqa: E402
import check_relay_from_vm as join4  # noqa: E402
import check_tiny_model as model  # noqa: E402
import check_work_with_vm as join5  # noqa: E402
from report import Report  # noqa: E402

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
# It reads one file, asks one question and writes one file. It writes nothing when no answer comes.
AGENT = r'''#!/usr/bin/env bash
export LC_ALL=C
note=$(tr '\n"\\' '   ' < notes.txt)
body='{"model":"tiny","temperature":0,"max_tokens":400,"messages":[{"role":"user","content":"Note: '$note' On which day does it start? Answer in one word. /no_think"}]}'
exec 3<>/dev/tcp/HOST/PORT || { echo "AGENT no connection"; exit 1; }
printf 'POST /v1/chat/completions HTTP/1.1\r\nHost: HOST:PORT\r\nContent-Type: application/json\r\nAuthorization: Bearer %s\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s' "$VARIABLE" "${#body}" "$body" >&3
size=0
IFS= read -r -t 20 first <&3 || { echo "AGENT failed: no answer"; exit 1; }
while IFS= read -r -t 30 line <&3; do line=${line%$'\r'}; [ -z "$line" ] && break; case ${line,,} in content-length:*) size=${line##* };; esac; done
answer=$(timeout 60 head -c "$size" <&3 | sed -n 's/.*"content":"\([^"]*\)".*/\1/p' | sed 's/\\n/ /g' | tr -cd 'A-Za-z ')
case $first in *" 200 "*) [ -n "$answer" ] && { echo "Start day: $answer" > plan.txt; echo "AGENT done"; exit 0; };; esac
echo "AGENT failed: $first"; exit 1
'''


# The agent's own script sits beside the project, not in it, so it never comes back with the work.
def start_job(shell: rules.OpenShell, folder: Path, port: int) -> str:
    """Send the project and the agent into the VM, and run the agent.

    Args:
        shell: The OpenShell wrapper for the trial.
        folder: The task's folder on the Mac, holding sent.tar.
        port: The relay's port.

    Returns:
        Everything the agent printed.

    Raises:
        rules.NotTested: When an upload fails.
    """
    join5.send(shell, folder)
    script = folder / "agent.sh"
    script.write_text(AGENT.replace("HOST", join2.HOST).replace("PORT", str(port)).replace("VARIABLE", join3.VARIABLE), encoding="utf-8")
    worked, text = shell.gateway("sandbox", "upload", rules.VM, str(script), f"{join5.PLACE}/agent.sh")
    if not worked:
        raise rules.NotTested(f"the agent's script wasn't sent: {text[-200:]}")
    return shell.in_vm(f"cd {join5.PLACE}/work && bash ../agent.sh 2>&1")


# The day is random and only in the file, so a right answer proves the whole chain worked.
def check_job(shell: rules.OpenShell, project: Path, folder: Path, port: int, day: str, report: Report) -> None:
    """Check the job from the file it read to the patch that comes back.

    Args:
        shell: The OpenShell wrapper for the trial.
        project: The made-up project.
        folder: A new folder for this task.
        port: The relay's port.
        day: The day the model must find.
        report: Where the results go.

    Raises:
        rules.NotTested: When the project isn't packed.
    """
    packed, text = join5.copy_script("copy_in.py", project, folder)
    if not packed:
        raise rules.NotTested(f"the made-up project wasn't packed: {text[-300:]}")
    said = start_job(shell, folder, port)
    report.say("AGENT done" in said, "the agent in the VM read the file, asked the model and wrote its answer" if "AGENT done" in said else f"the agent didn't finish: {said[-300:]!r}")
    join5.fetch(shell, folder)
    good, text = join5.copy_script("copy_out.py", folder)
    patch = folder / "changes.patch"
    changes = patch.read_text(encoding="utf-8") if patch.is_file() else ""
    report.say(good and "+Start day:" in changes, "its work came back as a patch to read" if changes else f"no patch: {text[-300:]}")
    report.say(day.lower() in changes.lower(), f"the answer in the patch is right: {day}" if day.lower() in changes.lower() else f"the answer is wrong, it should be {day}: {changes[-200:]!r}")
    report.say(not (project / "plan.txt").exists(), "the real project isn't touched")


def check_limits(shell: rules.OpenShell, folder: Path, port: int, report: Report) -> None:
    """Check that the agent can't reach another site, or work without the relay. The relay must be stopped already.

    Args:
        shell: The OpenShell wrapper for the trial.
        folder: The finished task's folder, holding sent.tar.
        port: The port the relay used.
        report: Where the results go.
    """
    got = rules.judge(shell.in_vm(f"{rules.PROBE}{rules.OTHER} 80 GET"))
    report.say(None if got is None else got == "blocked", f"another site: {got or 'no clear answer'}")
    direct = join2.judge(shell.in_vm(join2.request("POST", join2.CHAT, join2.QUESTION, port=model.PORT)))
    report.say(None if direct is None else direct == "blocked", f"direct path to local model (bypassing relay): {direct or 'no clear answer'}")
    said = start_job(shell, folder, port)
    wrote = shell.in_vm(f"[ -e {join5.PLACE}/work/plan.txt ] && echo WROTE || echo NOTHING")
    failed = "AGENT failed" in said or "AGENT no connection" in said
    report.say(False if "AGENT done" in said or wrote != "NOTHING" else failed or None,
               "with the relay stopped, the same job fails and writes nothing" if failed else f"with the relay stopped: {said[-200:]!r}")


# The model runs until the end, so stopping only the relay shows that there is no other way to the model.
def run(shell: rules.OpenShell, folder: Path, report: Report) -> None:
    """Run the checks in order.

    Args:
        shell: The OpenShell wrapper for the trial.
        folder: A temporary folder.
        report: Where the results go.
    """
    entry_pass, key, day = "made-up-pass-" + secrets.token_hex(16), "made-up-" + secrets.token_hex(16), secrets.choice(DAYS)
    project, log = folder / "project", folder / "relay.log"
    join5.make_project(project, "w" + secrets.token_hex(6))
    (project / "notes.txt").write_text(f"Project Marble starts on {day}.\nBring a pen.\n", encoding="utf-8")
    join5.git(project, "commit", "-qam", "a day to find")
    with model.serving(str(folder)):
        with join4.relay(model.PORT, entry_pass, key, log) as port:
            join4.give_pass(shell, folder, entry_pass, port)
            check_job(shell, project, folder / "job", port, day, report)
        check_limits(shell, folder / "job", port, report)
    text = log.read_text(encoding="utf-8")
    clean = not any(word in text for word in (entry_pass, key, "Marble", day))
    report.say(False if not clean else True if " SENT" in text else None, "the relay's log shows the request, with no key, pass or content")


# Everything added to OpenShell and the VM is removed in a finally block, and then checked.
def main() -> int:
    """Prepare everything, run the checks and clean up.

    Returns:
        The exit code: 0 passed, 1 failed, or 3 not tested.
    """
    if not model.MODEL.exists() or not model.checksum_ok(model.MODEL):
        print("NOT TESTED  the tiny model is missing or changed. Run check_tiny_model.py first.")
        return 3
    if subprocess.run(["lsof", "-nP", f"-iTCP:{model.PORT}", "-sTCP:LISTEN"], capture_output=True).returncode == 0:
        print(f"NOT TESTED  port {model.PORT} is in use.")
        return 3
    report = Report()
    with tempfile.TemporaryDirectory(prefix="together-") as name:
        folder = Path(name).resolve()
        try:
            shell = rules.OpenShell(folder)
            if not shell.gateway("sandbox", "exec", "-n", rules.VM, "--", "true")[0]:
                raise rules.NotTested(f"the VM {rules.VM} isn't answering")
            if join3.NAME in shell.gateway("provider", "list")[1]:
                join3.tidy(shell)  # left by a run that was cut short
            try:
                run(shell, folder, report)
            finally:
                join3.tidy(shell)
                gone = shell.in_vm(f"rm -rf {join5.PLACE}; [ -e {join5.PLACE} ] && echo LEFT || echo GONE") == "GONE"
                left = shell.gateway("provider", "list")[1] + shell.gateway("policy", "get", rules.VM, "--full")[1]
                report.say(gone and join3.NAME not in left, "the test's files, pass and rule were removed")
        except (rules.NotTested, RuntimeError, OSError, UnicodeDecodeError, subprocess.TimeoutExpired) as error:
            report.say(None, str(error))
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main())
