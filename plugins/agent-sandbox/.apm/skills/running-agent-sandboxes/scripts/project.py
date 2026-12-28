#!/usr/bin/env python3
"""Find the secure-agent-host project that this skill's programs run.

Purpose:
    The start-up programs live in this skill, and use the project's own programs. This says where the project is.

Usage Examples:
    From another script: import project, then project.root()

Key Input Dependencies:
    - The secure-agent-host project, above this file or named by SECURE_AGENT_HOST. The current folder is never used
    - Python standard library only, and it must work with macOS's own Python

Key Functions:
    root() - Return the project's folder, or stop.
"""
from __future__ import annotations

import os
from pathlib import Path


def root() -> Path:
    """Return the project's folder, or stop.

    Returns:
        The folder.

    Raises:
        SystemExit: With code 3, when the project isn't there.
    """
    named = os.environ.get("SECURE_AGENT_HOST", "")
    places = [*Path(__file__).resolve().parents, *([Path(named).expanduser().resolve()] if named else [])]
    found = next((p for p in places if (p / "architecture/baseline.json").is_file() and (p / "scripts/model_relay.py").is_file()), None)
    if not found:
        print("BLOCKED: this needs the secure-agent-host project. Set SECURE_AGENT_HOST to its folder.")
        raise SystemExit(3)
    return found
