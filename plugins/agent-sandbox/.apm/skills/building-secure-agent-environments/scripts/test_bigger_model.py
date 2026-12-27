#!/usr/bin/env python3
"""Test a bigger local model, one that Hermes accepts: does it fit, and can it do three small jobs?

Hermes isn't used here. Our own script asks the questions. The model runs in a temporary Ollama that only this Mac can reach. Downloads nothing.
Exit 0 means passed, 1 failed and 3 not tested.

Purpose:
    Hermes refuses a model that holds less than 64,000 tokens of text at once, so the tiny practice model is too small.
    This runs Qwen3.5 2B with that much room, checks who can reach it, then gives it the three jobs in
    test_small_agent.py, through the relay and its request checker.

Usage Examples:
    cd plugins/agent-sandbox/.apm/skills/building-secure-agent-environments
    python3 scripts/test_bigger_model.py

    To get the model (about 3 GB), after the owner agrees, in two Terminal windows:
    OLLAMA_HOST=127.0.0.1:11435 OLLAMA_MODELS=~/models/qwen3.5-2b ollama serve
    OLLAMA_HOST=127.0.0.1:11435 ollama pull qwen3.5:2b

Key Input Dependencies:
    - The model in ~/models/qwen3.5-2b, a folder of its own, so the owner's Ollama models are never touched
    - scripts/test_small_agent.py (the jobs) and test_tiny_model.py (the port, and who is listening)
    - The 'ollama' and 'lsof' commands

Key Functions:
    serving() - Run the model in a temporary Ollama, under the name the checker allows, and stop it afterwards.
    blobs_verified() - Verify every manifest layer blob exists on disk and matches its SHA-256 digest.
    check_fit() - Check how much text the model holds, its memory, and who can reach it.
    main() - Run the checks and the jobs.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_small_agent as small  # noqa: E402
import test_tiny_model as model  # noqa: E402
from report import Report  # noqa: E402

NAME, FOLDER = "qwen3.5:2b", Path.home() / "models" / "qwen3.5-2b"
MANIFEST = FOLDER / "manifests/registry.ollama.ai/library/qwen3.5/2b"
NEEDS, GIVEN = 64_000, 65_536  # what Hermes 1.1.1 asks for, and what the server is started with, in tokens
ROOM = 1500  # this model thinks before it answers, and that counts towards the length


# The checker allows one model name, 'tiny', so the model gets that second name while the test runs.
@contextlib.contextmanager
def serving(folder: str) -> Iterator[subprocess.Popen]:
    """Run the model in a temporary Ollama, under the name the checker allows, and stop it afterwards.

    Args:
        folder: A temporary folder for the log.

    Yields:
        The running server.

    Raises:
        RuntimeError: When Ollama doesn't start in 30 seconds, or the model can't be used.
    """
    env = {**os.environ, "OLLAMA_HOST": f"127.0.0.1:{model.PORT}", "OLLAMA_MODELS": str(FOLDER), "OLLAMA_NO_CLOUD": "1",
           "OLLAMA_NOPRUNE": "1", "OLLAMA_CONTEXT_LENGTH": str(GIVEN)}
    with open(f"{folder}/serve.log", "w") as log:
        server = subprocess.Popen(["ollama", "serve"], env=env, stdout=log, stderr=log)
    try:
        for _ in range(60):
            try:
                model.call("/api/version")
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise RuntimeError("Ollama did not start")
        if subprocess.run(["ollama", "cp", NAME, "tiny"], env=env, capture_output=True).returncode:
            raise RuntimeError("Ollama can't use the model")
        yield server
    finally:
        subprocess.run(["ollama", "rm", "tiny"], env=env, capture_output=True)
        server.terminate()
        try:
            server.wait(20)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(5)


# Checks actual SHA-256 digests, not just file existence, so tampered or half-downloaded blobs fail.
def blobs_verified(layers: list[dict]) -> bool:
    """Verify every manifest layer blob exists on disk and matches its SHA-256 digest.

    Args:
        layers: Layer entries from the Ollama manifest JSON.

    Returns:
        True only when every blob exists and its SHA-256 matches its digest.
    """
    for layer in layers:
        digest = str(layer.get("digest", ""))
        if not digest.startswith("sha256:"):
            return False
        blob = FOLDER / "blobs" / digest.replace(":", "-")
        if not blob.is_file():
            return False
        hashed = hashlib.sha256()
        with blob.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                hashed.update(chunk)
        if hashed.hexdigest() != digest.split(":", 1)[1]:
            return False
    return bool(layers)


def check_fit(server: subprocess.Popen, report: Report) -> None:
    """Check how much text the model holds, its memory, and who can reach it.

    Args:
        server: The running server.
        report: Where the results go.
    """
    model.call("/api/generate", {"model": "tiny", "prompt": "Say hello.", "stream": False, "options": {"num_predict": 5}})
    loaded = model.call("/api/ps")["models"][0]
    holds = loaded.get("context_length")
    report.say(holds >= NEEDS if holds else None, f"holds {holds or 'an unknown number of'} tokens at once. Hermes needs {NEEDS}")
    print(f"INFO        about {loaded['size'] / 1e9:.1f} GB of memory")
    local, found = model.only_this_mac(server.pid)
    report.say(local, f"listens only on this Mac: {found or 'no answer'}")


# The jobs start their own server, so the first one must have stopped and freed its memory.
def main() -> int:
    """Run the checks and the jobs.

    Returns:
        The exit code: 0 passed, 1 failed, or 3 not tested.
    """
    if not MANIFEST.is_file():
        print(f"NOT TESTED  the model isn't in {FOLDER}. The top of this script says how to get it.")
        return 3
    if subprocess.run(["lsof", "-nP", f"-iTCP:{model.PORT}", "-sTCP:LISTEN"], capture_output=True).returncode == 0:
        print(f"NOT TESTED  port {model.PORT} is in use.")
        return 3
    report = Report()
    layers = json.loads(MANIFEST.read_text())["layers"]
    whole = blobs_verified(layers)
    report.say(whole, "every part of the model is here and matches its SHA-256 checksum")
    if not whole:
        return report.exit_code()
    with tempfile.TemporaryDirectory(prefix="bigger-model-") as folder:
        try:
            with serving(folder) as server:
                check_fit(server, report)
            small.run(Path(folder), report, serving, ROOM)
        except (small.rules.NotTested, RuntimeError, OSError, ValueError, LookupError) as error:
            report.say(None, f"stopped early: {error}")
    return report.exit_code()


if __name__ == "__main__":
    sys.exit(main())
