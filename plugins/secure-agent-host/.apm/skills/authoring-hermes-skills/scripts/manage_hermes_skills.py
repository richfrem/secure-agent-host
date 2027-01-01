#!/usr/bin/env python3
"""Manage Hermes in-sandbox skills over OpenShell SSH from the host Mac.

Purpose:
    Allows the owner or host orchestrator to list, read, push, and pull Hermes
    skills under /sandbox/hermes-data/skills/ without asking Hermes in chat.
    Validates skill names and content locally before pushing to prevent path
    traversal and host-boundary leaks, writes atomically, and verifies SHA-256.

Usage Examples:
    python3 manage_hermes_skills.py list
    python3 manage_hermes_skills.py search digest
    python3 manage_hermes_skills.py scaffold paper-scout --kind research --desc "Fetch and summarize papers."
    python3 manage_hermes_skills.py --sandbox hermes-dev read daily-ai-digest
    python3 manage_hermes_skills.py push my-skill ./SKILL.md
    python3 manage_hermes_skills.py pull daily-ai-digest ./daily-ai-digest.md
    python3 manage_hermes_skills.py remove my-skill --yes

Key Input Dependencies:
    - temp/upstream-build/bin/openshell (OpenShell CLI binary)
    - temp/podman-sandbox-trial/xdg-{config,data,state} (OpenShell XDG state)
    - ../assets/templates/hermes-{research,digest,workspace-search}-skill.md
    - Python 3.12+ standard library only (no cross-skill imports)

Key Functions:
    project_root() - Locate the secure-agent-host repository root.
    sandbox_env() - Build the environment dictionary with OpenShell XDG paths.
    run_ssh() - Run a command inside the OpenShell sandbox with a 0o600 temp SSH config.
    validate_skill_name() - Enforce strict slug naming for skill directories.
    validate_skill_text() - Validate UTF-8, size bounds, and host-boundary rules.
    scaffold_skill() - Render and validate a SKILL.md from an assets/templates/ template.
    list_skills() - List top-level skill directories, SKILL.md presence, and nested counts.
    search_skills() - Search SKILL.md files (including nested categories) by query.
    read_skill() - Read a skill's SKILL.md bytes from the sandbox.
    push_skill() - Validate, atomically write, and SHA-256 verify a SKILL.md push.
    pull_skill() - Pull a skill's SKILL.md from the sandbox to a local file.
    remove_skill() - Validate and remove a top-level skill directory when --yes is set.
    build_parser() - Construct the CLI argument parser.
    main() - Parse arguments and dispatch the requested subcommand.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Optional

DEFAULT_SANDBOX = "hermes-dev"
SKILLS_ROOT = "/sandbox/hermes-data/skills"
MAX_SKILL_BYTES = 2 * 1024 * 1024
SKILL_NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
FORBIDDEN_PATTERNS = (
    "~/DigitalBrain",
    "brain.sqlite",
    "exporting-and-backing-up-hermes",
    "managing-digital-brain",
    "managing-hermes-data",  # the names these two had before decision 0029
    "managing-hermes-knowledge",
    "/Users/",
)
TEMPLATE_KINDS = {
    "research": "hermes-research-skill.md",
    "digest": "hermes-digest-skill.md",
    "workspace-search": "hermes-workspace-search-skill.md",
}
TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "assets" / "templates"
Runner = Callable[..., subprocess.CompletedProcess[Any]]


# Resolves the repository root from this script's location or SECURE_AGENT_HOST.
def project_root(here: Path = Path(__file__).resolve().parent) -> Path:
    """Locate the secure-agent-host repository root.

    Args:
        here: Directory containing this script.

    Returns:
        Path to the repository root directory.

    Raises:
        RuntimeError: When the repository root cannot be located.
    """
    env_root = os.environ.get("SECURE_AGENT_HOST", "").strip()
    candidates = [*here.parents, *([Path(env_root).expanduser().resolve()] if env_root else [])]
    found = next((p for p in candidates if (p / "architecture" / "baseline.json").is_file()), None)
    if not found:
        raise RuntimeError("Cannot locate secure-agent-host root; set SECURE_AGENT_HOST.")
    return found


def sandbox_env(root: Path) -> dict[str, str]:
    """Build the environment dictionary with OpenShell XDG paths.

    Args:
        root: Repository root path.

    Returns:
        Environment dictionary for running OpenShell and SSH.
    """
    trial = root / "temp" / "podman-sandbox-trial"
    return {
        **os.environ,
        "XDG_CONFIG_HOME": str(trial / "xdg-config"),
        "XDG_DATA_HOME": str(trial / "xdg-data"),
        "XDG_STATE_HOME": str(trial / "xdg-state"),
    }


# Generates an ephemeral 0o600 SSH config per run and always removes it in finally.
def run_ssh(
    sandbox: str,
    remote_cmd: str,
    stdin_bytes: Optional[bytes] = None,
    runner: Runner = subprocess.run,
    root: Optional[Path] = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run a command inside the OpenShell sandbox with a 0o600 temp SSH config.

    Args:
        sandbox: OpenShell sandbox name.
        remote_cmd: Shell command to execute inside the sandbox.
        stdin_bytes: Optional bytes to pipe to remote stdin.
        runner: Subprocess runner function (injectable for testing).
        root: Optional repository root override.

    Returns:
        CompletedProcess containing bytes stdout and stderr.

    Raises:
        RuntimeError: When OpenShell fails to provide an SSH config.
    """
    repo = root or project_root()
    env = sandbox_env(repo)
    oshell = repo / "temp" / "upstream-build" / "bin" / "openshell"
    cfg_res = runner(
        [str(oshell), "sandbox", "ssh-config", sandbox],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    if cfg_res.returncode or not (cfg_res.stdout or "").strip():
        err = (cfg_res.stderr or "").strip()[:300]
        raise RuntimeError(f"OpenShell cannot reach sandbox {sandbox}: {err}")
    with tempfile.NamedTemporaryFile(mode="wb", prefix=f"ssh-{sandbox}-", suffix=".conf", delete=False) as tmp:
        conf_path = Path(tmp.name)
        os.chmod(conf_path, 0o600)
        tmp.write(cfg_res.stdout.encode("utf-8"))
    try:
        ssh_cmd = ["ssh", "-o", "ConnectTimeout=20", "-F", str(conf_path), f"openshell-{sandbox}.default", remote_cmd]
        return runner(ssh_cmd, input=stdin_bytes, capture_output=True, env=env, timeout=60)
    finally:
        conf_path.unlink(missing_ok=True)


def validate_skill_name(name: str) -> str:
    """Enforce strict slug naming for skill directories.

    Args:
        name: Candidate skill directory name.

    Returns:
        The validated skill name.

    Raises:
        ValueError: When the name contains invalid characters or traversal segments.
    """
    if not isinstance(name, str) or not SKILL_NAME_RE.fullmatch(name):
        raise ValueError(f"Invalid skill name {name!r}: must match ^[a-z0-9][a-z0-9-]{{0,63}}$.")
    return name


# Enforces UTF-8, size bounds, and absence of host-only paths before pushing into Zone 3.
def validate_skill_text(data: bytes) -> str:
    """Validate UTF-8, size bounds, and host-boundary rules.

    Args:
        data: Raw bytes of the candidate SKILL.md file.

    Returns:
        Decoded UTF-8 text of the skill.

    Raises:
        ValueError: When empty, oversized, non-UTF-8, or containing forbidden host leaks.
    """
    if not data or len(data) > MAX_SKILL_BYTES:
        raise ValueError(f"Skill content must be 1 to {MAX_SKILL_BYTES} bytes (got {len(data)}).")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Skill content must be valid UTF-8: {exc}") from exc
    for pattern in FORBIDDEN_PATTERNS:
        if pattern in text:
            raise ValueError(f"Forbidden host-boundary reference {pattern!r} found in skill text.")
    return text


# Renders a SKILL.md from an assets/templates/ template and validates the output.
def scaffold_skill(
    name: str,
    kind: str,
    description: str,
    category: str = "research",
    output_path: Optional[Path] = None,
    force: bool = False,
) -> str:
    """Render and validate a SKILL.md from an assets/templates/ template.

    Args:
        name: Validated skill slug name.
        kind: Template kind ('research', 'digest', or 'workspace-search').
        description: One-line skill description.
        category: Hermes metadata category (default: 'research').
        output_path: Optional local file path to write the rendered SKILL.md.
        force: Allow overwriting an existing output_path when True.

    Returns:
        The validated rendered SKILL.md text.

    Raises:
        ValueError: When kind, name, or rendered text is invalid.
        FileExistsError: When output_path exists and force is False.
    """
    slug = validate_skill_name(name)
    if kind not in TEMPLATE_KINDS:
        raise ValueError(f"Unknown template kind {kind!r}; choose from {sorted(TEMPLATE_KINDS)}.")
    tpl = (TEMPLATES_DIR / TEMPLATE_KINDS[kind]).read_text(encoding="utf-8")
    title = " ".join(part.capitalize() for part in slug.split("-"))
    rendered = (
        tpl.replace("__NAME__", slug)
        .replace("__TITLE__", title)
        .replace("__DESCRIPTION__", description.strip())
        .replace("__CATEGORY__", category.strip() or "research")
    )
    validate_skill_text(rendered.encode("utf-8"))
    if output_path is not None:
        if output_path.exists() and not force:
            raise FileExistsError(f"Refusing to overwrite {output_path} without --force.")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(rendered, encoding="utf-8")
    return rendered


# Queries /sandbox/hermes-data/skills/ via Python inside the sandbox for structured JSON output.
def list_skills(sandbox: str = DEFAULT_SANDBOX, runner: Runner = subprocess.run) -> list[dict[str, Any]]:
    """List top-level skill directories, SKILL.md presence, and nested counts.

    Args:
        sandbox: OpenShell sandbox name.
        runner: Subprocess runner function.

    Returns:
        List of dicts with 'name', 'has_skill_md', and 'nested_skill_count' keys.

    Raises:
        RuntimeError: When the remote command fails.
    """
    py_code = (
        "import json, pathlib; "
        f"root = pathlib.Path({SKILLS_ROOT!r}); "
        "items = [{'name': p.name, 'has_skill_md': (p / 'SKILL.md').is_file(), "
        "'nested_skill_count': sum(1 for s in p.rglob('SKILL.md') if s != p / 'SKILL.md' "
        "and not any(part.startswith('.') for part in s.relative_to(p).parts))} "
        "for p in sorted(root.iterdir()) if p.is_dir() and not p.name.startswith('.')] if root.is_dir() else []; "
        "print(json.dumps(items))"
    )
    res = run_ssh(sandbox, f"python3 -c {shlex.quote(py_code)}", runner=runner)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to list skills: {res.stderr.decode('utf-8', 'replace').strip()}")
    return json.loads(res.stdout.decode("utf-8"))


# Searches all non-hidden SKILL.md files up to depth 3 inside /sandbox/hermes-data/skills/.
def search_skills(query: str, sandbox: str = DEFAULT_SANDBOX, runner: Runner = subprocess.run) -> list[dict[str, str]]:
    """Search SKILL.md files (including nested categories) by query.

    Args:
        query: Case-insensitive search substring.
        sandbox: OpenShell sandbox name.
        runner: Subprocess runner function.

    Returns:
        List of matching dicts with 'path', 'name', and 'description' keys.

    Raises:
        RuntimeError: When the remote search command fails.
    """
    py_code = (
        "import json, pathlib, re, sys\n"
        f"q = sys.argv[1].lower()\nroot = pathlib.Path({SKILLS_ROOT!r})\nout = []\n"
        "for p in (sorted(root.rglob('SKILL.md')) if root.is_dir() else []):\n"
        "  rel = p.relative_to(root)\n"
        "  if len(rel.parts) > 4 or any(pt.startswith('.') for pt in rel.parts): continue\n"
        "  txt = p.read_text('utf-8', 'replace')\n"
        "  fm = txt.split('---', 2)[1] if txt.startswith('---') and txt.count('---') >= 2 else ''\n"
        "  nm = (re.search(r'^name:\\s*(.+)$', fm, re.M) or [None, p.parent.name])[1].strip()\n"
        "  dm = re.search(r'^description:\\s*(.+)$', fm, re.M) or re.search(r'^#\\s+(.+)$', txt, re.M)\n"
        "  ds = dm.group(1).strip() if dm else ''\n"
        "  if q in str(rel).lower() or q in nm.lower() or q in ds.lower() or q in txt.lower():\n"
        "    out.append({'path': str(rel), 'name': nm, 'description': ds})\n"
        "print(json.dumps(out))"
    )
    res = run_ssh(sandbox, f"python3 -c {shlex.quote(py_code)} {shlex.quote(query)}", runner=runner)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to search skills: {res.stderr.decode('utf-8', 'replace').strip()}")
    return json.loads(res.stdout.decode("utf-8"))


# Fetches the exact bytes of a remote SKILL.md file or raises if missing.
def read_skill(name: str, sandbox: str = DEFAULT_SANDBOX, runner: Runner = subprocess.run) -> bytes:
    """Read a skill's SKILL.md bytes from the sandbox.

    Args:
        name: Validated skill slug name.
        sandbox: OpenShell sandbox name.
        runner: Subprocess runner function.

    Returns:
        Raw bytes of the remote SKILL.md.

    Raises:
        RuntimeError: When the skill or SKILL.md does not exist or SSH fails.
    """
    slug = validate_skill_name(name)
    target = shlex.quote(f"{SKILLS_ROOT}/{slug}/SKILL.md")
    res = run_ssh(sandbox, f"test -f {target} && cat {target}", runner=runner)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(f"Skill {slug!r} SKILL.md not found or unreadable: {err}")
    return res.stdout


# Validates locally, writes atomically via temp file + mv, and verifies read-back SHA-256.
def push_skill(
    name: str,
    local_path: Path,
    sandbox: str = DEFAULT_SANDBOX,
    runner: Runner = subprocess.run,
) -> str:
    """Validate, atomically write, and SHA-256 verify a SKILL.md push.

    Args:
        name: Target skill slug name.
        local_path: Local path to the SKILL.md file to push.
        sandbox: OpenShell sandbox name.
        runner: Subprocess runner function.

    Returns:
        Verified SHA-256 hex digest of the pushed file.

    Raises:
        RuntimeError: When the remote write or SHA-256 verification fails.
    """
    slug = validate_skill_name(name)
    data = local_path.read_bytes()
    validate_skill_text(data)
    expected_sha = hashlib.sha256(data).hexdigest()
    skill_dir = shlex.quote(f"{SKILLS_ROOT}/{slug}")
    tmp_file = shlex.quote(f"{SKILLS_ROOT}/{slug}/SKILL.md.tmp")
    final_file = shlex.quote(f"{SKILLS_ROOT}/{slug}/SKILL.md")
    remote = f"set -eu; mkdir -p {skill_dir}; cat > {tmp_file}; mv {tmp_file} {final_file}; chmod 644 {final_file}"
    res = run_ssh(sandbox, remote, stdin_bytes=data, runner=runner)
    if res.returncode != 0:
        raise RuntimeError(f"Failed to push {slug!r}: {res.stderr.decode('utf-8', 'replace').strip()}")
    actual_sha = hashlib.sha256(read_skill(slug, sandbox=sandbox, runner=runner)).hexdigest()
    if actual_sha != expected_sha:
        raise RuntimeError(f"SHA-256 mismatch after push for {slug!r}: expected {expected_sha}, got {actual_sha}")
    return actual_sha


def pull_skill(
    name: str,
    dest_path: Path,
    sandbox: str = DEFAULT_SANDBOX,
    runner: Runner = subprocess.run,
) -> Path:
    """Pull a skill's SKILL.md from the sandbox to a local file.

    Args:
        name: Target skill slug name.
        dest_path: Local destination file path.
        sandbox: OpenShell sandbox name.
        runner: Subprocess runner function.

    Returns:
        The written destination Path.
    """
    data = read_skill(name, sandbox=sandbox, runner=runner)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(data)
    return dest_path


# Validates slug and --yes flag before deleting a skill directory inside the sandbox.
def remove_skill(
    name: str,
    yes: bool = False,
    sandbox: str = DEFAULT_SANDBOX,
    runner: Runner = subprocess.run,
) -> dict[str, str]:
    """Validate and remove a top-level skill directory when --yes is set.

    Args:
        name: Target skill slug name.
        yes: Explicit confirmation flag; must be True to delete.
        sandbox: OpenShell sandbox name.
        runner: Subprocess runner function.

    Returns:
        Dict with 'removed' key set to the removed skill slug.

    Raises:
        ValueError: When --yes is not provided or name is invalid.
        RuntimeError: When the skill directory does not exist or SSH fails.
    """
    slug = validate_skill_name(name)
    if not yes:
        raise ValueError(f"Refusing to remove {slug!r} without --yes confirmation.")
    target = shlex.quote(f"{SKILLS_ROOT}/{slug}")
    res = run_ssh(sandbox, f"test -d {target} && rm -rf -- {target}", runner=runner)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(f"Failed to remove {slug!r}: {err or 'directory not found'}")
    return {"removed": slug}


# Configures the top-level CLI and its six subcommands (list, search, read, push, pull, remove).
def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser.

    Returns:
        Configured ArgumentParser instance.
    """
    parser = argparse.ArgumentParser(description="Manage Hermes in-sandbox skills over OpenShell SSH.")
    parser.add_argument("--sandbox", default=DEFAULT_SANDBOX, help=f"Sandbox name (default: {DEFAULT_SANDBOX})")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="List installed skills in /sandbox/hermes-data/skills/.")
    p_search = sub.add_parser("search", help="Search SKILL.md files (including nested categories).")
    p_search.add_argument("query", help="Case-insensitive search query.")
    p_read = sub.add_parser("read", help="Read a skill's SKILL.md to stdout.")
    p_read.add_argument("name", help="Skill slug name.")
    p_push = sub.add_parser("push", help="Validate and atomically push a local SKILL.md.")
    p_push.add_argument("name", help="Skill slug name.")
    p_push.add_argument("local_skill_md", type=Path, help="Local SKILL.md path.")
    p_pull = sub.add_parser("pull", help="Pull a skill's SKILL.md to a local file.")
    p_pull.add_argument("name", help="Skill slug name.")
    p_pull.add_argument("dest_file", type=Path, help="Local destination path.")
    p_rm = sub.add_parser("remove", help="Remove a top-level skill directory.")
    p_rm.add_argument("name", help="Skill slug name.")
    p_rm.add_argument("--yes", action="store_true", help="Confirm deletion of the skill directory.")
    p_sc = sub.add_parser("scaffold", help="Scaffold a SKILL.md from assets/templates/.")
    p_sc.add_argument("name", help="Skill slug name.")
    p_sc.add_argument("--kind", required=True, choices=sorted(TEMPLATE_KINDS), help="Template kind.")
    p_sc.add_argument("--desc", required=True, dest="description", help="Skill description.")
    p_sc.add_argument("--category", default="research", help="Hermes metadata category.")
    p_sc.add_argument("--output", type=Path, default=None, help="Optional output file path.")
    p_sc.add_argument("--force", action="store_true", help="Overwrite existing output file.")
    return parser


# Dispatches the selected subcommand and maps validation or runtime errors to exit code 1.
def main(argv: Optional[list[str]] = None) -> int:
    """Parse arguments and dispatch the requested subcommand.

    Args:
        argv: Optional CLI argument list.

    Returns:
        Process exit code (0 on success, 1 on error).
    """
    args = build_parser().parse_args(argv)
    try:
        if args.command == "list":
            print(json.dumps(list_skills(sandbox=args.sandbox), indent=2))
        elif args.command == "search":
            print(json.dumps(search_skills(args.query, sandbox=args.sandbox), indent=2))
        elif args.command == "read":
            sys.stdout.buffer.write(read_skill(args.name, sandbox=args.sandbox))
        elif args.command == "push":
            sha = push_skill(args.name, args.local_skill_md, sandbox=args.sandbox)
            print(f"Pushed {args.name} (sha256: {sha})")
        elif args.command == "pull":
            out = pull_skill(args.name, args.dest_file, sandbox=args.sandbox)
            print(f"Pulled {args.name} -> {out}")
        elif args.command == "remove":
            print(json.dumps(remove_skill(args.name, yes=args.yes, sandbox=args.sandbox)))
        elif args.command == "scaffold":
            rendered = scaffold_skill(args.name, args.kind, args.description, args.category, args.output, args.force)
            print(f"Scaffolded {args.name} -> {args.output}" if args.output else rendered, end="" if not args.output else "\n")
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
