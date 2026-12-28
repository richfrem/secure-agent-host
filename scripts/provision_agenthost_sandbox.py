#!/usr/bin/env python3
"""Provision the hardened Hermes sandbox inside agenthost's dedicated Podman VM.

  sudo python3 scripts/provision_agenthost_sandbox.py
  sudo python3 scripts/provision_agenthost_sandbox.py --recreate

Purpose:
    Builds the volume-stripped, non-root (UID/GID 1000:1000) Hermes image pinned in
    agent/Containerfile inside agenthost's isolated Podman machine (hermes-test),
    creates the hermes-dev sandbox via live openshelld (127.0.0.1:18771), writes
    temp/llama-server-trial/ssh-config-dev for the owner, and deploys Hermes config,
    the native controlled_web plugin, web_research.py, and scoped relay/web passes
    (never the real llama-server backend key).

Usage Examples:
    sudo python3 scripts/provision_agenthost_sandbox.py
    sudo python3 scripts/provision_agenthost_sandbox.py --recreate

Key Input Dependencies:
    - agent/Containerfile (pinned nousresearch/hermes-agent@sha256:... image)
    - temp/llama-server-trial/hermes-policy-ip.yaml (OpenShell sandbox policy)
    - /Users/agenthost/Library/Application Support/secure-agent-host/{relay-pass.key,web-pass.key}
    - scripts/hermes_controlled_web_plugin/{__init__.py,plugin.yaml}
    - temp/upstream-build/bin/openshell and running com.secureagenthost.openshelld (18771)

Output:
    Creates running hermes-dev sandbox under agenthost and updates ssh-config-dev.

Key Functions:
    pinned_agent_image() - Read the exact pinned FROM digest from agent/Containerfile.
    agenthost_env() - Return the isolated XDG/HOME/TMPDIR environment for agenthost.
    resolve_public_url() - Resolve the HTTPS public_url for Hermes native reverse-proxy auth.
    build_hardened_image() - Build volume-stripped UID 1000 Hermes image inside agenthost VM.
    ensure_sandbox() - Create or reuse hermes-dev via live openshelld mTLS CLI.
    configure_sandbox() - Deploy Hermes config, controlled_web plugin, web_research.py, and scoped passes.
    main() - CLI entry point for four-account sandbox provisioning.
"""
from __future__ import annotations

import argparse
import os
import pwd
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / "temp" / "podman-sandbox-trial"
LLAMA_DIR = ROOT / "temp" / "llama-server-trial"
OSHELL_BIN = ROOT / "temp" / "upstream-build" / "bin" / "openshell"
PLUGIN_DIR = ROOT / "scripts" / "hermes_controlled_web_plugin"
AGENTHOST_BASE = Path("/Users/agenthost/Library/Application Support/secure-agent-host")
IMAGE_TAG = "localhost/hermes-agent:v1.1.1-hardened"
SANDBOX_NAME = "hermes-dev"

HERMES_CONFIG_YAML = """model:
  default: qwen-tiny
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
{webapp_public_url_line}platform_toolsets:
  cli:
    - file
    - terminal
    - web
    - memory
    - session_search
    - todo
    - cronjob
  api_server:
    - file
    - terminal
    - web
    - memory
    - session_search
    - todo
    - cronjob
agent:
  disabled_toolsets:
    - desktop_ui
    - catalog
    - project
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
  disabled: []
model_overrides:
  custom:
    qwen-tiny:
      stream_usage: false
      unsupported_params:
        - stream_options
max_turns: 8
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
  HERMES_TUI_TOOLSETS=file,terminal,web,memory,session_search,todo,cronjob \\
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


# Builds the volume-stripped, non-root UID/GID 1000:1000 Hermes image inside agenthost's VM.
def build_hardened_image(image_ref: str) -> None:
    """Build localhost/hermes-agent:v1.1.1-hardened inside agenthost's Podman VM.

    Uses a 2-stage Containerfile (pinned upstream Hermes -> debian:bookworm-slim
    with full /opt/hermes copied over) staged inside agenthost's 0700 tmp dir so
    no inherited anonymous VOLUME metadata exists and VM disk usage stays small.

    Args:
        image_ref: Pinned upstream Hermes image reference with @sha256 digest.
    """
    env_args = [f"{k}={v}" for k, v in agenthost_env().items()]
    pm = ["/usr/bin/sudo", "-u", "agenthost", "/usr/bin/env", *env_args, "/opt/homebrew/bin/podman", "--connection", "hermes-test"]
    subprocess.run([*pm, "rmi", "-f", "localhost/hermes-agent:v1.1.1-raw"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    subprocess.run([*pm, "system", "prune", "-f"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    cfile = (
        f"FROM {image_ref} AS upstream\n"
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
    print("Building volume-free hardened Hermes image from pinned digest (~30s)...")
    ah_pw = pwd.getpwnam("agenthost")
    ctx_dir = AGENTHOST_BASE / "tmp" / "hermes-ctx"
    ctx_dir.mkdir(parents=True, exist_ok=True)
    os.chown(ctx_dir, ah_pw.pw_uid, ah_pw.pw_gid)
    os.chmod(ctx_dir, 0o700)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
    cf_dst = ctx_dir / "Containerfile"
    cf_dst.write_text(cfile, encoding="utf-8")
    os.chown(cf_dst, ah_pw.pw_uid, ah_pw.pw_gid)
    os.chmod(cf_dst, 0o600)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
    try:
        subprocess.run([*pm, "build", "--format", "oci", "-t", IMAGE_TAG, "-f", str(cf_dst), str(ctx_dir)], check=True)
    finally:
        cf_dst.unlink(missing_ok=True)
        try:
            ctx_dir.rmdir()
        except OSError:
            pass
    subprocess.run([*pm, "image", "prune", "-f"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


# Creates or reuses hermes-dev via live openshelld and writes ssh-config-dev for the owner.
def ensure_sandbox(recreate: bool, owner_uid: int, owner_gid: int) -> Path:
    """Create hermes-dev via openshelld (127.0.0.1:18771) and write ssh-config-dev.

    Args:
        recreate: When True, delete any existing hermes-dev sandbox first.
        owner_uid: Invoking owner's numeric UID for ssh-config-dev ownership.
        owner_gid: Invoking owner's numeric GID for ssh-config-dev ownership.

    Returns:
        Path to the updated ssh-config-dev file.
    """
    env = {
        **os.environ,
        "XDG_CONFIG_HOME": str(TRIAL / "xdg-config"),
        "XDG_DATA_HOME": str(TRIAL / "xdg-data"),
        "XDG_STATE_HOME": str(TRIAL / "xdg-state"),
    }
    lst = subprocess.run([str(OSHELL_BIN), "sandbox", "list"], capture_output=True, text=True, env=env, check=False)
    exists = SANDBOX_NAME in lst.stdout
    if exists and recreate:
        subprocess.run([str(OSHELL_BIN), "sandbox", "delete", SANDBOX_NAME], env=env, check=False)
        exists = False
    if not exists:
        policy = LLAMA_DIR / "hermes-policy-ip.yaml"
        subprocess.run(
            [
                str(OSHELL_BIN), "sandbox", "create", "--name", SANDBOX_NAME,
                "--from", IMAGE_TAG, "--policy", str(policy), "--detach", "--", "sleep", "infinity",
            ],
            env=env, check=True,
        )
    ssh_cfg = LLAMA_DIR / "ssh-config-dev"
    cfg = subprocess.run([str(OSHELL_BIN), "sandbox", "ssh-config", SANDBOX_NAME], capture_output=True, text=True, env=env, check=True)
    ssh_cfg.write_text(cfg.stdout, encoding="utf-8")
    os.chown(ssh_cfg, owner_uid, owner_gid)
    os.chmod(ssh_cfg, 0o600)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
    kh = TRIAL / "xdg-config" / "openshell" / "known_hosts" / "trial-podman" / f"openshell-{SANDBOX_NAME}.default"
    if kh.is_file():
        os.chown(kh, owner_uid, owner_gid)
    return ssh_cfg


# Deploys Hermes config, native controlled_web plugin, web_research.py, and scoped passes via SSH.
def configure_sandbox(ssh_cfg: Path, public_url: Optional[str] = None) -> None:
    """Configure Hermes, controlled_web plugin, and scoped passes inside hermes-dev.

    Args:
        ssh_cfg: Path to the OpenShell-generated SSH config for hermes-dev.
        public_url: Optional HTTPS public URL for Hermes native reverse-proxy auth gate.
    """
    relay_pass = (AGENTHOST_BASE / "relay-pass.key").read_text(encoding="utf-8").strip()
    web_pass = (AGENTHOST_BASE / "web-pass.key").read_text(encoding="utf-8").strip()
    webapp_token_file = AGENTHOST_BASE / "webapp-session.key"
    webapp_token = webapp_token_file.read_text(encoding="utf-8").strip() if webapp_token_file.is_file() else ""
    resolved_pub = resolve_public_url(public_url)
    pub_line = f"  public_url: {resolved_pub}\n" if resolved_pub else ""
    env = {
        **os.environ,
        "XDG_CONFIG_HOME": str(TRIAL / "xdg-config"),
        "XDG_DATA_HOME": str(TRIAL / "xdg-data"),
        "XDG_STATE_HOME": str(TRIAL / "xdg-state"),
    }
    ssh = ["ssh", "-F", str(ssh_cfg), f"openshell-{SANDBOX_NAME}.default"]
    subprocess.run([*ssh, "mkdir -p /sandbox/hermes-data/plugins/controlled_web /sandbox/work"], env=env, check=True)
    uploads = [
        ("/sandbox/hermes-data/config.yaml", HERMES_CONFIG_YAML.format(relay_pass=relay_pass, webapp_public_url_line=pub_line), "600"),
        ("/sandbox/hermes-data/.env", f"CUSTOM_API_KEY={relay_pass}\nOPENAI_API_KEY={relay_pass}\n", "600"),
        ("/sandbox/hermes-data/web-gateway.pass", f"{web_pass}\n", "600"),
        ("/sandbox/hermes-data/plugins/controlled_web/__init__.py", (PLUGIN_DIR / "__init__.py").read_text(encoding="utf-8"), "644"),
        ("/sandbox/hermes-data/plugins/controlled_web/plugin.yaml", (PLUGIN_DIR / "plugin.yaml").read_text(encoding="utf-8"), "644"),
        ("/sandbox/work/web_research.py", WEB_RESEARCH_PY, "755"),
        ("/sandbox/hermes-data/start-webapp.sh", START_WEBAPP_SH, "700"),
    ]
    if webapp_token:
        uploads.append(("/sandbox/hermes-data/webapp-session.key", f"{webapp_token}\n", "600"))
    for remote_path, content, mode in uploads:
        subprocess.run([*ssh, f"cat > {remote_path} && chmod {mode} {remote_path}"], input=content, text=True, env=env, check=True)
    if webapp_token:
        stop_old = (
            "python3 -c 'import os,pathlib,signal; skip={1,os.getpid(),os.getppid()}; "
            "[os.kill(int(p.parent.name),signal.SIGTERM) for p in pathlib.Path(\"/proc\").glob(\"[0-9]*/cmdline\") "
            "if int(p.parent.name) not in skip and \"HERMES_SITE\" in p.read_bytes().decode(\"utf-8\",\"ignore\") "
            "and \"gateway\" in p.read_bytes().decode(\"utf-8\",\"ignore\")]' 2>/dev/null || true; "
            "sleep 1; /sandbox/hermes-data/start-webapp.sh"
        )
        subprocess.run([*ssh, stop_old], env=env, check=True)


# CLI entry point requiring root so agenthost's Podman VM and 0600 scoped keys are accessible.
def main(argv: Optional[list[str]] = None) -> int:
    """Build hardened Hermes image in agenthost's VM and configure hermes-dev.

    Args:
        argv: Optional CLI argument list for testing.

    Returns:
        Exit code 0 on success, 1 on error.
    """
    parser = argparse.ArgumentParser(description="Provision hardened hermes-dev inside agenthost's Podman VM.")
    parser.add_argument("--recreate", action="store_true", help="delete and recreate existing hermes-dev sandbox")
    parser.add_argument("--configure-only", action="store_true", help="skip image build/create and only deploy config/plugin/passes")
    parser.add_argument("--public-url", default=None, help="HTTPS public_url for Hermes native reverse-proxy auth gate")
    args = parser.parse_args(argv)
    if os.geteuid() != 0:
        print("ERROR: run with sudo: sudo python3 scripts/provision_agenthost_sandbox.py", file=sys.stderr)
        return 1
    sudo_user = os.environ.get("SUDO_USER", "")
    pw = pwd.getpwnam(sudo_user) if sudo_user else pwd.getpwuid(os.getuid())
    if args.configure_only:
        ssh_cfg = LLAMA_DIR / "ssh-config-dev"
    else:
        image_ref = pinned_agent_image()
        print(f"Building {IMAGE_TAG} from pinned {image_ref} inside agenthost's Podman VM...")
        build_hardened_image(image_ref)
        print(f"Ensuring {SANDBOX_NAME} sandbox via live openshelld (127.0.0.1:18771)...")
        ssh_cfg = ensure_sandbox(args.recreate, pw.pw_uid, pw.pw_gid)
    print(f"Configuring Hermes, controlled_web plugin, and scoped passes in {SANDBOX_NAME}...")
    configure_sandbox(ssh_cfg, public_url=args.public_url)
    print(f"READY: {SANDBOX_NAME} provisioned under agenthost (SSH config: {ssh_cfg}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
