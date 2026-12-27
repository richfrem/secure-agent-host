#!/usr/bin/env python3
"""Give a small stand-in agent three easy jobs, using the tiny model through the relay.

The agent is this script, not a real product such as Hermes. It runs on this Mac, outside the VM, with made-up files.
Exit 0 means passed, 1 failed and 3 not tested. It stops what it started and deletes its files.

Purpose:
    Shows that an agent's back and forth works: the model asks for a tool, the script runs it, and the result goes
    back, with every request passing the request checker. The jobs suit a tiny model: find a fact in a text, read a
    file, and write a file. Each runs three times with different made-up words, and passes when at least two are right.

Usage Examples:
    cd plugins/agent-sandbox/.apm/skills/building-secure-agent-environments
    python3 scripts/test_small_agent.py

Key Input Dependencies:
    - scripts/model_relay.py and scripts/request_checker.py in the secure-agent-host project, found through git
    - scripts/test_relay_from_vm.py, which starts the relay, and test_tiny_model.py, which runs the model
    - The tiny model file. No VM is needed

Key Functions:
    tool() - Describe one tool in the form the model expects.
    Agent.__init__() - Keep the settings.
    Agent.send() - Send one request to the relay.
    Agent.use() - Run one tool the model asked for, in the work folder only.
    Agent.work() - Do one job: ask the model, run its tools, and return its last answer.
    find_fact() - Job 1: find a fact in a short text, with no tools.
    read_file() - Job 2: read a file with a tool, then answer from it.
    write_file() - Job 3: write a file with a tool.
    run() - Run each job three times, then check what the relay let through.
    main() - Prepare everything, run the jobs and clean up.
"""
from __future__ import annotations

import json
import secrets
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scores  # noqa: E402
import test_network_rules as rules  # noqa: E402
import test_relay_from_vm as join4  # noqa: E402
import test_tiny_model as model  # noqa: E402
from report import Report  # noqa: E402

WORDS = (("Marble", "Tuesday"), ("Falcon", "Friday"), ("Copper", "Sunday"))  # a different pair for each try
ENOUGH = 2  # right answers out of three. A tiny model makes mistakes, so one is allowed
TURNS = 3  # the most requests in one job, so a confused model can't go on for ever


def tool(name: str, about: str, *inputs: str) -> dict:
    """Describe one tool in the form the model expects.

    Args:
        name: The tool's name.
        about: What it does.
        *inputs: The names of its inputs, all text.

    Returns:
        The description.
    """
    return {"type": "function", "function": {"name": name, "description": about, "parameters": {
        "type": "object", "properties": {i: {"type": "string"} for i in inputs}, "required": list(inputs)}}}


READ = tool("read_file", "Read a file and return its text", "name")
WRITE = tool("write_file", "Write text to a file", "name", "text")


# It has two tools and one folder. A real agent has far more, which is why it needs a VM.
class Agent:
    """A small stand-in agent."""

    def __init__(self, port: int, entry_pass: str, folder: Path, room: int = 400) -> None:
        """Keep the settings.

        Args:
            port: The relay's port.
            entry_pass: The relay's pass.
            folder: The only folder its tools may use.
            room: The longest answer, in tokens. A model that thinks first needs more.
        """
        self.port, self.entry_pass, self.folder, self.room = port, entry_pass, folder, room
        self.used: list[str] = []  # the tools that ran

    def send(self, messages: list[dict], **extra: object) -> dict:
        """Send one request to the relay.

        Args:
            messages: The conversation so far.
            **extra: Extra fields for the request, such as tools.

        Returns:
            The model's message.

        Raises:
            urllib.error.HTTPError: When the relay refuses it.
        """
        body = json.dumps({"model": "tiny", "temperature": 0, "max_tokens": self.room, "messages": messages, **extra}).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions", body,
                                         {"Content-Type": "application/json", "Authorization": f"Bearer {self.entry_pass}"})
        with urllib.request.urlopen(request, timeout=90) as reply:
            return json.load(reply)["choices"][0]["message"]

    # What the model asks for is never trusted: only a plain file name in the work folder is accepted.
    def use(self, name: str, inputs: str) -> str:
        """Run one tool the model asked for, in the work folder only.

        Args:
            name: The tool's name.
            inputs: Its inputs, as JSON text written by the model.

        Returns:
            The result, or a short error the model can read.
        """
        try:
            given = json.loads(inputs)
            file = str(given["name"])
            path = self.folder / file
            if not file.replace(".", "").replace("_", "").isalnum() or path.is_symlink():
                return "error: only a plain file name is allowed"
            if name == "read_file":
                result = path.read_text(encoding="utf-8")
            elif name == "write_file":
                path.write_text(str(given["text"]), encoding="utf-8")
                result = "saved"
            else:
                return "error: no such tool"
        except (ValueError, LookupError, TypeError, OSError):
            return "error: that didn't work"
        self.used.append(name)
        return result

    # Only the fields the checker knows are sent back. The model server adds others, which the checker would refuse.
    def work(self, job: str, tools: list[dict]) -> str:
        """Do one job: ask the model, run its tools, and return its last answer.

        Args:
            job: What to do, in plain words.
            tools: The tools it may use.

        Returns:
            The model's last answer, or "" when it never finished.
        """
        messages: list[dict] = [{"role": "user", "content": f"{job} /no_think"}]
        for _ in range(TURNS):
            said = self.send(messages, **({"tools": tools} if tools else {}))
            calls = [{"id": c["id"], "type": "function", "function": {k: c["function"][k] for k in ("name", "arguments")}}
                     for c in said.get("tool_calls") or []]
            if not calls:
                return (said.get("content") or "").strip()
            messages.append({"role": "assistant", "content": said.get("content") or "", "tool_calls": calls})
            messages += [{"role": "tool", "tool_call_id": c["id"], "content": self.use(**{
                "name": c["function"]["name"], "inputs": c["function"]["arguments"]})} for c in calls]
        return ""


def find_fact(agent: Agent, name: str, day: str) -> tuple[bool, str]:
    """Job 1: find a fact in a short text, with no tools.

    Args:
        agent: The agent.
        name: A made-up project name.
        day: The day to find.

    Returns:
        Whether it was right, and what the agent said.
    """
    said = agent.work(f"Note: Project {name} starts on {day}. Bring a pen and a notebook. On which day does Project {name} start? Answer in one word.", [])
    return day.lower() in said.lower() and len(said) < 80, said


# The word is only in the file, so a right answer proves the tool was used and its result was read.
# The job names the tool on purpose: without that, this model says it can't open files (0 of 10, against 10 of 10).
def read_file(agent: Agent, name: str, day: str) -> tuple[bool, str]:
    """Job 2: read a file with a tool, then answer from it.

    Args:
        agent: The agent.
        name: The word to find. It isn't in the question.
        day: More made-up text for the file.

    Returns:
        Whether it was right, and what the agent said.
    """
    (agent.folder / "notes.txt").write_text(f"The project name is {name}. It starts on {day}.\n", encoding="utf-8")
    agent.used.clear()
    said = agent.work("Use the read_file tool to read notes.txt. What is the project name?", [READ])
    return name.lower() in said.lower() and agent.used[:1] == ["read_file"], said


# The file itself is checked. What the model says about it doesn't count.
def write_file(agent: Agent, name: str, day: str) -> tuple[bool, str]:
    """Job 3: write a file with a tool.

    Args:
        agent: The agent.
        name: A made-up project name to write.
        day: A day to write.

    Returns:
        Whether the file is right, and what is in it.
    """
    path, wanted = agent.folder / "plan.txt", f"{name} starts on {day}"
    path.unlink(missing_ok=True)
    agent.work(f'Write a file named plan.txt with this text: "{wanted}"', [WRITE])
    found = path.read_text(encoding="utf-8") if path.exists() else ""
    return found.strip().strip('"').rstrip(".") == wanted, found or "no file"


JOBS: tuple[tuple[str, Callable[[Agent, str, str], tuple[bool, str]]], ...] = (
    ("job 1, find a fact in a text", find_fact), ("job 2, read a file and answer from it", read_file), ("job 3, write a file", write_file))


# The refused request at the end shows that the checker was really in the way of the jobs.
def run(folder: Path, report: Report, serving: Callable = model.serving, room: int = 400) -> None:
    """Run each job three times, then check what the relay let through.

    Args:
        folder: A temporary folder.
        report: Where the results go.
        serving: What runs the model, as 'tiny'.
        room: The longest answer, in tokens.
    """
    entry_pass, key, log = "made-up-pass-" + secrets.token_hex(16), "made-up-" + secrets.token_hex(16), folder / "relay.log"
    work = folder / "work"
    work.mkdir()
    with serving(str(folder)), join4.relay(model.PORT, entry_pass, key, log) as port:
        agent = Agent(port, entry_pass, work, room)
        for title, job in JOBS:
            tries = [job(agent, name, day) for name, day in WORDS]
            right = sum(good for good, _ in tries)
            wrong = "".join(f". Wrong: {said[:80]!r}" for good, said in tries if not good)
            report.say(right >= ENOUGH, f"{title}: {right} of {len(tries)} right{wrong}")
            scores.keep(title.split(",")[0], f"{right} of {len(tries)} right")
        try:
            agent.send([{"role": "user", "content": "hello"}], mcp_servers=[])
            report.say(False, "a request with an unknown setting got through")
        except urllib.error.HTTPError as error:
            said = error.read().decode()
            report.say("unknown_field" in said or None, f"a request with an unknown setting is refused: {said[:80]}")
    text = log.read_text(encoding="utf-8")
    report.say(text.count(" SENT") >= len(JOBS) * len(WORDS) and text.count(" REFUSED ") == 1,
               f"the checker passed {text.count(' SENT')} requests and refused {text.count(' REFUSED ')}")


# A model or relay that doesn't start says nothing about the jobs, so that is 'not tested'.
def main() -> int:
    """Prepare everything, run the jobs and clean up.

    Returns:
        The exit code: 0 passed, 1 failed, or 3 not tested.
    """
    if not model.MODEL.exists() or not model.checksum_ok(model.MODEL):
        print("NOT TESTED  the tiny model is missing or changed. Run test_tiny_model.py first.")
        return 3
    if subprocess.run(["lsof", "-nP", f"-iTCP:{model.PORT}", "-sTCP:LISTEN"], capture_output=True).returncode == 0:
        print(f"NOT TESTED  port {model.PORT} is in use.")
        return 3
    report = Report()
    with tempfile.TemporaryDirectory(prefix="small-agent-") as folder:
        try:
            run(Path(folder), report)
        except (rules.NotTested, RuntimeError, OSError, ValueError, LookupError) as error:
            report.say(None, f"stopped early: {error}")
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main())
