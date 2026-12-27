#!/usr/bin/env python3
"""Check that every script and test in this repository follows the coding conventions.

Purpose:
    Fails when a file has no proper header, a function has no docstring or type hints, or a function is too
    complex. It reads files git tracks or would track, including the skills in .apm folders.

Usage Examples:
    python3 -m unittest discover -s tests
    python3 tests/test_conventions.py FILE ...    (check only these files)

Key Input Dependencies:
    - git, to list the files
    - The .py and .sh files themselves. They are read, never run

Key Functions:
    source_files() - List the scripts and tests in this repository.
    named_parts() - List a file's classes, functions and methods with their full names.
    complexity() - Count the decisions in a function.
    function_problems() - Check one function or class.
    python_problems() - Check one Python file.
    shell_problems() - Check one shell script's header.
    problems() - Check one file of either kind.
    Conventions.test_every_file_follows_the_conventions() - Check every file.
"""
from __future__ import annotations

import ast
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECTIONS = ("Purpose:", "Usage Examples:", "Key Input Dependencies:", "Key Functions:")
LONG = 10  # functions and classes with more lines than this, docstring aside, also need a comment above them
MAX_LINES, MAX_COMPLEXITY = 100, 14
Definition = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def source_files() -> list[Path]:
    """List the scripts and tests in this repository.

    Returns:
        Paths of the .py and .sh files that git tracks or would track.
    """
    done = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "*.py", "*.sh"], cwd=ROOT, check=True,
                          capture_output=True, text=True)
    return [ROOT / name for name in sorted(set(done.stdout.splitlines())) if (ROOT / name).is_file()]


def named_parts(tree: ast.Module) -> list[tuple[str, ast.AST]]:
    """List a file's classes, functions and methods with their full names.

    Args:
        tree: The parsed file.

    Returns:
        Pairs such as ("Runner.say", node). Functions inside other functions aren't listed.
    """
    parts = []
    for node in tree.body:
        if isinstance(node, Definition):
            parts.append((node.name, node))
            if isinstance(node, ast.ClassDef):
                parts += [(f"{node.name}.{item.name}", item) for item in node.body if isinstance(item, Definition)]
    return parts


def complexity(node: ast.AST) -> int:
    """Count the decisions in a function.

    Args:
        node: The function.

    Returns:
        One, plus one for each if, loop, except and extra 'and' or 'or'.
    """
    score = 1
    for item in ast.walk(node):
        score += isinstance(item, (ast.If, ast.For, ast.While, ast.ExceptHandler))
        score += len(item.values) - 1 if isinstance(item, ast.BoolOp) else 0
    return score


# Everything the conventions ask of a single definition, nested ones included.
def function_problems(node: ast.AST, lines: list[str]) -> list[str]:
    """Check one function or class.

    Args:
        node: The function or class.
        lines: The file's lines, to look for a comment above it.

    Returns:
        What is wrong, one line each.
    """
    found = []
    doc = ast.get_docstring(node) or ""
    if not doc:
        found.append("no docstring")
    top = min([node.lineno, *(d.lineno for d in node.decorator_list)])
    length = node.end_lineno - node.lineno + 1 - (node.body[0].end_lineno - node.body[0].lineno + 1 if doc else 0)
    if length > LONG and not lines[top - 2].lstrip().startswith("#"):
        found.append(f"longer than {LONG} lines, with no comment directly above it")
    if isinstance(node, ast.ClassDef):
        return found
    given = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs, node.args.vararg, node.args.kwarg]
    given = [arg for arg in given if arg and arg.arg not in ("self", "cls")]
    found += [f"no type hint for '{arg.arg}'" for arg in given if arg.annotation is None]
    if node.returns is None:
        found.append("no return type")
    named = [arg.arg for arg in given if not arg.arg.startswith("_")]
    if named and "Args:" not in doc:
        found.append("no Args: section")
    found += [f"'{name}' isn't described under Args:" for name in named
              if "Args:" in doc and not re.search(rf"^\s*\**{re.escape(name)}\b.*:", doc.split("Args:")[1], re.M)]
    if length > MAX_LINES or complexity(node) > MAX_COMPLEXITY:
        found.append(f"too big: {length} lines, complexity {complexity(node)}")
    return found


# The header's list of functions is compared both ways, so it can't go stale.
def python_problems(path: Path) -> list[str]:
    """Check one Python file.

    Args:
        path: The file.

    Returns:
        What is wrong, one line each.
    """
    text = path.read_text(encoding="utf-8")
    tree, lines = ast.parse(text), text.splitlines()
    header = ast.get_docstring(tree) or ""
    found = [f"header has no '{name}'" for name in SECTIONS if name not in header]
    index = header.partition("Key Functions:")[2]
    parts = named_parts(tree)
    found += [f"header doesn't list {name}()" for name, node in parts
              if not isinstance(node, ast.ClassDef) and not re.search(rf"^\s*{re.escape(name)}\(\)", index, re.M)]
    known = {name for name, _ in parts}
    found += [f"header lists {name}(), which doesn't exist" for name in re.findall(r"^\s*([\w.]+)\(\)", index, re.M) if name not in known]
    for node in ast.walk(tree):
        if isinstance(node, Definition):
            found += [f"line {node.lineno}, {node.name}: {problem}" for problem in function_problems(node, lines)]
    return found


def shell_problems(path: Path) -> list[str]:
    """Check one shell script's header.

    Args:
        path: The script.

    Returns:
        What is wrong, one line each.
    """
    header = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines()[:60] if line.startswith("#"))
    return [f"header has no '{name}'" for name in SECTIONS if name not in header]


def problems(path: Path) -> list[str]:
    """Check one file of either kind.

    Args:
        path: A .py or .sh file.

    Returns:
        What is wrong, one line each.
    """
    return shell_problems(path) if path.suffix == ".sh" else python_problems(path)


class Conventions(unittest.TestCase):
    """The repository's scripts and tests, checked as text."""

    def test_every_file_follows_the_conventions(self) -> None:
        """Check every file."""
        files = source_files()
        self.assertGreater(len(files), 20)
        for path in files:
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertEqual(problems(path), [])


if __name__ == "__main__":
    if sys.argv[1:]:
        report = [f"{name}: {problem}" for name in sys.argv[1:] for problem in problems(Path(name))]
        print("\n".join(report) or "OK")
        sys.exit(1 if report else 0)
    unittest.main()
