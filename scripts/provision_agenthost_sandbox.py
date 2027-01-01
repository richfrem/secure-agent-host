#!/usr/bin/env python3
"""Provision the hardened Hermes sandbox inside agenthost's dedicated Podman VM.

  sudo python3 scripts/provision_agenthost_sandbox.py
  sudo python3 scripts/provision_agenthost_sandbox.py --recreate   (backs up first, restores after)

Purpose:
    Builds the volume-stripped, non-root (UID/GID 1000:1000) Hermes image pinned in
    agent/Containerfile inside agenthost's isolated Podman machine (hermes-test),
    creates the hermes-dev sandbox via live openshelld (127.0.0.1:18771), writes
    temp/llama-server-trial/ssh-config-dev for the owner, and deploys Hermes config,
    the controlled_web and owner_workspace plugins, web_research.py, the overnight and
    morning jobs, and scoped relay/web passes (never the real llama-server backend key).
    Deleting a sandbox destroys everything Hermes knows, so --recreate first makes a
    backup and proves that it restores. If either fails, nothing is deleted.

Usage Examples:
    sudo python3 scripts/provision_agenthost_sandbox.py
    sudo python3 scripts/provision_agenthost_sandbox.py --recreate

Key Input Dependencies:
    - agent/Containerfile (pinned nousresearch/hermes-agent@sha256:... image)
    - agent/embedding-requirements.txt (pinned packages for search by meaning)
    - The owner's fastembed-models folder, for the embedding model that is copied into the image
    - scripts/knowledge_*.py, copied into the sandbox beside the owner_workspace plugin
    - agent/hermes-policy.yaml (OpenShell sandbox policy)
    - hermes_backup.py in the exporting-and-backing-up-hermes skill, run as the owner, for --recreate
    - /Users/agenthost/Library/Application Support/secure-agent-host/{relay-pass.key,web-pass.key}
    - agent/hermes_controlled_web_plugin/ and agent/hermes_owner_workspace_plugin/, copied into the sandbox
    - temp/upstream-build/bin/openshell and running com.secureagenthost.openshelld (18771)

Output:
    Creates running hermes-dev sandbox under agenthost and updates ssh-config-dev.

Key Functions:
    pinned_agent_image() - Read the exact pinned FROM digest from agent/Containerfile.
    agenthost_env() - Return the isolated XDG/HOME/TMPDIR environment for agenthost.
    resolve_public_url() - Resolve the HTTPS public_url for Hermes native reverse-proxy auth.
    model_files() - Read the embedding model's files and check each fingerprint.
    containerfile_text() - Write the instructions for the hardened image.
    build_hardened_image() - Build volume-stripped UID 1000 Hermes image inside agenthost VM.
    host_timezone() - Return the Mac's time zone name.
    run_backup_tool() - Run hermes_backup.py as the owner.
    sandbox_exists() - Ask OpenShell whether a sandbox exists, and stop if it can't say.
    delete_sandbox() - Delete a sandbox and make sure it is gone.
    ensure_sandbox() - Create or reuse hermes-dev via live openshelld mTLS CLI.
    sandbox_files() - List every file to put in the sandbox, with its permissions.
    configure_sandbox() - Deploy Hermes config, controlled_web plugin, web_research.py, jobs and scoped passes.
    main() - CLI entry point for four-account sandbox provisioning.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import pwd
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / "temp" / "podman-sandbox-trial"
LLAMA_DIR = ROOT / "temp" / "llama-server-trial"
OSHELL_BIN = ROOT / "temp" / "upstream-build" / "bin" / "openshell"
HERMES_SKILL = "plugins/secure-agent-host/.apm/skills/exporting-and-backing-up-hermes"  # the owner's data tools
PLUGINS = {"controlled_web": ROOT / "agent" / "hermes_controlled_web_plugin", "owner_workspace": ROOT / "agent" / "hermes_owner_workspace_plugin"}
SHARED = tuple(ROOT / "scripts" / f"knowledge_{name}.py" for name in ("store", "vectors", "search"))  # the Mac runs these same files
EMBEDDING_PACKAGES = ROOT / "agent" / "embedding-requirements.txt"
# BAAI/bge-small-en-v1.5 as approved in ADR 0026, in the owner's fastembed-models folder.
MODEL_SNAPSHOT = "models--Qdrant--bge-small-en-v1.5-onnx-Q/snapshots/aa8f8b060edb00e03bfdd08813a2949946c8ba55"
# Written as shasum prints them, fingerprint first.
MODEL_SHA256 = {name: fingerprint for fingerprint, name in (line.split() for line in """
13582bcf2effc85b7bf3d3f5532e686bc1c9ce86bb009d10f0ec33cbe92299dd  config.json
51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431  model_optimized.onnx
5d5b662e421ea9fac075174bb0688ee0d9431699900b90662acd44b2a350503a  special_tokens_map.json
d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66  tokenizer.json
0b29c7bfc889e53b36d9dd3e686dd4300f6525110eaa98c76a5dafceb2029f53  tokenizer_config.json
""".strip().splitlines())}
POLICY = ROOT / "agent" / "hermes-policy.yaml"
AGENTHOST_BASE = Path("/Users/agenthost/Library/Application Support/secure-agent-host")
IMAGE_TAG = "localhost/hermes-agent:v1.1.1-hardened"
SANDBOX_NAME = "hermes-dev"

HERMES_CONFIG_YAML = """model:
  default: qwen4-35b-a3b
  provider: custom
  base_url: http://host.openshell.internal:18085/v1
  api_key: {relay_pass}
  context_length: 65536
  max_tokens: 1024
  streaming: false
webapp:
  enabled: true
  host: 127.0.0.1
  port: 9120
{webapp_public_url_line}timezone: {timezone}
memory:
  write_approval: true
auxiliary:
  title_generation:
    model_upgrade_enabled: false
platform_toolsets:
  cli:
    - file
    - terminal
    - web
    - memory
    - session_search
    - todo
    - cronjob
    - owner-workspace
  api_server:
    - file
    - terminal
    - web
    - memory
    - session_search
    - todo
    - cronjob
    - owner-workspace
agent:
  disabled_toolsets:
    - desktop_ui
    - catalog
    - project
skills:
  external_dirs:
    - plugins/owner_workspace/skills
tools:
  tool_search:
    enabled: "off"
plugins:
  entries:
    controlled-web:
      enabled: true
      allow_tool_override: true
  enabled:
    - controlled-web
    - owner-workspace
  disabled: []
model_overrides:
  custom:
    qwen4-35b-a3b:
      stream_usage: false
      unsupported_params:
        - stream_options
        - reasoning_effort
max_turns: 8
telemetry:
  shared_metrics:
    enabled: false
    send: false
    offer_version: 2
"""

START_WEBAPP_SH = """#!/bin/sh
set -eu
_ready() {
  if [ -r /sandbox/hermes-data/webapp-session.key ]; then
    TOK=$(tr -d '\\r\\n' < /sandbox/hermes-data/webapp-session.key)
    curl -s -o /dev/null -w '%{http_code}' -H 'Host: 127.0.0.1:9120' -H "X-Hermes-Session-Token: $TOK" http://127.0.0.1:9120/ 2>/dev/null | grep -q '^200$'
  else
    curl -s -o /dev/null -w '%{http_code}' -H 'Host: 127.0.0.1:9120' http://127.0.0.1:9120/ 2>/dev/null | grep -q '^200$'
  fi
}
if _ready; then
  exit 0
fi
if [ -f /sandbox/hermes-data/webapp.pid ]; then
  kill "$(cat /sandbox/hermes-data/webapp.pid)" 2>/dev/null || true
  rm -f /sandbox/hermes-data/webapp.pid
fi
nohup env \\
  HOME=/sandbox/hermes-data \\
  HERMES_HOME=/sandbox/hermes-data \\
  HERMES_TUI_TOOLSETS=file,terminal,web,memory,session_search,todo,cronjob,owner-workspace \\
  HERMES_TIMEZONE={timezone} \\
  HERMES_DASHBOARD_SESSION_TOKEN=file:/sandbox/hermes-data/webapp-session.key \\
  /opt/hermes/.venv/bin/hermes gateway run > /sandbox/hermes-data/webapp.log 2>&1 </dev/null &
echo "$!" > /sandbox/hermes-data/webapp.pid
i=0
while [ "$i" -lt 50 ]; do
  if _ready; then
    exit 0
  fi
  sleep 0.5
  i=$((i + 1))
done
exit 1
"""

# Hermes runs these on a schedule without the model. Each one only calls the owner_workspace plugin.
JOB_PY = """import os, runpy, sys
os.environ["HERMES_TIMEZONE"] = "{timezone}"
tool = "/sandbox/hermes-data/plugins/owner_workspace/workspace_tools.py"
sys.argv = [tool, "{job}"]
runpy.run_path(tool, run_name="__main__")
"""
JOBS = {"overnight-research": "research-queue", "morning-briefing": "briefing"}

# Adds a missing job only, so one that the owner paused, changed or restored stays as it is.
ADD_JOBS_SH = """set -eu
export HOME=/sandbox/hermes-data HERMES_HOME=/sandbox/hermes-data
H=/opt/hermes/.venv/bin/hermes
rm -f /sandbox/work/bin/capture_idea.py
grep -q '"overnight-research"' $HERMES_HOME/cron/jobs.json 2>/dev/null || $H cron create '0 2 * * *' --name overnight-research --script overnight-research.py --no-agent --deliver local --catch-up on --timezone {timezone}
grep -q '"morning-briefing"' $HERMES_HOME/cron/jobs.json 2>/dev/null || $H cron create '0 6 * * *' --name morning-briefing --script morning-briefing.py --no-agent --deliver local --catch-up on --timezone {timezone}
"""

WEB_RESEARCH_PY = """#!/usr/bin/env python3
import http.client, json, pathlib, sys, urllib.parse
if len(sys.argv) < 3 or sys.argv[1] not in ("fetch", "search"):
    sys.exit("usage: web_research.py <fetch|search> <url_or_query>")
mode, arg = sys.argv[1], " ".join(sys.argv[2:])
token = pathlib.Path("/sandbox/hermes-data/web-gateway.pass").read_text().strip()
path = f"/fetch?url={urllib.parse.quote(arg, safe='')}" if mode == "fetch" else f"/search?q={urllib.parse.quote(arg, safe='')}"
conn = http.client.HTTPConnection("host.openshell.internal", 18086, timeout=20)
conn.request("GET", path, headers={"Authorization": f"Bearer {token}"})
resp = conn.getresponse()
body = resp.read().decode("utf-8", errors="replace")
if resp.status != 200:
    print(body, file=sys.stderr)
    sys.exit(1)
print(body)
"""


# Reads the exact Dependabot-pinned image@sha256 reference from agent/Containerfile.
def pinned_agent_image() -> str:
    """Extract the pinned FROM image reference from agent/Containerfile.

    Returns:
        Image reference string (e.g. 'nousresearch/hermes-agent:v1.1.1@sha256:...').
    """
    text = (ROOT / "agent" / "Containerfile").read_text(encoding="utf-8")
    match = re.search(r"^FROM\s+(\S+@sha256:[0-9a-f]{64})", text, re.MULTILINE)
    if not match:
        raise RuntimeError("No pinned FROM image@sha256 found in agent/Containerfile")
    return match.group(1)


# Returns the isolated HOME, TMPDIR, and XDG environment used by agenthost's LaunchDaemon.
def agenthost_env() -> dict[str, str]:
    """Build the isolated environment matching com.secureagenthost.openshelld.

    Returns:
        Environment dictionary for running podman as agenthost.
    """
    return {
        "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
        "HOME": "/Users/agenthost",
        "TMPDIR": str(AGENTHOST_BASE / "tmp"),
        "XDG_CONFIG_HOME": str(AGENTHOST_BASE / "xdg-config"),
        "XDG_DATA_HOME": str(AGENTHOST_BASE / "xdg-data"),
        "XDG_STATE_HOME": str(AGENTHOST_BASE / "xdg-state"),
    }


# Resolves Hermes's reverse-proxy webapp.public_url so native SessionTokenProvider auth engages.
def resolve_public_url(explicit: Optional[str] = None) -> str:
    """Resolve the non-loopback HTTPS public_url for Hermes native reverse-proxy auth.

    Args:
        explicit: Optional --public-url CLI argument.

    Returns:
        Validated https://<host> URL string, or empty string for loopback-only installs.
    """
    if explicit and explicit.strip():
        return explicit.strip().rstrip("/")
    pub_file = AGENTHOST_BASE / "webapp-public-url.txt"
    if pub_file.is_file():
        val = pub_file.read_text(encoding="utf-8").strip().rstrip("/")
        if val.startswith("https://"):
            return val
    sys.path.insert(0, str(ROOT / "scripts"))
    import guard_nginx_config as gnc  # noqa: E402
    dns = gnc.detect_tailscale_dns()
    return f"https://{dns}" if dns else ""


# Copied from the Mac and checked, so the build doesn't download a model and can't pick up another one.
def model_files(owner_home: Path) -> dict[str, bytes]:
    """Read the embedding model's files and check each fingerprint.

    Args:
        owner_home: The owner's home folder.

    Returns:
        Each file's name and content.

    Raises:
        RuntimeError: When a file is missing or isn't the approved one.
    """
    folder = owner_home / "Library" / "Application Support" / "secure-agent-host" / "fastembed-models" / MODEL_SNAPSHOT
    files = {}
    for name, expected in MODEL_SHA256.items():
        data = (folder / name).read_bytes() if (folder / name).is_file() else b""
        if hashlib.sha256(data).hexdigest() != expected:
            raise RuntimeError(f"the embedding model's {name} is missing or isn't the approved one")
        files[name] = data
    return files


# /opt/hermes is read-only to the agent, so the packages and the model go there.
def containerfile_text(image_ref: str) -> str:
    """Write the instructions for the hardened image.

    Args:
        image_ref: Pinned upstream Hermes image reference with @sha256 digest.

    Returns:
        A two-stage Containerfile. Its folder must hold requirements.txt and model/.
    """
    return (
        f"FROM {image_ref} AS upstream\n"
        "USER root\n"
        "COPY requirements.txt /tmp/requirements.txt\n"
        "RUN /opt/hermes/tools/uv-*/uv pip install --python /opt/hermes/.venv/bin/python --no-cache --no-deps "
        "--only-binary :all: --require-hashes -r /tmp/requirements.txt\n"
        "COPY model /opt/hermes/embedding-model\n"
        "RUN chmod -R a+rX /opt/hermes/embedding-model\n"
        "FROM docker.io/library/debian:bookworm-slim\n"
        "RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl python3 git "
        "&& rm -rf /var/lib/apt/lists/*\n"
        "COPY --from=upstream /opt/hermes /opt/hermes\n"
        "COPY --from=upstream /usr/local /usr/local\n"
        "RUN mkdir -p /sandbox/work /sandbox/hermes-data /home/hermes /tmp/hermes-runtime "
        "&& chown -R 1000:1000 /sandbox /home/hermes /tmp/hermes-runtime\n"
        'ENV PATH="/opt/hermes/bin:/opt/hermes/.venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" '
        "HOME=/home/hermes HERMES_HOME=/sandbox/hermes-data "
        "HERMES_WRITE_SAFE_ROOT=/sandbox XDG_RUNTIME_DIR=/tmp/hermes-runtime\n"
        "WORKDIR /sandbox/work\n"
        "USER 1000:1000\n"
    )


# Builds the volume-stripped, non-root UID/GID 1000:1000 Hermes image inside agenthost's VM.
def build_hardened_image(image_ref: str, owner_home: Path) -> None:
    """Build localhost/hermes-agent:v1.1.1-hardened inside agenthost's Podman VM.

    Uses a 2-stage Containerfile (pinned upstream Hermes -> debian:bookworm-slim
    with full /opt/hermes copied over) staged inside agenthost's 0700 tmp dir so
    no inherited anonymous VOLUME metadata exists and VM disk usage stays small.

    Args:
        image_ref: Pinned upstream Hermes image reference with @sha256 digest.
        owner_home: The owner's home folder, which holds the embedding model.
    """
    files = {"Containerfile": containerfile_text(image_ref).encode(), "requirements.txt": EMBEDDING_PACKAGES.read_bytes()}
    files |= {f"model/{name}": data for name, data in model_files(owner_home).items()}
    env_args = [f"{k}={v}" for k, v in agenthost_env().items()]
    pm = ["/usr/bin/sudo", "-u", "agenthost", "/usr/bin/env", *env_args, "/opt/homebrew/bin/podman", "--connection", "hermes-test"]
    # NEVER use `podman system prune` here. It deletes stopped containers, and a stopped sandbox holds all of Hermes's data.
    print("Building volume-free hardened Hermes image from pinned digest (~30s)...")
    ah_pw = pwd.getpwnam("agenthost")
    ctx_dir = AGENTHOST_BASE / "tmp" / "hermes-ctx"
    shutil.rmtree(ctx_dir, ignore_errors=True)
    try:
        (ctx_dir / "model").mkdir(parents=True, mode=0o700)
        os.chmod(ctx_dir, 0o700)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
        for name, data in files.items():
            (ctx_dir / name).write_bytes(data)
        # Handed over last, so agenthost can't change the folder while root writes to it.
        for path in (*sorted(ctx_dir.rglob("*"), reverse=True), ctx_dir):
            os.chown(path, ah_pw.pw_uid, ah_pw.pw_gid)
        subprocess.run([*pm, "build", "--format", "oci", "-t", IMAGE_TAG, "-f", str(ctx_dir / "Containerfile"), str(ctx_dir)], check=True)
    finally:
        shutil.rmtree(ctx_dir, ignore_errors=True)
    subprocess.run([*pm, "image", "prune", "-f"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def host_timezone() -> str:
    """Return the Mac's time zone name.

    Returns:
        A name such as Europe/Paris, or UTC when it can't be read.
    """
    name = os.path.realpath("/etc/localtime").partition("zoneinfo/")[2]
    return name if re.fullmatch(r"[A-Za-z0-9_+/-]{1,64}", name) else "UTC"


def run_backup_tool(owner: str, *args: str) -> str:
    """Run hermes_backup.py as the owner.

    Args:
        owner: The owner's account name. Backups belong to the owner, never to root.
        args: The script's arguments.

    Returns:
        What it printed.

    Raises:
        RuntimeError: When it fails.
    """
    done = subprocess.run(["/usr/bin/sudo", "-H", "-u", owner, sys.executable, str(ROOT / HERMES_SKILL / "scripts" / "hermes_backup.py"), *args],
                          stdout=subprocess.PIPE, text=True, check=False)
    print(done.stdout, end="")
    if done.returncode:
        raise RuntimeError(f"hermes_backup.py {args[0]} failed")
    return done.stdout


def sandbox_exists(env: dict[str, str]) -> bool:
    """Ask OpenShell whether a sandbox exists, and stop if it can't say.

    Args:
        env: The environment for the OpenShell client.

    Returns:
        True when hermes-dev exists.

    Raises:
        CalledProcessError: When OpenShell doesn't answer. No answer must never be read as "no sandbox".
    """
    listed = subprocess.run([str(OSHELL_BIN), "sandbox", "list"], capture_output=True, text=True, env=env, check=True)
    return any(line.split()[:1] == [SANDBOX_NAME] for line in listed.stdout.splitlines())


# The backup is made and restored into a scratch folder before anything is deleted.
def delete_sandbox(env: dict[str, str], owner: str, discard_data: bool) -> str:
    """Delete a sandbox and make sure it is gone.

    Args:
        env: The environment for the OpenShell client.
        owner: The owner's account name.
        discard_data: True only when the owner asked to lose the data, for a sandbox too broken to back up.

    Returns:
        The backup's path, or an empty string when the data was discarded.

    Raises:
        RuntimeError: When the backup fails or the sandbox is still there. After a failed backup, nothing was deleted.
    """
    backup = ""
    if not discard_data:
        said = run_backup_tool(owner, "create", "--label", "before-recreate", "--rehearse")
        found = re.search(r"^Backed up: (/.+\.tar) \(", said, re.MULTILINE)
        if not found:
            raise RuntimeError("the backup tool didn't name its file")
        backup = found.group(1)
    subprocess.run([str(OSHELL_BIN), "sandbox", "delete", SANDBOX_NAME], env=env, check=True)
    for _ in range(60):
        if not sandbox_exists(env):
            return backup
        time.sleep(1)
    raise RuntimeError(f"{SANDBOX_NAME} is still there after a minute. The backup is {backup or 'none'}")


# Creates or reuses hermes-dev via live openshelld and writes ssh-config-dev for the owner.
def ensure_sandbox(recreate: bool, owner: pwd.struct_passwd, discard_data: bool = False) -> tuple[Path, str]:
    """Create hermes-dev via openshelld (127.0.0.1:18771) and write ssh-config-dev.

    Args:
        recreate: When True, back up and delete any existing hermes-dev sandbox first.
        owner: The invoking owner's account.
        discard_data: When True, delete without a backup.

    Returns:
        The path of ssh-config-dev, and the backup to restore, if any.
    """
    env = {
        **os.environ,
        "XDG_CONFIG_HOME": str(TRIAL / "xdg-config"),
        "XDG_DATA_HOME": str(TRIAL / "xdg-data"),
        "XDG_STATE_HOME": str(TRIAL / "xdg-state"),
    }
    exists, backup = sandbox_exists(env), ""
    if exists and recreate:
        backup = delete_sandbox(env, owner.pw_name, discard_data)
        exists = False
    if not exists:
        subprocess.run(
            [
                str(OSHELL_BIN), "sandbox", "create", "--name", SANDBOX_NAME,
                "--from", IMAGE_TAG, "--policy", str(POLICY), "--detach", "--", "sleep", "infinity",
            ],
            env=env, check=True,
        )
    ssh_cfg = LLAMA_DIR / "ssh-config-dev"
    cfg = subprocess.run([str(OSHELL_BIN), "sandbox", "ssh-config", SANDBOX_NAME], capture_output=True, text=True, env=env, check=True)
    ssh_cfg.write_text(cfg.stdout, encoding="utf-8")
    os.chown(ssh_cfg, owner.pw_uid, owner.pw_gid)
    os.chmod(ssh_cfg, 0o600)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
    kh = TRIAL / "xdg-config" / "openshell" / "known_hosts" / "trial-podman" / f"openshell-{SANDBOX_NAME}.default"
    if kh.is_file():
        os.chown(kh, owner.pw_uid, owner.pw_gid)
    return ssh_cfg, backup


# Only scoped passes are in here. The model's real key stays with agentrelay.
def sandbox_files(relay_pass: str, web_pass: str, webapp_token: str, public_url: str, timezone: str) -> list[tuple[str, str, str]]:
    """List every file to put in the sandbox, with its permissions.

    Args:
        relay_pass: The pass for the request checker.
        web_pass: The pass for the web gateway.
        webapp_token: The Webapp's session token, or an empty string.
        public_url: The private https:// address, or an empty string.
        timezone: The owner's time zone.

    Returns:
        (path, content, permissions) for each file.
    """
    home = "/sandbox/hermes-data"
    pub_line = f"  public_url: {public_url}\n" if public_url else ""
    files = [
        (f"{home}/config.yaml", HERMES_CONFIG_YAML.format(relay_pass=relay_pass, webapp_public_url_line=pub_line, timezone=timezone), "600"),
        (f"{home}/.env", f"CUSTOM_API_KEY={relay_pass}\nOPENAI_API_KEY={relay_pass}\n", "600"),
        (f"{home}/web-gateway.pass", f"{web_pass}\n", "600"),
        ("/sandbox/work/web_research.py", WEB_RESEARCH_PY, "755"),
        (f"{home}/start-webapp.sh", START_WEBAPP_SH.replace("{timezone}", timezone), "700"),
    ]
    files += [(f"{home}/plugins/{name}/{path.name}", path.read_text(encoding="utf-8"), "644")
              for name, folder in PLUGINS.items() for path in sorted(folder.iterdir()) if path.suffix in (".py", ".yaml")]
    files += [(f"{home}/plugins/owner_workspace/shared/{path.name}", path.read_text(encoding="utf-8"), "644") for path in SHARED]
    files += [(f"{home}/plugins/owner_workspace/{path.relative_to(PLUGINS['owner_workspace'])}", path.read_text(encoding="utf-8"), "644")
              for path in sorted(PLUGINS["owner_workspace"].glob("skills/*/SKILL.md"))]
    files += [(f"{home}/scripts/{name}.py", JOB_PY.replace("{timezone}", timezone).replace("{job}", job), "600") for name, job in JOBS.items()]
    return files + ([(f"{home}/webapp-session.key", f"{webapp_token}\n", "600")] if webapp_token else [])


# Puts every file in place, stops Hermes, restores a backup if there is one, then starts Hermes and adds missing jobs.
def configure_sandbox(ssh_cfg: Path, public_url: Optional[str] = None, owner: str = "", backup: str = "") -> None:
    """Configure Hermes, its plugins, jobs and scoped passes inside hermes-dev.

    Args:
        ssh_cfg: Path to the OpenShell-generated SSH config for hermes-dev.
        public_url: Optional HTTPS public URL for Hermes native reverse-proxy auth gate.
        owner: The owner's account name, needed with a backup.
        backup: A backup to restore, or an empty string.
    """
    keys = {name: (AGENTHOST_BASE / name).read_text(encoding="utf-8").strip() if (AGENTHOST_BASE / name).is_file() else ""
            for name in ("relay-pass.key", "web-pass.key", "webapp-session.key")}
    if not keys["relay-pass.key"] or not keys["web-pass.key"]:
        raise RuntimeError("the relay or web pass is missing. Run install_four_account_daemons.py install first")
    timezone = host_timezone()
    env = {
        **os.environ,
        "XDG_CONFIG_HOME": str(TRIAL / "xdg-config"),
        "XDG_DATA_HOME": str(TRIAL / "xdg-data"),
        "XDG_STATE_HOME": str(TRIAL / "xdg-state"),
    }
    ssh = ["ssh", "-F", str(ssh_cfg), f"openshell-{SANDBOX_NAME}.default"]
    files = sandbox_files(keys["relay-pass.key"], keys["web-pass.key"], keys["webapp-session.key"], resolve_public_url(public_url), timezone)
    folders = " ".join(sorted({os.path.dirname(path) for path, _, _ in files}))
    subprocess.run([*ssh, f"mkdir -p {folders}"], env=env, check=True)
    for remote_path, content, mode in files:
        subprocess.run([*ssh, f"umask 077; cat > {remote_path} && chmod {mode} {remote_path}"], input=content, text=True, env=env, check=True)
    if backup:
        run_backup_tool(owner, "restore", backup, "--yes")
    stop_old = (
        "python3 -c 'import os,pathlib,signal; skip={1,os.getpid(),os.getppid()}; "
        "[os.kill(int(p.parent.name),signal.SIGTERM) for p in pathlib.Path(\"/proc\").glob(\"[0-9]*/cmdline\") "
        "if int(p.parent.name) not in skip and \"HERMES_SITE\" in p.read_bytes().decode(\"utf-8\",\"ignore\") "
        "and \"gateway\" in p.read_bytes().decode(\"utf-8\",\"ignore\")]' 2>/dev/null || true; "
        "sleep 1; "
    )
    start = "/sandbox/hermes-data/start-webapp.sh; " if keys["webapp-session.key"] else ""
    subprocess.run([*ssh, stop_old + start + ADD_JOBS_SH.replace("{timezone}", timezone)], env=env, check=True)


# CLI entry point requiring root so agenthost's Podman VM and 0600 scoped keys are accessible.
def main(argv: Optional[list[str]] = None) -> int:
    """Build hardened Hermes image in agenthost's VM and configure hermes-dev.

    Args:
        argv: Optional CLI argument list for testing.

    Returns:
        Exit code 0 on success, 1 on error.
    """
    parser = argparse.ArgumentParser(description="Provision hardened hermes-dev inside agenthost's Podman VM.")
    parser.add_argument("--recreate", action="store_true", help="back up, delete, create again and restore")
    parser.add_argument("--discard-data", action="store_true", help="with --recreate: LOSE all of Hermes's data, for a sandbox too broken to back up")
    parser.add_argument("--configure-only", action="store_true", help="skip image build/create and only deploy config/plugin/passes")
    parser.add_argument("--public-url", default=None, help="HTTPS public_url for Hermes native reverse-proxy auth gate")
    args = parser.parse_args(argv)
    if os.geteuid() != 0:
        print("ERROR: run with sudo: sudo python3 scripts/provision_agenthost_sandbox.py", file=sys.stderr)
        return 1
    sudo_user = os.environ.get("SUDO_USER", "")
    if not sudo_user or sudo_user == "root":
        print("ERROR: run it with sudo from your own account, so that backups belong to you.", file=sys.stderr)
        return 1
    backup = ""
    if args.configure_only:
        ssh_cfg = LLAMA_DIR / "ssh-config-dev"
    else:
        image_ref = pinned_agent_image()
        print(f"Building {IMAGE_TAG} from pinned {image_ref} inside agenthost's Podman VM...")
        build_hardened_image(image_ref, Path(pwd.getpwnam(sudo_user).pw_dir))
        print(f"Ensuring {SANDBOX_NAME} sandbox via live openshelld (127.0.0.1:18771)...")
        ssh_cfg, backup = ensure_sandbox(args.recreate, pwd.getpwnam(sudo_user), args.discard_data)
    print(f"Configuring Hermes, its plugins, jobs and scoped passes in {SANDBOX_NAME}...")
    configure_sandbox(ssh_cfg, public_url=args.public_url, owner=sudo_user, backup=backup)
    print(f"READY: {SANDBOX_NAME} provisioned under agenthost (SSH config: {ssh_cfg}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
