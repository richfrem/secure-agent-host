#!/usr/bin/env python3
"""Find the secure-agent-host application that this skill practises on.

Purpose:
    The practice tests check the application's own modules, so they need the project. It is looked for in the folders
    above this skill, then in SECURE_AGENT_HOST. The current folder is never used, because code is loaded from there.

Usage Examples:
    From another script: sys.path.insert(0, str(application.scripts()))

Key Input Dependencies:
    - The secure-agent-host project. An installed copy of this skill needs SECURE_AGENT_HOST set to its folder

Key Functions:
    scripts() - Return the application's scripts folder, or stop with exit code 3, which means not tested.
"""
from __future__ import annotations

import os
from pathlib import Path


def scripts() -> Path:
    """Find the application's scripts folder.

    Returns:
        The folder.

    Raises:
        SystemExit: With code 3, not tested, when the project isn't there.
    """
    named = os.environ.get("SECURE_AGENT_HOST", "")
    places = [*Path(__file__).resolve().parents, *([Path(named).expanduser().resolve()] if named else [])]
    found = next((p / "scripts" for p in places if (p / "architecture/baseline.json").is_file() and (p / "scripts/guard_parts.py").is_file()), None)
    if not found:
        print("Not tested: this needs the secure-agent-host project. Set SECURE_AGENT_HOST to its folder.")
        raise SystemExit(3)
    return found
