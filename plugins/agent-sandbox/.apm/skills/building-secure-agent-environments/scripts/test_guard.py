#!/usr/bin/env python3
"""Test the Guard (Nginx + oauth2-proxy) alone, with a made-up sign-in service and a made-up gateway behind it.

  test_guard.py download   ask, then download the pinned oauth2-proxy (20 MB) and check its checksum
  test_guard.py            run the test; everything listens only on this Mac and is removed afterwards

It uses no real account, key or VM. Exit 0 means passed, 1 failed and 3 not tested.

Purpose:
    Tests the Guard, the Nginx and oauth2-proxy pair that stands in front of the agent's pages. It runs both
    programs on local ports only, signs in to a made-up sign-in service, and checks who gets through, including
    known sign-in bypass tricks. Each check prints WORKS or NOT WORKING.

Usage Examples:
    python3 scripts/test_guard.py download    ask first, then download oauth2-proxy 7.15.6 and check its SHA-256
    python3 scripts/test_guard.py             run the test; prints one line per check and exits 0, 1 or 3

Key Input Dependencies:
    - Nginx 1.31.11 or later on the PATH, found with shutil.which. Without it the test prints "Not tested".
    - The oauth2-proxy archive in ~/Library/Caches/secure-agent-host. Its SHA-256 must match the pinned value.
      Only the download mode fetches it, from GitHub.
    - explain.py in the same folder. The download mode asks the owner before it runs.
    - /usr/bin/openssl, which makes the test keys and signs the made-up tokens.
    - pgrep and lsof, which check the addresses the programs listen on and connect to.
    - Environment: nothing from the user. Programs start with only PATH, HOME and TMPDIR set, in a temporary
      folder that is removed afterwards.
    - Standard library only otherwise.

Key Functions:
    b64() - Encode bytes as URL-safe base64 without the = padding, as JWTs need.
    verified() - Say whether the oauth2-proxy archive is there and its SHA-256 matches the pinned value.
    download() - Ask first, then download the pinned oauth2-proxy archive and keep it only if its checksum matches.
    openssl() - Run /usr/bin/openssl with the given arguments and return what it printed.
    Quiet.log_message() - Do nothing, so the made-up servers don't print every request.
    Quiet.answer() - Send one reply with a status code, a JSON or raw body, and any extra headers.
    SignIn.do_GET() - Serve the made-up sign-in service's discovery, key, authorize and user-info pages.
    SignIn.claims() - Return the made-up user's claims, with roles only when the test gives some.
    SignIn.do_POST() - Issue a token signed with the test's key and carrying the nonce from the last /authorize visit.
    Gateway.do_GET() - Count the request and answer with the made-up gateway text.
    serve() - Start a server on a free port on 127.0.0.1 in a background thread and return it.
    free_port() - Ask the system for an unused port on 127.0.0.1.
    make_keys() - Create the test keys and a self-signed certificate for the site, and return the public key modulus.
    nginx_settings() - Build the nginx.conf text. Everything listens on 127.0.0.1, and every page needs a sign-in
      except the sign-in pages themselves.
    checker_arguments() - Build the oauth2-proxy settings. Only the Agent.Owner role may pass.
    find_nginx() - Return the path and version of Nginx, or None if it is not installed.
    Browser.__init__() - Start a browser with an empty cookie jar that trusts only the test certificate.
    Browser.get() - Fetch one address and return (status, text, final address). Redirects are followed only when asked.
    sockets() - List the addresses that the programs in the given process groups listen on, and the outside
      addresses they connect to.
    wait_for() - Wait up to 15 seconds for a port to accept connections, and stop early if the program exits.
    not_ready() - Return why the Guard can't be tested here, or None if it can.
    unpack() - Extract oauth2-proxy from the archive into a folder, and write a new random cookie secret there.
    nginx_command() - Return the command that starts Nginx with the test's settings file.
    start() - Start one program with a clean environment and send its output to a log file in the folder.
    last_messages() - Return the last few lines of a program's log, for error messages.
    Guard.__init__() - Prepare the keys, the settings and the made-up servers in a folder.
    Guard.open() - Start oauth2-proxy, then Nginx, and wait for each.
    Guard.watch() - Record every outside address the programs connect to, until the test ends.
    Guard.stop() - Kill one running program and its children, then wait for it to end.
    Guard.end_sessions() - End every session at once, by changing the cookie secret.
    Guard.close() - Stop everything this run started.
    check_owner() - Check that nobody gets in without signing in, and that the owner does.
    check_sign_ins() - Check that the wrong people, a forged token and a reused token are all refused.
    check_tricks() - Check that known ways to skip the sign-in don't work, and nor does a changed session cookie.
    check_requests() - Check that other websites can't use the owner's session, and that the gateway sees no cookie or made-up identity.
    check_sessions() - Check that signing out works, and that ending all sessions shuts out a copied cookie.
    check_when_stopped() - Check where the Guard listens, that it fails closed, and that it contacted nothing outside.
    test() - Start the Guard, run each check in order, and return 0 if all pass, 1 if any fail, or 3 if the test could not run.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import http.client
import http.cookiejar
import http.server
import json
import os
import re
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import explain  # noqa: E402
from report import Report  # noqa: E402

VERSION = "7.15.6"
SHA = "e41acbcd4a3f6bc4b50a1b0d25ff3c63074675ee24e60c68cfede20805aa7f17"
NGINX_MIN = (1, 31, 11)  # earlier versions have known flaws
URL = f"https://github.com/oauth2-proxy/oauth2-proxy/releases/download/v{VERSION}/oauth2-proxy-v{VERSION}.darwin-arm64.tar.gz"
ARCHIVE = Path.home() / "Library/Caches/secure-agent-host" / f"oauth2-proxy-{VERSION}-darwin-arm64.tar.gz"
ROLE, CLIENT = "Agent.Owner", "made-up-client"
SITE = "agent.guard.localhost"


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


# Downloads only after a yes from the owner, and keeps the file only if its checksum matches the pinned value.
def download() -> int:
    """Download the pinned oauth2-proxy archive after the owner agrees.

    Returns:
        0 if the archive is ready, 1 if the checksum was wrong, 3 if the owner said no or the download failed.
    """
    if verified():
        print("Already downloaded, and its checksum is right.")
        return 0
    if not explain.agree("guard", f"Download oauth2-proxy {VERSION} (20 MB) from github.com/oauth2-proxy?"):
        print("Nothing was downloaded.")
        return 3
    ARCHIVE.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(URL, timeout=60) as reply:
            data = reply.read(100 * 2 ** 20)
    except (OSError, http.client.HTTPException) as error:
        print(f"Not tested: the download failed ({type(error).__name__}). Nothing was kept.")
        return 3
    if hashlib.sha256(data).hexdigest() != SHA:
        print("STOPPED: the checksum is wrong. Nothing was kept.")
        return 1
    part = ARCHIVE.with_suffix(".part")
    part.write_bytes(data)
    part.replace(ARCHIVE)
    print("Downloaded, and its checksum is right.")
    return 0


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


# Base for the made-up servers. It keeps the test output readable by not logging each request.
class Quiet(http.server.BaseHTTPRequestHandler):
    """A request handler that doesn't log requests, and can send a reply in one call."""

    def log_message(self, *_: object) -> None:
        """Do nothing, so the made-up servers don't print every request.

        Args:
            *_: The log values, which are ignored.
        """
        pass

    def answer(self, body: object, code: int = 200, **headers: str) -> None:
        """Send one reply.

        Args:
            body: Bytes sent as they are, or anything JSON can hold, which is sent as JSON.
            code: The HTTP status code.
            **headers: Extra response headers, such as Location.
        """
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        for name, value in {"Content-Type": "application/json", "Content-Length": str(len(data)), **headers}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)


# Stands in for a real sign-in service. The test chooses who signs in, their roles, and the key that signs each token.
class SignIn(Quiet):
    """A made-up sign-in service. server.person says who signs in next; server.key_file signs their token."""

    # /authorize remembers the nonce, so the next token carries the nonce from the sign-in that asked for it.
    def do_GET(self) -> None:
        """Serve the sign-in service's discovery, key, authorize and user-info pages."""
        where, query = urllib.parse.urlparse(self.path), urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        base = self.server.base
        if where.path == "/.well-known/openid-configuration":
            self.answer({"issuer": base, "authorization_endpoint": base + "/authorize", "token_endpoint": base + "/token",
                         "jwks_uri": base + "/keys", "userinfo_endpoint": base + "/me", "response_types_supported": ["code"],
                         "subject_types_supported": ["public"], "code_challenge_methods_supported": ["S256"], "id_token_signing_alg_values_supported": ["RS256"]})
        elif where.path == "/keys":
            self.answer({"keys": [{"kty": "RSA", "alg": "RS256", "use": "sig", "kid": "k1", "n": self.server.modulus, "e": "AQAB"}]})
        elif where.path == "/authorize":
            self.server.nonce = query.get("nonce", [None])[0]
            back = urllib.parse.urlencode({"code": secrets.token_urlsafe(16), "state": query["state"][0]})
            self.answer(b"", 302, Location=f"{query['redirect_uri'][0]}?{back}")
        elif where.path == "/me":
            self.answer(self.claims())
        else:
            self.answer(b"", 404)

    def claims(self) -> dict[str, object]:
        """Return the made-up user's claims.

        Returns:
            The claims, with a roles claim only when the test gives roles.
        """
        name, roles = self.server.person
        return {"sub": name, "email": f"{name}@example.com", "email_verified": True, "name": name, **({"roles": roles} if roles else {})}

    def do_POST(self) -> None:
        """Issue a token signed with the test's key. The nonce is replayed from another visit when the test asks for it."""
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        now = int(time.time())
        claims = {**self.claims(), "iss": self.server.base, "aud": CLIENT, "iat": now, "exp": now + 600}
        if self.server.nonce:
            claims["nonce"] = "from-another-visit" if getattr(self.server, "replay", False) else self.server.nonce
        body = ".".join(b64(json.dumps(x).encode()) for x in ({"alg": "RS256", "typ": "JWT", "kid": "k1"}, claims))
        signature = openssl("dgst", "-sha256", "-sign", self.server.key_file, data=body.encode())
        self.answer({"access_token": secrets.token_urlsafe(16), "token_type": "Bearer", "expires_in": 600,
                     "id_token": f"{body}.{b64(signature)}"})


class Gateway(Quiet):
    """The made-up gateway behind the Guard. It counts what reaches it, and keeps the last request's headers."""

    def do_GET(self) -> None:
        """Count the request and answer with the made-up gateway text. POST, PUT and OPTIONS use this too."""
        self.server.hits += 1
        self.server.seen = {name.lower(): value for name, value in self.headers.items()}
        self.answer(b"MADE-UP GATEWAY")

    do_POST = do_PUT = do_OPTIONS = do_GET


def serve(handler: type[http.server.BaseHTTPRequestHandler]) -> http.server.ThreadingHTTPServer:
    """Start a server on a free port on 127.0.0.1, in a background thread.

    Args:
        handler: The request handler class the server uses.

    Returns:
        The running server. Its server_port attribute gives the port.
    """
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def free_port() -> int:
    """Ask the system for a port that nothing is using on 127.0.0.1.

    Returns:
        The port number. Another program could take it before the test uses it.
    """
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def make_keys(folder: Path, site: str = SITE) -> str:
    """Create the test keys and a self-signed certificate for the site.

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
def nginx_settings(folder: Path, port: int, checker: int, gateway: int, site: str = SITE) -> str:
    """The sign-in check is set for the whole server, so a page added later is closed unless someone opens it.

    Args:
        folder: The test folder, used for the PID, temp and certificate files.
        port: The port Nginx listens on.
        checker: The port oauth2-proxy listens on.
        gateway: The port the made-up gateway listens on.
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


# Builds every oauth2-proxy setting in one place, so the made-up test and the Entra test share one set of security settings.
def checker_arguments(folder: Path, port: int, checker: int, signin: str, site: str = SITE, **changes: object) -> list[str]:
    """Settings for oauth2-proxy. It treats the token's roles as its groups, and allows only the owner's.

    'changes' replaces or adds settings, with _ for -. Never add skip-auth-*, trusted-ip or ping-user-agent: past sign-in bypasses were in those settings.

    Args:
        folder: The test folder, which holds the client secret, the cookie secret and the program.
        port: The port Nginx listens on, used for the redirect address.
        checker: The port oauth2-proxy listens on.
        signin: The sign-in service's address.
        site: The host name Nginx answers for.
        **changes: Settings to replace or add, with _ in place of -.

    Returns:
        The settings as --name=value strings.
    """
    chosen = {
        "http-address": f"127.0.0.1:{checker}", "provider": "oidc", "oidc-issuer-url": signin, "client-id": CLIENT,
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


# Each Browser has its own cookies, so every check starts signed out unless it signs in itself.
class Browser:
    """A fresh browser: its own cookies, and it trusts only the test's certificate."""

    def __init__(self, folder: Path) -> None:
        """Start a browser with an empty cookie jar.

        Args:
            folder: The test folder, which holds the certificate the browser trusts.
        """
        self.jar = http.cookiejar.CookieJar()
        self.trust = ssl.create_default_context(cafile=str(folder / "tls.crt"))

    # Stay stops redirects when follow is False, so the test can read where the Guard sent the browser.
    def get(self, address: str, follow: bool = True, method: str = "GET",
            headers: dict[str, str] | None = None) -> tuple[int | None, str, str]:
        """Return (status, text, final address).

        Args:
            address: The full address to fetch.
            follow: True to follow redirects, False to stop at the first one.
            method: The HTTP method to send.
            headers: Extra request headers.

        Returns:
            The status code (None if the connection failed), the reply or error text, and the final address
            or the redirect location.
        """
        class Stay(urllib.request.HTTPRedirectHandler):
            """A redirect handler that never follows a redirect."""

            def redirect_request(self, *_: object) -> None:
                """Refuse to follow the redirect, so the reply itself is returned.

                Args:
                    *_: The arguments urllib passes, which are ignored.
                """
                return None
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=self.trust),
            urllib.request.HTTPCookieProcessor(self.jar), *([] if follow else [Stay]))
        try:
            with opener.open(urllib.request.Request(address, method=method, headers=headers or {}), timeout=10) as reply:
                return reply.status, reply.read().decode("utf-8", "replace"), reply.url
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8", "replace"), error.headers.get("Location") or error.url
        except (OSError, http.client.HTTPException) as error:
            return None, str(error), address


def sockets(groups: list[int]) -> tuple[set[str], set[str]]:
    """Return (addresses the Guard listens on, outside addresses it is connected to).

    Args:
        groups: Process IDs of programs whose process group is checked. Each one's group is looked up with pgrep.

    Returns:
        Two sets: the addresses the programs listen on, and the non-local addresses they connect to.
    """
    pids = [pid for group in groups for pid in subprocess.run(["pgrep", "-g", str(group)], capture_output=True, text=True).stdout.split()]
    out = subprocess.run(["lsof", "-nP", "-a", "-p", ",".join(pids) or "0", "-i", "-Fn"], capture_output=True, text=True).stdout
    names = re.findall(r"^n(\S+)", out, re.M)
    remote = {name.split("->")[1] for name in names if "->" in name}
    return {n for n in names if "->" not in n}, {r for r in remote if not r.startswith(("127.0.0.1:", "[::1]:"))}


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


def not_ready() -> str | None:
    """Return why the Guard can't run here, or None if it can.

    Returns:
        A sentence saying what is missing, or None if Nginx is new enough and oauth2-proxy is downloaded.
    """
    found = find_nginx()
    if not found:
        return "Nginx isn't installed. Ask your assistant before installing it."
    if found[1] < NGINX_MIN:
        return f"Nginx {'.'.join(map(str, found[1]))} has known flaws. {'.'.join(map(str, NGINX_MIN))} or later is needed."
    if not verified():
        return "oauth2-proxy isn't downloaded. Run: python3 scripts/test_guard.py download"
    return None


def unpack(folder: Path) -> None:
    """Put oauth2-proxy and a new cookie secret in the folder.

    Args:
        folder: The test folder to fill.
    """
    with tarfile.open(ARCHIVE) as archive:
        member = next(m for m in archive if m.isreg() and Path(m.name).name == "oauth2-proxy")
        (folder / "oauth2-proxy").write_bytes(archive.extractfile(member).read())
    (folder / "oauth2-proxy").chmod(0o700)
    (folder / "cookie-secret").write_bytes(secrets.token_bytes(32))


def nginx_command(folder: Path) -> list[str]:
    """Return the command that starts Nginx with the test's settings.

    Args:
        folder: The test folder that holds nginx.conf.

    Returns:
        The command as a list of arguments, ready for subprocess.
    """
    return [find_nginx()[0], "-e", "stderr", "-p", str(folder), "-c", str(folder / "nginx.conf")]


def start(name: str, command: list[str], folder: Path) -> subprocess.Popen:
    """Start one program with no personal settings, logging to NAME.log in the folder.

    Args:
        name: The program's name, used for its log file.
        command: The command and its arguments.
        folder: The test folder. It is also the program's working folder and HOME.

    Returns:
        The running process. It is started in its own session, so the test can stop it and its children together.
    """
    with open(folder / f"{name}.log", "wb") as log:
        return subprocess.Popen(command, stdout=log, stderr=log, cwd=folder, start_new_session=True,
                                env={"PATH": "/usr/bin:/bin", "HOME": str(folder), "TMPDIR": str(folder)})


def last_messages(name: str, folder: Path) -> str:
    """Return the last six lines of a program's log, for error messages.

    Args:
        name: The program's name, which is also its log file's name.
        folder: The test folder that holds the log.

    Returns:
        The text of those lines, cut to 2000 characters.
    """
    return "\n".join((folder / f"{name}.log").read_text(errors="replace").splitlines()[-6:])[:2000]


# Holds everything one run starts, so close() can always stop it, whatever went wrong.
class Guard:
    """The Guard under test, with its made-up sign-in service, its made-up gateway and a watch on outside contact."""

    # The servers and settings are made here, but Nginx and oauth2-proxy start only in open().
    def __init__(self, folder: Path) -> None:
        """Prepare the keys, the settings and the made-up servers in the folder.

        Args:
            folder: An empty temporary folder. The caller removes it.
        """
        self.folder, self.running, self.outside, self.done = folder, {}, set(), threading.Event()
        unpack(folder)
        (folder / "client-secret").write_text(secrets.token_urlsafe(24))
        self.signin, self.gateway = signin, gateway = serve(SignIn), serve(Gateway)
        signin.modulus, signin.key_file, signin.nonce = make_keys(folder), str(folder / "right.pem"), None
        signin.base, signin.person, gateway.hits = f"http://127.0.0.1:{signin.server_port}", ("nobody", []), 0
        self.port, self.checker = free_port(), free_port()
        (folder / "nginx.conf").write_text(nginx_settings(folder, self.port, self.checker, gateway.server_port))
        self.page = f"https://{SITE}:{self.port}/"
        self.commands = {"checker": [str(folder / "oauth2-proxy"), *checker_arguments(folder, self.port, self.checker, signin.base)],
                         "nginx": nginx_command(folder)}
        self.watcher = threading.Thread(target=self.watch, daemon=True)

    def open(self) -> bool:
        """Start oauth2-proxy, then Nginx, and wait for each.

        Returns:
            True when both answer. False when one didn't start, after printing its last messages.
        """
        for name, where in (("checker", self.checker), ("nginx", self.port)):
            self.running[name] = start(name, self.commands[name], self.folder)
            if name == "checker":
                self.watcher.start()
            if not wait_for(where, self.running[name]):
                print(f"Not tested: {name} didn't start. Its last messages:")
                print(last_messages(name, self.folder))
                return False
        return True

    def watch(self) -> None:
        """Record every outside address the programs connect to, until the test ends."""
        while not self.done.wait(0.3):
            self.outside.update(sockets([p.pid for p in list(self.running.values())])[1])

    def stop(self, name: str) -> None:
        """Kill one running program and its children, then wait for it to end.

        Args:
            name: "checker" or "nginx".
        """
        process = self.running.pop(name)
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()

    # The cookie holds the whole session, so one session can't be ended alone. With one owner, ending all of them is enough.
    def end_sessions(self) -> bool:
        """End every session at once: change the cookie secret, then restart oauth2-proxy.

        Returns:
            True when oauth2-proxy answers again. Until then nobody gets in.
        """
        self.stop("checker")
        (self.folder / "cookie-secret").write_bytes(secrets.token_bytes(32))
        self.running["checker"] = start("checker", self.commands["checker"], self.folder)
        return wait_for(self.checker, self.running["checker"])

    def close(self) -> None:
        """Stop everything this run started. Safe to call when some of it has already stopped."""
        self.done.set()
        for name in list(self.running):
            self.stop(name)
        for server in (self.signin, self.gateway):
            server.shutdown()
            server.server_close()


def check_owner(guard: Guard, report: Report) -> Browser:
    """Check that nobody gets in without signing in, and that the owner does.

    Args:
        guard: The running Guard.
        report: Where the results go.

    Returns:
        The owner's browser, still signed in.
    """
    status, _, where = Browser(guard.folder).get(guard.page, follow=False)
    report.say(status == 302 and "/oauth2/start" in where, "without a sign-in, it sends you to sign in")
    guard.signin.person = ("owner", [ROLE])
    owner = Browser(guard.folder)
    status, text, _ = owner.get(guard.page)
    report.say(status == 200 and text == "MADE-UP GATEWAY" and guard.gateway.hits == 1, f"the owner gets in (answer {status})")
    return owner


# From here on the gateway must stay at one hit, the owner's own. Any second hit means someone got through.
def check_sign_ins(guard: Guard, report: Report) -> None:
    """Check that the wrong people, a forged token and a reused token are all refused.

    Args:
        guard: The running Guard, after the owner's one visit.
        report: Where the results go.
    """
    signin, gateway = guard.signin, guard.gateway
    for label, person in (("someone without a role", ("stranger", [])), ("someone with another role", ("helper", ["Agent.Reader"])),
                          ("a role that only looks similar", ("mimic", ["Agent.Owner2", "agent.owner"]))):
        signin.person = person
        status, _, _ = Browser(guard.folder).get(guard.page)
        report.say(status == 403 and gateway.hits == 1, f"{label} is refused (answer {status})")
    signin.person, signin.key_file = ("owner", [ROLE]), str(guard.folder / "wrong.pem")
    status, _, _ = Browser(guard.folder).get(guard.page)
    report.say(status not in (200, None) and gateway.hits == 1, f"a forged sign-in is refused (answer {status})")
    signin.key_file, signin.replay = str(guard.folder / "right.pem"), True
    status, _, _ = Browser(guard.folder).get(guard.page)
    report.say(status not in (200, None) and gateway.hits == 1, f"a genuine sign-in token from another visit is refused (answer {status})")
    signin.replay = False


# Tricks from published sign-in bypasses. None may reach the gateway. No answer at all is not a pass.
def check_tricks(guard: Guard, owner: Browser, report: Report) -> None:
    """Check that known ways to skip the sign-in don't work, and nor does a changed session cookie.

    Args:
        guard: The running Guard, after the owner's one visit.
        owner: The owner's signed-in browser, whose cookies are copied and changed.
        report: Where the results go.
    """
    tricks = [("GET", path, {}) for path in ("oauth2/auth", "oauth2/../", "oauth2/start/../../", "oauth2/callback%2f..%2f..", "ping", "ready",
                                             "robots.txt", "%6fauth2/auth", "x%23/oauth2/start", "x?/oauth2/start")]
    tricks += [(method, "", {}) for method in ("POST", "PUT", "OPTIONS")]
    tricks += [("GET", "", headers) for headers in (
        {"X-Forwarded-Uri": "/oauth2/start"}, {"X-Original-Url": "/oauth2/start"}, {"X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1"},
        {"X-Auth-Request-User": "owner", "X-Forwarded-User": "owner", "X-Forwarded-Groups": ROLE}, {"User-Agent": "GoogleHC/1.0"},
        {"User-Agent": "kube-probe/1.0"}, {"Authorization": "Bearer made-up"}, {"Cookie": "__Host-_oauth2_proxy=made-up"})]
    answers = [Browser(guard.folder).get(guard.page + path, follow=False, method=method, headers=headers)[0] for method, path, headers in tricks]
    report.say(guard.gateway.hits == 1 and None not in answers, f"{len(tricks)} known tricks for skipping the sign-in don't work")

    stranger = Browser(guard.folder)
    for cookie in owner.jar:
        changed = copy.copy(cookie)
        changed.value = cookie.value[:9] + ("A" if cookie.value[9] != "A" else "B") + cookie.value[10:]
        stranger.jar.set_cookie(changed)
    status, _, _ = stranger.get(guard.page, follow=False)
    report.say(status == 302 and guard.gateway.hits == 1, "a changed session cookie is refused")


# The owner is signed in here, so only the Guard's own rules can refuse these.
def check_requests(guard: Guard, owner: Browser, report: Report) -> None:
    """Check that other websites can't use the owner's session, and what the gateway is told.

    Args:
        guard: The running Guard.
        owner: The owner's signed-in browser.
        report: Where the results go.
    """
    gateway, site, before = guard.gateway, guard.page.rstrip("/"), guard.gateway.hits
    others = [("POST", {"Origin": "https://evil.example"}), ("GET", {"Origin": "https://evil.example"}), ("POST", {"Origin": "null"}),
              ("POST", {"Origin": site + ".evil.example"}), ("POST", {"Origin": site.replace(".", "x", 1)}), ("POST", {}),
              ("GET", {"Sec-Fetch-Site": "cross-site"}),
              ("GET", {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"}),
              ("GET", {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe"})]
    answers = {owner.get(guard.page, method=method, headers=headers)[0] for method, headers in others}
    opening = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    answers.add(owner.get(site + "/oauth2/sign_out", follow=False, headers=opening)[0])
    report.say(answers == {403} and gateway.hits == before, "another website can't use the owner's session")
    # What Chrome sends after a password is typed on Microsoft's page. Refusing it locked the owner out after a good sign-in.
    status, _, _ = owner.get(guard.page, headers=opening)
    report.say(status == 200 and gateway.hits == before + 1, f"coming back from the sign-in page works (answer {status})")
    gateway.hits = before
    made_up = {"X-Forwarded-User": "someone-else", "X-Forwarded-Groups": "Admin", "X-Forwarded-Email": "a@example.com",
               "X-Auth-Request-User": "someone-else", "Authorization": "Bearer made-up", "X-Anything-Else": "made-up"}
    status, _, _ = owner.get(guard.page, method="POST", headers={"Origin": site, **made_up})
    report.say(status == 200 and gateway.hits == before + 1, f"the Guard's own page still works (answer {status})")
    leaked = sorted(gateway.seen.keys() & {"cookie", *(name.lower() for name in made_up)})
    report.say(status == 200 and not leaked, "the gateway never sees the session cookie or a made-up identity" + (f": {leaked}" if leaked else ""))
    gateway.hits = before  # the owner's own visit, which the later checks don't count


# A copied cookie outlives a sign-out, because oauth2-proxy keeps no list of sessions. That is why end_sessions() exists.
def check_sessions(guard: Guard, owner: Browser, report: Report) -> None:
    """Check that signing out works, and that ending all sessions shuts out a copied cookie.

    Args:
        guard: The running Guard.
        owner: The owner's signed-in browser. It is signed in again at the end.
        report: Where the results go.
    """
    before, thief = guard.gateway.hits, Browser(guard.folder)
    for cookie in owner.jar:
        thief.jar.set_cookie(copy.copy(cookie))
    worked = thief.get(guard.page, follow=False)[0] == 200
    owner.get(guard.page + "oauth2/sign_out", follow=False)
    status, _, _ = owner.get(guard.page, follow=False)
    report.say(status == 302, f"signing out signs that browser out (answer {status})")
    back = guard.end_sessions()
    status, _, _ = thief.get(guard.page, follow=False)
    report.say(worked and back and status == 302 and guard.gateway.hits == before + 1, f"ending all sessions shuts out a copied cookie (answer {status})")
    status, _, _ = owner.get(guard.page)
    report.say(status == 200, f"the owner can sign in again afterwards (answer {status})")
    guard.gateway.hits = before


# This stops both programs, so it must run last. A Guard that breaks must shut everyone out, the owner included.
def check_when_stopped(guard: Guard, owner: Browser, report: Report) -> None:
    """Check where the Guard listens, that it fails closed, and that it contacted nothing outside.

    Args:
        guard: The running Guard. Both of its programs are stopped here.
        owner: The owner's signed-in browser.
        report: Where the results go.
    """
    listening, _ = sockets([p.pid for p in guard.running.values()])
    report.say(bool(listening) and all(w.startswith("127.0.0.1:") for w in listening), "it listens only on this Mac")
    guard.stop("checker")
    status, _, _ = owner.get(guard.page, follow=False)
    report.say(status == 500 and guard.gateway.hits == 1, f"if the sign-in checker stops, even the owner is refused (answer {status})")
    guard.stop("nginx")
    report.say(owner.get(guard.page)[0] is None and guard.gateway.hits == 1, "if Nginx stops, nobody gets through")
    guard.done.set()
    guard.watcher.join()
    outside = guard.outside
    report.say(not outside, "it contacted nothing outside this Mac" if not outside else f"it contacted: {', '.join(sorted(outside))}")


# Runs the checks in order. If the owner can't get in, the later checks would prove little, so the test stops there.
def test() -> int:
    """Start the Guard, run each check in order, and print one line per check.

    Returns:
        0 if every check passed, 1 if any check failed, or 3 if the test could not run.
    """
    problem = not_ready()
    if problem:
        print(f"Not tested: {problem}")
        return 3
    report = Report()
    with tempfile.TemporaryDirectory() as temp:
        guard = Guard(Path(temp))
        try:
            if not guard.open():
                return 3
            owner = check_owner(guard, report)
            if report.problems:
                print("The other checks would prove little until this works, so they were skipped.")
                return 1
            check_sign_ins(guard, report)
            check_tricks(guard, owner, report)
            check_requests(guard, owner, report)
            check_sessions(guard, owner, report)
            check_when_stopped(guard, owner, report)
        finally:
            guard.close()
    return report.exit_code()


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["download"]):
        sys.exit(__doc__.split("\n\nPurpose:")[0])
    sys.exit(download() if sys.argv[1:] else test())
