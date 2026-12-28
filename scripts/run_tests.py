#!/usr/bin/env python3
"""Choose tests with tick boxes and go through them one at a time.

Purpose:
    A short command for the owner. It only starts the skill's choose_tests.py, from any folder.

Usage Examples:
    python3 scripts/run_tests.py
    python3 scripts/run_tests.py --list

Key Input Dependencies:
    - plugins/agent-sandbox/.apm/skills/building-secure-agent-environments/scripts/choose_tests.py

Key Functions:
    None
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHOOSER = ROOT / "plugins/agent-sandbox/.apm/skills/building-secure-agent-environments/scripts/choose_tests.py"

if __name__ == "__main__":
    os.chdir(ROOT)
    os.execv(sys.executable, [sys.executable, str(CHOOSER), *sys.argv[1:]])
