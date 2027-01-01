#!/usr/bin/env python3
"""Test a tiny model alone on this Mac: does it answer, how fast, how much memory, who can reach it?

Downloads the model if it's missing (after asking), checks its checksum, and runs it in a
temporary Ollama that listens only on this Mac. Never touches the owner's own Ollama models.
Uses only the Python standard library, plus the 'ollama' and 'curl' commands.

Purpose:
    Checks one small model end to end: its file checksum, a real answer, its speed and memory use, and that
    only this Mac can reach the temporary Ollama that runs it. The results print as WORKS or NOT WORKING lines.

Usage Examples:
    python3 scripts/check_tiny_model.py      check the model, asking before any download, then run the tests

Key Input Dependencies:
    - The 'ollama' command, to run the temporary server and load the model
    - The 'curl' command, to download the model when it is missing
    - The 'lsof' command, to check the port is free and who is listening
    - ~/models/qwen-tiny/Qwen3-0.6B-Q8_0.gguf, the model file. It is downloaded from huggingface.co when missing
    - explain.py in this scripts folder, which asks the owner before any download. Without a terminal, nothing is downloaded
    - Python standard library only: contextlib, hashlib, json, os, re, subprocess, sys, tempfile, time, urllib.request

Key Functions:
    say() - Print one result line. Anything that isn't True counts as a failure, including not tested.
    not_tested() - Stop with exit code 3 and say what is missing.
    checksum_ok() - Check that a file's SHA-256 matches the expected value.
    get_model() - Download the model when it is missing, then check its checksum.
    call() - Send one request to the temporary Ollama on this Mac and return its JSON answer.
    listeners() - List the addresses a process is listening on.
    serving() - Run the model in a temporary Ollama on this Mac only, and stop it afterwards.
    only_this_mac() - Say whether a process listens only on this Mac's loopback address.
    test() - Ask the model a question, measure its speed and memory, then check who can reach it.
    main() - Check the port is free, get the model, run the tests in a temporary folder, and return the exit code.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import NoReturn, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import explain  # noqa: E402

NAME = "Qwen3-0.6B-Q8_0.gguf"  # public, Apache 2.0, 639 MB; no Hugging Face token needed
URL = f"https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/resolve/main/{NAME}"
SHA256 = "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031"
MODEL = Path.home() / "models" / "qwen-tiny" / NAME
PORT = 11435  # not Ollama's usual port, so the owner's own Ollama isn't disturbed
failures = untested = 0


def say(good: Optional[bool], text: str) -> None:
    """Print one result line, and count what failed and what wasn't tested.

    Args:
        good: True for WORKS, False for NOT WORKING, None for NOT TESTED.
        text: What was checked, in plain words.
    """
    global failures, untested
    failures += good is False
    untested += good is None
    print(f"{ {True: 'WORKS', False: 'NOT WORKING', None: 'NOT TESTED'}[good]:<11} {text}", flush=True)


def not_tested(reason: str) -> NoReturn:
    """Stop with exit code 3, so the checklist never records this as a failed test.

    Args:
        reason: What is missing.

    Raises:
        SystemExit: Always, with code 3.
    """
    print(f"Not tested: {reason}")
    sys.exit(3)


def checksum_ok(path: Path) -> bool:
    """Check that a file's SHA-256 matches the expected value.

    Args:
        path: The file to read. It is read in 1 MB blocks, so a large model doesn't fill memory.

    Returns:
        True when the digest equals SHA256.
    """
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest() == SHA256


# Downloads only after the owner says yes, and a file whose checksum is wrong is never used.
def get_model() -> None:
    """Download the model when it is missing, then check its checksum.

    Raises:
        SystemExit: With code 3, when the owner doesn't agree to the download, it fails, or the checksum is wrong.
    """
    if not MODEL.exists():
        if not explain.agree("qwen", f"Download {NAME} (639 MB) from huggingface.co?"):
            not_tested("nothing was downloaded.")
        MODEL.parent.mkdir(parents=True, exist_ok=True)
        part = MODEL.with_suffix(".part")
        subprocess.run(["curl", "-fL", "--progress-bar", "-o", str(part), URL])
        if not (part.is_file() and checksum_ok(part)):
            part.unlink(missing_ok=True)
            not_tested("the download failed or its checksum is wrong. Nothing was kept.")
        part.replace(MODEL)
    if not checksum_ok(MODEL):
        not_tested(f"wrong checksum for {MODEL}. Don't use this file. Delete it, then run this again.")
    say(True, "model checksum")


def call(path: str, body: Optional[dict] = None) -> dict:
    """Send one request to the temporary Ollama on this Mac and return its JSON answer.

    Args:
        path: The API path, such as '/api/version'.
        body: The JSON to send. When None, the request is a plain GET.

    Returns:
        The parsed JSON reply.

    Raises:
        OSError: When nothing answers on the port. The caller waits and tries again while the server starts.
    """
    data = json.dumps(body).encode() if body else None
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as reply:
        return json.load(reply)


def listeners(pid: int) -> list[str]:
    """List the addresses a process is listening on.

    Args:
        pid: The process ID to ask about.

    Returns:
        One 'address:port' string for each TCP listener. Empty when lsof finds none.
    """
    text = subprocess.run(["lsof", "-nP", "-a", "-p", str(pid), "-iTCP", "-sTCP:LISTEN", "-Fn"],
                          capture_output=True, text=True).stdout
    return [line[1:] for line in text.splitlines() if line.startswith("n")]


# The temporary Ollama reads only this folder's models, so the owner's own Ollama models are never touched.
@contextlib.contextmanager
def serving(folder: str) -> Iterator[subprocess.Popen]:
    """Run the model in a temporary Ollama on this Mac only, as 'tiny'. Yield the server process.

    Args:
        folder: A temporary folder. Ollama's models, its log and the Modelfile are kept here.

    Yields:
        The running 'ollama serve' process. It is stopped when the block ends.

    Raises:
        RuntimeError: When Ollama doesn't start in 30 seconds, or the model can't be loaded.
    """
    env = {**os.environ, "OLLAMA_HOST": f"127.0.0.1:{PORT}", "OLLAMA_MODELS": f"{folder}/models",
           "OLLAMA_NO_CLOUD": "1", "OLLAMA_CONTEXT_LENGTH": "4096"}
    with open(f"{folder}/serve.log", "w") as log:
        server = subprocess.Popen(["ollama", "serve"], env=env, stdout=log, stderr=log)
    try:
        for _ in range(60):
            try:
                call("/api/version")
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise RuntimeError("Ollama did not start")
        Path(folder, "Modelfile").write_text(f"FROM {MODEL}\n")
        if subprocess.run(["ollama", "create", "tiny", "-f", f"{folder}/Modelfile"], env=env, capture_output=True).returncode:
            raise RuntimeError("loading the model into Ollama")
        yield server
    finally:
        server.terminate()
        try:
            server.wait(20)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(5)


def only_this_mac(pid: int) -> tuple[Optional[bool], str]:
    """Say whether a process listens only on this Mac's loopback address.

    Args:
        pid: The process ID to check.

    Returns:
        A pair: True when every listener is on 127.0.0.1 or ::1, False when one is not, and None when
        nothing is listening. The second item is the list of addresses, for the report.
    """
    found = listeners(pid)
    return (all(re.match(r"(127\.0\.0\.1|\[::1\]):", x) for x in found) if found else None), ", ".join(found)


# Ollama not starting or not answering says nothing about the model, so it is 'not tested', never a failure.
def test(folder: str) -> None:
    """Ask the model a question, measure its speed and memory, then check who can reach it.

    Args:
        folder: The temporary folder, passed on to serving().
    """
    try:
        with serving(folder) as server:
            reply = call("/v1/chat/completions", {
                "model": "tiny", "temperature": 0, "max_tokens": 600,
                "messages": [{"role": "user", "content": "What is the capital of France? Answer in one word. /no_think"}]})
            answer = reply["choices"][0]["message"]["content"].strip()
            say("paris" in answer.lower(), f"answers a question: {answer[:60]}")
            done = call("/api/generate", {"model": "tiny", "prompt": "Write three sentences about snow. /no_think", "stream": False})
            size = call("/api/ps")["models"][0]["size"]
            print(f"INFO        {done['eval_count'] / done['eval_duration'] * 1e9:.0f} tokens a second, "
                  f"about {size / 1e9:.1f} GB of memory")
            local, found = only_this_mac(server.pid)
            say(local, f"listens only on this Mac: {found or 'no answer'}")
    except (RuntimeError, OSError, ValueError, LookupError) as error:
        say(None, f"no usable answer from Ollama: {error}")


# The model is removed with its temporary folder. The downloaded copy in ~/models is kept on purpose.
def main() -> int:
    """Check the port is free, get the model, run the tests in a temporary folder, and return the exit code.

    Returns:
        0 when every check was WORKS, 1 when any check failed, and 3 when one wasn't tested.

    Raises:
        SystemExit: With code 3, when the port is already in use, or the model download is refused or fails the checksum.
    """
    if subprocess.run(["lsof", "-nP", f"-iTCP:{PORT}", "-sTCP:LISTEN"], capture_output=True).returncode == 0:
        not_tested(f"port {PORT} is in use.")
    get_model()
    with tempfile.TemporaryDirectory() as folder:  # Ollama's 639 MB copy goes here and is deleted
        test(folder)
    print("Stopped Ollama and deleted its temporary copy. The downloaded model is kept.")
    return 1 if failures else 3 if untested else 0


if __name__ == "__main__":
    sys.exit(main())
