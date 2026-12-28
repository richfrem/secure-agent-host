#!/usr/bin/env python3
"""The application must work with no skill installed, and the skills must not hold copies of its code.

Purpose:
    scripts/ is the application: running parts, safety controls and the tools that install them. Skills guide a person
    or an assistant, and call it. These tests fail when the application reaches into plugins/, when a skill copies one
    of its files, or when anything from plugins/ but the two Hermes add-ons would be placed in the sandbox. See decision 0020.

Usage Examples:
    python3 tests/test_application_boundary.py

Key Input Dependencies:
    - scripts/ and plugins/, read as text
    - Python standard library only

Key Functions:
    code_without_header() - Return a script's code without its header and docstrings.
    Boundary.test_the_application_never_uses_a_skill() - Refuse a path into plugins/, except the test chooser's and the Hermes data tools.
    Boundary.test_the_application_starts_without_plugins() - Load every module from a copy that has no plugins/.
    Boundary.test_skills_hold_no_copy_of_the_application() - Refuse a function that exists in both places.
    Boundary.test_only_runtime_extensions_enter_the_sandbox() - Check where the sandbox's plugins come from.
"""
from __future__ import annotations

import ast
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# run_tests.py is a shortcut to the practice skill's test chooser. Nothing that runs or installs the host needs it.
SHORTCUTS = {"run_tests.py"}
# The owner chose to keep the Hermes data tools and add-ons in one skill. These three may call them, and only them.
DATA_TOOLS = "plugins/hermes-assistant/.apm/skills/managing-hermes-data"
CALLERS = {"owner_acceptance_test.py", "provision_agenthost_sandbox.py", "start_environment.py"}
SMALL = 4  # shorter functions, such as main(), may look alike by chance


def code_without_header(path: Path) -> dict[str, str]:
    """Return a script's code without its header and docstrings.

    Args:
        path: The script.

    Returns:
        Each top-level function's body in a fixed form, by name, and the whole script under "".
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(node) is not None:
            node.body = node.body[1:]
    return {"": ast.unparse(tree), **{node.name: "\n".join(map(ast.unparse, node.body)) for node in tree.body if isinstance(node, ast.FunctionDef)}}


# The reasons are in decision 0020. If a test fails, fix the dependency, not the test.
class Boundary(unittest.TestCase):
    """Which way the dependencies point."""

    def test_the_application_never_uses_a_skill(self) -> None:
        """Refuse a path into plugins/, except the test chooser's and the Hermes data tools."""
        for path in sorted((ROOT / "scripts").glob("*.py")):
            if path.name not in SHORTCUTS:
                code = code_without_header(path)[""]
                if path.name in CALLERS:
                    code = code.replace(DATA_TOOLS, "")
                for word in ("'.apm'", ".apm/skills", "ROOT / 'plugins'", "plugins/agent-", "plugins/hermes-", "plugins/host-", "import copy_out", "import test_"):
                    self.assertNotIn(word, code, path.name)

    # Imports only: no module does any work when it is loaded.
    def test_the_application_starts_without_plugins(self) -> None:
        """Load every module from a copy that has no plugins/."""
        with tempfile.TemporaryDirectory() as folder:
            shutil.copytree(ROOT / "scripts", Path(folder) / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(ROOT / "architecture", Path(folder) / "architecture", ignore=shutil.ignore_patterns("*.png"))
            shutil.copytree(ROOT / "docs" / "testing", Path(folder) / "docs" / "testing")
            for path in sorted((Path(folder) / "scripts").glob("*.py")):
                program = f"import sys; sys.path.insert(0, {str(path.parent)!r}); import {path.stem}"
                done = subprocess.run([sys.executable, "-I", "-B", "-c", program], capture_output=True, text=True, cwd=folder, timeout=60)
                self.assertEqual(done.returncode, 0, f"{path.name}: {done.stderr}")

    def test_skills_hold_no_copy_of_the_application(self) -> None:
        """Refuse a function that exists in both places."""
        ours = {body: f"{path.name}: {name}()" for path in (ROOT / "scripts").glob("*.py")
                for name, body in code_without_header(path).items() if name and body.count("\n") >= SMALL}
        for path in (ROOT / "plugins").glob("*/.apm/skills/*/scripts/*.py"):
            for name, body in code_without_header(path).items():
                self.assertNotIn(body, ours, f"{path.name}: {name}() is a copy")

    def test_only_runtime_extensions_enter_the_sandbox(self) -> None:
        """Check where the sandbox's plugins come from."""
        sys.path.insert(0, str(ROOT / "scripts"))
        import provision_agenthost_sandbox as provision
        self.assertEqual({path.parent for path in provision.PLUGINS.values()}, {ROOT / DATA_TOOLS / "assets" / "sandbox"})


if __name__ == "__main__":
    unittest.main()
