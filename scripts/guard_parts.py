#!/usr/bin/env python3
"""The Guard's fixed pieces: the pinned sign-in program, its settings, and the older local Nginx settings.

Purpose:
    Used by the service installer and guard_service.py, and by the practice tests that check the same pieces.
    It belongs to the application, so nothing that installs or runs the Guard depends on a test or a skill.
    It asks no questions and downloads nothing: check_guard.py in the practice skill does that, with the owner's yes.

Usage Examples:
    From another script: import guard_parts, then guard_parts.verified()
    python3 tests/test_guard_parts.py    (runs this file's tests)

Key Input Dependencies:
    - The pinned oauth2-proxy archive in ~/Library/Caches/secure-agent-host. Its SHA-256 must match
    - ~/.config/secure-agent-host/guard.json and guard-client-secret, for the Entra settings
    - /usr/bin/openssl, and Nginx on the PATH
    - Python standard library only

Key Functions:
    b64() - Encode bytes as URL-safe base64 without the = padding, as JWTs need.
    verified() - Say whether the oauth2-proxy archive is there and its SHA-256 matches the pinned value.
    openssl() - Run /usr/bin/openssl with the given arguments and return what it printed.
    make_keys() - Create signing keys and a self-signed certificate for the site, and return the public key modulus.
    nginx_settings() - Build the nginx.conf text. Every page needs a sign-in, except the sign-in pages themselves.
    checker_arguments() - Build the oauth2-proxy settings. Only the Agent.Owner role may pass.
    find_nginx() - Return the path and version of Nginx, or None if it is not installed.
    wait_for() - Wait up to 15 seconds for a port to accept connections, and stop early if the program exits.
    unpack() - Extract oauth2-proxy from the archive into a folder, and write a new random cookie secret there.
    nginx_command() - Return the command that starts Nginx with a folder's settings file.
    issuer() - Return the Entra sign-in address for the tenant, ending in /v2.0.
    settings() - Build the oauth2-proxy settings for Entra, and match users by their permanent ID.
"""
from __future__ import annotations

import base64
import hashlib
import re
import secrets
import shutil
import socket
import subprocess
import tarfile
import time
from pathlib import Path

VERSION = "7.15.6"
SHA = "e41acbcd4a3f6bc4b50a1b0d25ff3c63074675ee24e60c68cfede20805aa7f17"
NGINX_MIN = (1, 31, 11)  # earlier versions have known flaws
URL = f"https://github.com/oauth2-proxy/oauth2-proxy/releases/download/v{VERSION}/oauth2-proxy-v{VERSION}.darwin-arm64.tar.gz"
ARCHIVE = Path.home() / "Library/Caches/secure-agent-host" / f"oauth2-proxy-{VERSION}-darwin-arm64.tar.gz"
ROLE = "Agent.Owner"
LOGIN = "https://login.microsoftonline.com"
CONFIG = Path.home() / ".config" / "secure-agent-host" / "guard.json"
SECRET = CONFIG.with_name("guard-client-secret")
SITE, PORT = "localhost", 9443  # Entra must know the exact return address, and accepts no *.localhost names


def b64(data: bytes) -> str:
    """Encode bytes as URL-safe base64 with the = padding removed.

    Args:
        data: The bytes to encode.

    Returns:
        The encoded text.
    """
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def verified() -> bool:
    """Check that the oauth2-proxy archive is there and matches the pinned SHA-256.

    Returns:
        True if the archive is usable, otherwise False.
    """
    return ARCHIVE.is_file() and hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() == SHA


def openssl(*args: str, data: bytes | None = None) -> bytes:
    """Run /usr/bin/openssl and return what it printed.

    Args:
        *args: Arguments for openssl, such as "dgst" or "-sha256".
        data: Bytes to send to openssl's standard input, if any.

    Returns:
        The bytes openssl wrote to its standard output.

    Raises:
        subprocess.CalledProcessError: If openssl exits with an error.
    """
    return subprocess.run(["/usr/bin/openssl", *args], input=data, check=True, capture_output=True).stdout


def make_keys(folder: Path, site: str) -> str:
    """Create signing keys and a self-signed certificate for the site.

    Args:
        folder: The folder to write the keys and certificate in.
        site: The host name the certificate is issued for.

    Returns:
        The public key modulus of right.pem, in URL-safe base64. The sign-in service publishes it.
    """
    for name in ("right", "wrong"):
        openssl("genrsa", "-out", str(folder / f"{name}.pem"), "2048")
    (folder / "tls.conf").write_text(
        "[req]\ndistinguished_name=d\nx509_extensions=x\nprompt=no\n[d]\nCN=made-up guard\n[x]\nbasicConstraints=critical,CA:TRUE\n"
        f"subjectAltName=DNS:{site}\n")
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-config", str(folder / "tls.conf"),
            "-keyout", str(folder / "tls.key"), "-out", str(folder / "tls.crt"))
    text = openssl("rsa", "-in", str(folder / "right.pem"), "-noout", "-modulus").decode()
    return b64(bytes.fromhex(text.strip().split("=")[1]))


# Every page is closed by default. Only the four oauth2 pages and the sign-in redirect are open, and any new page must stay behind auth_request.
def nginx_settings(folder: Path, port: int, checker: int, gateway: int, site: str) -> str:
    """The sign-in check is set for the whole server, so a page added later is closed unless someone opens it.

    Args:
        folder: The folder, used for the PID, temp and certificate files.
        port: The port Nginx listens on.
        checker: The port oauth2-proxy listens on.
        gateway: The port the gateway behind it listens on.
        site: The host name Nginx answers for.

    Returns:
        The full nginx.conf text.
    """
    host_header = site if port == 443 else f"{site}:{port}"
    headers = "".join(f"      proxy_set_header {name} {value};\n" for name, value in (
        ("Host", host_header), ("X-Real-IP", "$remote_addr"), ("X-Forwarded-For", "$remote_addr"), ("X-Forwarded-Proto", "https"),
        ("X-Forwarded-Host", host_header), ("X-Forwarded-Uri", "$request_uri")))
    # The gateway gets only these. The session cookie, and any identity a browser makes up, stop here.
    passed = "".join(f"      proxy_set_header {name} ${'http_' + name.lower().replace('-', '_')};\n" for name in (
        "Accept", "Accept-Language", "Content-Type", "If-Modified-Since", "If-None-Match", "Last-Event-ID", "Origin", "Range", "User-Agent"))
    own = re.escape(f"https://{host_header}")
    return f"""daemon off;
worker_processes 1;
pid "{folder}/nginx.pid";
error_log stderr warn;
events {{ worker_connections 64; }}
http {{
  access_log off;
  server_tokens off;
  client_body_temp_path "{folder}/t1"; proxy_temp_path "{folder}/t2"; fastcgi_temp_path "{folder}/t3"; uwsgi_temp_path "{folder}/t4"; scgi_temp_path "{folder}/t5";
  ssl_certificate "{folder}/tls.crt";
  ssl_certificate_key "{folder}/tls.key";
  ssl_protocols TLSv1.3;
  proxy_buffer_size 16k; proxy_buffers 8 16k;
  map "$request_method $http_origin" $other_website {{
    default 1;
    "~^(GET|HEAD) $" 0;
    "~^[A-Z]+ {own}$" 0;
  }}
  # Coming back from Microsoft's sign-in page also counts as cross-site. So opening the page itself is allowed,
  # but no other request, frame or sign-out that another website starts.
  map "$http_sec_fetch_site $http_sec_fetch_mode $http_sec_fetch_dest $request_method $uri" $cross_site {{
    default 0;
    "~^cross-site navigate document GET /(?!oauth2/)" 0;
    "~^cross-site [^ ]* [^ ]* [^ ]+ /oauth2/(callback|start)$" 0;
    "~^cross-site " 1;
  }}
  server {{ listen 127.0.0.1:{port} ssl default_server; return 444; }}
  server {{
    listen 127.0.0.1:{port} ssl;
    server_name {site};
    add_header Strict-Transport-Security "max-age=31536000" always;
    add_header X-Frame-Options "DENY" always;
    add_header Content-Security-Policy "frame-ancestors 'none'" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "no-referrer" always;
    if ($other_website) {{ return 403; }}
    if ($cross_site) {{ return 403; }}
    auth_request /oauth2/auth;
    error_page 401 = @signin;
    location / {{
      proxy_pass_request_headers off;
{headers}{passed}      proxy_pass http://127.0.0.1:{gateway};
    }}
    location = /oauth2/auth {{
      internal;
      auth_request off;
      proxy_pass_request_headers off;
{headers}      proxy_set_header Cookie $http_cookie;
      proxy_set_header X-Forwarded-Method $request_method;
      proxy_set_header Content-Length "";
      proxy_pass_request_body off;
      proxy_pass http://127.0.0.1:{checker};
    }}
    location = /oauth2/start {{
      auth_request off;
{headers}      proxy_pass http://127.0.0.1:{checker};
    }}
    location = /oauth2/callback {{
      auth_request off;
{headers}      proxy_pass http://127.0.0.1:{checker};
    }}
    location = /oauth2/sign_out {{
      auth_request off;
{headers}      proxy_pass http://127.0.0.1:{checker};
    }}
    location @signin {{ auth_request off; return 302 /oauth2/start?rd=/; }}
  }}
}}
"""


# Builds every oauth2-proxy setting in one place, so the practice test and the Entra sign-in share one set of security settings.
def checker_arguments(folder: Path, port: int, checker: int, signin: str, site: str, client: str, **changes: object) -> list[str]:
    """Settings for oauth2-proxy. It treats the token's roles as its groups, and allows only the owner's.

    'changes' replaces or adds settings, with _ for -. Never add skip-auth-*, trusted-ip or ping-user-agent: past sign-in bypasses were in those settings.

    Args:
        folder: The folder, which holds the client secret, the cookie secret and the program.
        port: The port Nginx listens on, used for the redirect address.
        checker: The port oauth2-proxy listens on.
        signin: The sign-in service's address.
        site: The host name Nginx answers for.
        client: The app's client ID at the sign-in service.
        **changes: Settings to replace or add, with _ in place of -.

    Returns:
        The settings as --name=value strings.
    """
    chosen = {
        "http-address": f"127.0.0.1:{checker}", "provider": "oidc", "oidc-issuer-url": signin, "client-id": client,
        "client-secret-file": folder / "client-secret", "cookie-secret-file": folder / "cookie-secret",
        "redirect-url": f"https://{site}:{port}/oauth2/callback", "scope": "openid profile email",
        "oidc-groups-claim": "roles", "allowed-group": ROLE, "email-domain": "*", "code-challenge-method": "S256",
        "insecure-oidc-skip-nonce": "false",  # it skips this check unless told not to
        "reverse-proxy": "true", "trusted-proxy-ip": "127.0.0.1/32", "skip-provider-button": "true",
        "cookie-name": "__Host-_oauth2_proxy", "cookie-secure": "true", "cookie-httponly": "true", "cookie-samesite": "lax", "cookie-expire": "1h",
        "upstream": "static://202", "request-logging": "false",
        **{name.replace("_", "-"): value for name, value in changes.items()}}
    return [f"--{name}={value}" for name, value in chosen.items()]


def find_nginx() -> tuple[str, tuple[int, int, int]] | None:
    """Return (path, version) or None if Nginx isn't installed.

    Returns:
        The path to nginx and its (major, minor, patch) version, or None if nginx is not on the PATH
        or doesn't say its version.
    """
    path = shutil.which("nginx")
    if not path:
        return None
    text = subprocess.run([path, "-v"], capture_output=True, text=True).stderr
    version = re.search(r"nginx/(\d+)\.(\d+)\.(\d+)", text)
    return (path, tuple(map(int, version.groups()))) if version else None


def wait_for(port: int, process: subprocess.Popen) -> bool:
    """Wait up to 15 seconds for a port to accept connections.

    Args:
        port: The port on 127.0.0.1 to try.
        process: The program that should open the port. The wait ends early if it exits.

    Returns:
        True if the port accepted a connection, otherwise False.
    """
    deadline = time.time() + 15
    while time.time() < deadline and process.poll() is None:
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.2)
    return False


def unpack(folder: Path) -> None:
    """Put oauth2-proxy and a new cookie secret in the folder.

    Args:
        folder: The folder to fill.
    """
    with tarfile.open(ARCHIVE) as archive:
        member = next(m for m in archive if m.isreg() and Path(m.name).name == "oauth2-proxy")
        (folder / "oauth2-proxy").write_bytes(archive.extractfile(member).read())
    (folder / "oauth2-proxy").chmod(0o700)
    (folder / "cookie-secret").write_bytes(secrets.token_bytes(32))


def nginx_command(folder: Path) -> list[str]:
    """Return the command that starts Nginx with the folder's settings.

    Args:
        folder: The folder that holds nginx.conf.

    Returns:
        The command as a list of arguments, ready for subprocess.
    """
    return [find_nginx()[0], "-e", "stderr", "-p", str(folder), "-c", str(folder / "nginx.conf")]


def issuer(ids: dict[str, str]) -> str:
    """Return the Entra sign-in address for the tenant.

    Args:
        ids: The saved IDs. Only the tenant ID is used.

    Returns:
        The address, such as https://login.microsoftonline.com/<tenant>/v2.0.
    """
    return f"{LOGIN}/{ids['tenant']}/v2.0"


def settings(folder: Path, checker: int, ids: dict[str, str]) -> list[str]:
    """Build the oauth2-proxy settings for Entra, using the shared Guard settings.

    Args:
        folder: The folder, which holds the cookie secret and the program.
        checker: The port oauth2-proxy listens on.
        ids: The saved client ID and tenant ID.

    Returns:
        The settings as --name=value strings.
    """
    # 'oid' is Entra's permanent ID for a user. New users have no email in their token, and email can change.
    return checker_arguments(folder, PORT, checker, issuer(ids), SITE, ids["client"],
                             client_secret_file=SECRET, scope="openid profile", oidc_email_claim="oid")
