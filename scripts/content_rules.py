#!/usr/bin/env python3
"""Rules for files that came from an untrusted agent: risky names, hidden characters and plain text.

Purpose:
    One copy of the rules, shared by every part that lets the agent's work out: the workspace export, the backup
    and the code review (copy_out.py in the delegating-code-to-agents skill). It only answers questions about text.
    It belongs to the application, so the timers never depend on a skill being installed.

Usage Examples:
    From another script: import content_rules, then content_rules.hidden(character)
    python3 tests/test_content_rules.py    (runs this file's tests)

Key Input Dependencies:
    - Python standard library only: unicodedata
    - No files, network or programs. The caller supplies the text

Key Functions:
    hidden() - Tells whether a character is invisible or changes how text is shown.
    disguising() - Lists the characters in a line that could make code look like something else.
    shown() - Replaces each hidden character with a visible <U+XXXX> code.
    fold() - Turns a path into the form a Mac would treat as the same name.
    is_text() - Tells whether a file's bytes are UTF-8 text with no zero bytes.
"""
from __future__ import annotations

import unicodedata

RISKS = (  # names are compared in lower case, against every part of the path
    ("RUNS BY ITSELF, or tells a tool or agent what to do", """.husky .githooks hooks .pre-commit-config.y*ml lefthook*.y*ml .lefthook* .claude .mcp.json mcp.json
     .apm .cursor .cursorrules .codex .gemini .agent .agents .windsurf .kiro agents*.md claude*.md gemini*.md skill.md copilot-instructions.md *.instructions.md .clinerules*
     .roo* .aider* .continue* .junie* opencode.json* .vscode *.code-workspace .idea .cargo .yarn .pnp.cjs .pnp.loader.mjs .pip pip.conf .curlrc .wgetrc
     .devcontainer .envrc mise.toml .mise.toml .tool-versions .npmrc .yarnrc* .pnpmfile.cjs .gitattributes .gitmodules
     .gitconfig .env .env.* *.env .direnv .lldbinit .gdbinit .vimrc .nvimrc .exrc .nvim.lua .bashrc .bash_profile .zshrc .zshenv .zprofile .profile conftest.py sitecustomize.py usercustomize.py *.pth *.command *.plist *.xcodeproj *.xcconfig
     *.app *.scpt *.scptd *.applescript *.terminal *.webloc *.mobileconfig *.workflow *.pkg"""),
    ("CI: runs with the repository's secrets once pushed", """.github .gitlab-ci.yml .circleci .buildkite azure-pipelines*.yml .gitea .forgejo .woodpecker*
     cloudbuild.y*ml buildspec.y*ml jenkinsfile* bitbucket-pipelines.yml .travis.yml .drone.yml"""),
    ("DEPENDENCIES: installing them can run code", """package.json *lock *.lock package-lock.json pnpm-lock.yaml npm-shrinkwrap.json *.lockb
     requirements*.txt requirements*.in constraints*.txt pyproject.toml setup.cfg pipfile* environment.y*ml go.mod go.sum cargo.toml
     gemfile* *.gemspec pom.xml packages.config *.csproj composer.json package.swift podfile* brewfile apm.yml bunfig.toml .mvn gradle-wrapper.properties"""),
    ("BUILD FILES and scripts: run when you build, test or start", """makefile gnumakefile *.mk makefile.am configure configure.ac cmakelists.txt *.cmake meson.build sconstruct build.ninja
     *.gradle *.gradle.kts gradle.properties gradlew* mvnw* build.rs setup.py dockerfile* containerfile* *compose*.y*ml justfile rakefile taskfile.y*ml noxfile.py tox.ini *.config.* vagrantfile procfile* .bazelrc
     build.bazel module.bazel workspace workspace.bazel turbo.json nx.json .eslintrc* .prettierrc* .babelrc* .stylelintrc* .mocharc* tsconfig*.json flake.nix shell.nix default.nix *.tf *.hcl .terraform*
     *.targets *.props *.sh *.bash *.zsh *.fish *.bat *.ps1"""),
)


def hidden(char: str) -> bool:
    """True for a character that doesn't show, or that changes how others show.

    Args:
        char: One character of text.

    Returns:
        True when the character is invisible, a format or private-use character, or a space that is not a normal space.
    """
    return char not in "\t\n" and (
        unicodedata.category(char) in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp") or "\ufe00" <= char <= "\ufe0f"
        or "\U000e0100" <= char <= "\U000e01ef" or char in "\u034f\u115f\u1160\u3164\uffa0\u2800"
        or (char != " " and unicodedata.category(char) == "Zs"))


def disguising(line: str) -> list[str]:
    """List the characters in a line that could make code look like something else.

    That covers text shown in another order, zero-width characters and screen codes. Odd spaces only get a warning.

    Args:
        line: One line of text.

    Returns:
        Each such character once, as a code such as <U+202E>, in the order they appear.
    """
    found = [c for c in line.removesuffix("\r") if c != "\t" and (unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") or c in "\u034f\u115f\u1160\u3164\uffa0")]
    return list(dict.fromkeys(f"<U+{ord(c):04X}>" for c in found))


def shown(text: str) -> str:
    """Replace each hidden character with a visible code such as <U+202E>, so the owner can see it.

    Args:
        text: The text to show.

    Returns:
        The same text, with each hidden character written as <U+XXXX>.
    """
    return "".join(f"<U+{ord(c):04X}>" if hidden(c) else c for c in text)


def fold(path: str) -> str:
    """A Mac treats names that differ only in capitals or accents' encoding as the same file.

    Args:
        path: A file name or path.

    Returns:
        The path in a normal form, with capitals folded, so two names that a Mac would mix up compare equal.
    """
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", path).casefold())


def is_text(content: bytes) -> bool:
    """Tell whether a file's bytes are UTF-8 text with no zero bytes.

    Args:
        content: The file's bytes.

    Returns:
        True for text that can be read and reviewed, False for anything else.
    """
    try:
        return "\0" not in content.decode("utf-8")
    except UnicodeDecodeError:
        return False
