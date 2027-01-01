# 0012: Four separate local service accounts on the host

**Status**: Chosen by the owner · **Date**: 2026-12-26 (expanded 2026-12-27) · **Adds to**: [0005](0005-approvals-at-the-host.md), [0006](0006-model-relay.md), [0011](0011-two-ways-to-the-model.md), [0016](0016-controlled-read-only-web-gateway.md), [0017](0017-controlled-web-search-parallel-keyless.md)

## 1. Context & Architectural Rationale

The host runs four distinct trust roles on one computer: authenticated ingress (Guard), policy/relay mediation (request checker, model relay, controlled web gateway), local model inference, and sandbox orchestration (`openshelld` + Podman/MicroVM running untrusted Hermes).

Running all of these under the owner's personal macOS account is **unacceptable** for the intended security architecture:
- **Blast radius:** Any sandbox escape, container flaw, or bug in `openshelld`, Nginx, or the model server immediately inherits full read/write access to the owner's personal files, Keychain items, SSH keys, browser profiles, and credentials.
- **Credential colocation:** A single account lets any compromised process read the model server's real key, Microsoft Entra client secrets, `oauth2-proxy` cookie secrets, and OpenShell state in one step.
- **Defence in depth independent of AI behaviour:** Prompt framing and agent policies cannot be trusted to hold under prompt injection or runtime compromise. OS-level UID separation enforces filesystem and process-signal isolation even if the agent or a gateway component is fully compromised.
- **Separation of concerns & least privilege:** Each service receives only the executables, files, and secrets required for its exact role — nothing more.

## 2. Decision & Account Responsibilities

Create **four dedicated, standard (non-admin) local macOS service accounts**, separate from the owner's personal account and from any macOS administrator account. Each account owns a `0700` home directory and `0600` secret files.

| Account | Zone | Responsibility | Permitted Executables | Credentials Held (`0600`) | Filesystem Access (`0700` state) | Network Interfaces (`127.0.0.1` only) | Privileges & Containment Boundary |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`agentguard`** | Zone 2: Management | Nginx, `oauth2-proxy`, Microsoft Entra authentication, protected ingress | `/opt/homebrew/bin/nginx`, pinned `oauth2-proxy 7.15.6`, `root:wheel` launcher `launch_guard_oauth2.py` | `guard.json`, `guard-client-secret`, `cookie.secret`, `site.key` | `/Users/agentguard/Library/Application Support/secure-agent-host/` | Listens `127.0.0.1:9443` (TLS) & `127.0.0.1:4180`; outbound to `login.microsoftonline.com` & `127.0.0.1:18771` | Non-admin; compromise exposes Entra app secret & Guard cookies, **not** owner files, model weights, model key, or sandbox data |
| **`agentrelay`** | Zone 2: Management | Request checker, model relay, controlled Parallel web search & `web_fetch` gateway | `python3 -I`, `root:wheel` scripts `request_checker.py`, `model_relay.py`, `web_gateway.py`, `launch_relay.py`, `launch_web_gateway.py` | `backend-api.key` (real model key), `relay-pass.key`, `web-pass.key` | `/Users/agentrelay/Library/Application Support/secure-agent-host/` | Listens `127.0.0.1:18085` & `127.0.0.1:18086`; outbound to `127.0.0.1:18001`, `mcp.parallel.ai:443`, public HTTPS `443` | Non-admin; compromise exposes model key & gateway passes, **not** owner files, Entra secrets, or `openshelld` control |
| **`agentmodel`** | Zone 1: Restricted | Protected local model inference | `/opt/homebrew/bin/llama-server` (dev/Linux) or `splash` (M3+) | `backend-api.key` (via `--api-key-file`, never CLI argv) | `/Users/agentmodel/Library/Application Support/secure-agent-host/` (model GGUF `0400`, log) | Listens `127.0.0.1:18001` only (`--offline`, `--no-webui`, zero outbound network) | Non-admin; compromise exposes model weights & inference key, **not** owner files, Entra secrets, or internet egress |
| **`agenthost`** | Zone 2/3: Sandbox Host | `openshelld` gateway, OpenShell supervisor, Podman VM & Hermes sandbox | `root:wheel` `openshelld`, Podman (`vfkit`/`gvproxy`), Hermes container | Disposable `relay-pass.key`, `web-pass.key` only (**never** `backend-api.key` or Entra secrets) | `/Users/agenthost/Library/Application Support/secure-agent-host/` (XDG dirs, Podman state) | Listens `127.0.0.1:18771`; sandbox egress restricted by supervisor to `18085` & `18086` only | Non-admin; compromise of sandbox or `openshelld` **cannot** read owner files, `backend-api.key`, model weights, or Entra secrets |

The rehearsal account `agenttest` is never used for the real host.

## 3. Identity & Authorization Lifecycle

These four accounts are **dedicated local OS service accounts** — conceptually analogous in lifecycle to **Azure user-assigned managed identities** (explicitly created, bound to specific workloads by an administrator, and used without human interactive sign-in), except enforced locally by **macOS (`launchd` + BSD UID/GID permissions)** rather than Microsoft Entra.

They are **strictly distinct from Microsoft Entra identities**:
- **Microsoft Entra ID + Passkey MFA** authenticates the **human owner** at the Guard (`agentguard`, port `9443`) for application access (`Agent.Owner` role).
- **macOS `launchd` + local UIDs** authorize **host OS processes** (`agentmodel`, `agentrelay`, `agentguard`, `agenthost`) to access only their own files and run under least privilege.

### Lifecycle with Code References

1. **Account provisioning (one-time admin action):** [agent_accounts.py](../../plugins/secure-agent-host/.apm/skills/hardening-mac-hosts/scripts/agent_accounts.py) creates the four standard non-admin accounts via `sysadminctl -addUser`, enforces `0700` home directories, and verifies none belongs to the `admin` group (`dsmemberutil checkmembership`). Interactive login is unnecessary and discouraged (no password is shared with services; accounts are never added to `admin` or `sudoers`).
2. **Immutable binary & LaunchDaemon installation (one-time admin action):** [scripts/install_four_account_daemons.py](../../scripts/install_four_account_daemons.py) (`install_daemons()`) copies executable scripts to `/Library/Application Support/secure-agent-host/bin/` (`root:wheel`, `0755`), provisions per-account `0700` state directories and `0600` credentials (`_provision_account_dirs()`), and writes six `root:wheel` (`0644`) plists to `/Library/LaunchDaemons/com.secureagenthost.*.plist` (`build_plist()`, `Umask: 0077`, `RunAtLoad: true`).
3. **Automatic startup without passwords or passwordless `sudo`:** On boot or `launchctl bootstrap system <plist>`, macOS `launchd` (`PID 1`, running as `root`) reads the `root:wheel`-owned plist and drops privileges to the declared `UserName` before `exec`ing the service. No account password is stored, and **zero `sudoers` or passwordless `sudo` rules exist**.
4. **Why unprivileged processes cannot assume these identities:** Only `root` can call `setuid`/`setgid` or edit `/Library/LaunchDaemons/*.plist` and `/Library/Application Support/secure-agent-host/bin/*`. An unprivileged process in `agenthost` (or Hermes) cannot modify any plist, launcher, or another account's `0700` directory.
5. **Stopping, updating, removing, and emergency containment:**
   - Normal start/stop/uninstall: `sudo python3 scripts/install_four_account_daemons.py {start|stop|uninstall}` (`control_daemons()`).
   - Emergency containment: [scripts/stop_agent.py](../../scripts/stop_agent.py) natively scans `/Library/LaunchDaemons` for plists matching `UserName`, unloads them via `launchctl bootout`, disables cron jobs, kills all processes owned by that account, and watches 15s (75s with cron) for respawns.

## 4. Threat Model, Compromise-Impact Matrix & Explicit Limitations

| Compromised Account | Attacker Gains Access To | Remains Protected by OS Isolation |
| :--- | :--- | :--- |
| **`agenthost`** (Hermes / `openshelld`) | Sandbox workspace, Podman VM, `relay-pass.key`, `web-pass.key` | Owner's personal files, `backend-api.key`, model weights (`agentmodel`), Entra client secret & cookies (`agentguard`), `root`-owned plists & scripts |
| **`agentrelay`** (Relay / Web Gateway) | `backend-api.key`, `relay-pass.key`, `web-pass.key`, relay/gateway logs | Owner's personal files, Entra secrets (`agentguard`), Podman/sandbox state (`agenthost`), model weights (`agentmodel`), `root`-owned plists |
| **`agentguard`** (Nginx / `oauth2-proxy`) | Entra `guard-client-secret`, `cookie.secret`, TLS `site.key` | Owner's personal files, `backend-api.key`, model weights (`agentmodel`), sandbox files (`agenthost`), `root`-owned plists |
| **`agentmodel`** (`llama-server` / `splash`) | Model weights (`0400`), `backend-api.key`, inference logs | Owner's personal files, Entra secrets (`agentguard`), `openshelld`/sandbox (`agenthost`), internet access (`--offline`) |

### Explicit Limitations (What Four Accounts Do NOT Prevent)

- **Shared OS kernel & privilege escalation:** All four accounts share one macOS kernel; a kernel or local root privilege-escalation vulnerability bypasses UID separation.
- **Localhost (`127.0.0.1`) network lateral movement:** Every local account can connect to TCP sockets bound to `127.0.0.1`. Therefore, every service MUST still enforce authentication (`--api-key-file` on `18001`, bearer pass on `18085`/`18086`, Microsoft Entra MFA on `9443`).
- **Code execution within a compromised account:** UID isolation does not stop an attacker from running arbitrary code *as* the compromised account or abusing trusted APIs that account is authorized to call (e.g., `agenthost` calling `18085`/`18086` with its valid pass).
- **Stronger physical alternative:** Running on a dedicated Mac (or Linux KVM host for MicroVMs per [ADR 0014](0014-upstream-openshelld-podman-trial.md)) remains stronger than sharing an everyday personal Mac.

## 5. Architecture Diagrams

### A. Shared-Account (Dev Trial) vs. Four-Account Privilege Separation

```mermaid
flowchart LR
    subgraph SINGLE["Single Personal Account (Dev Trial Only)"]
      P1["Owner Account<br/>Personal files + SSH keys + Model + Relay + Guard + OpenShell"]
    end
    subgraph FOUR["Four-Account Isolation (ADR 0012 Target)"]
      OWN["Owner Account<br/>Personal files only"]
      AG["agentguard (506)<br/>Nginx + oauth2-proxy<br/>Entra secret"]
      AR["agentrelay (507)<br/>Relay + Web Gateway<br/>backend-api.key"]
      AM["agentmodel (508)<br/>llama-server / Splash<br/>Model GGUF"]
      AH["agenthost (505)<br/>openshelld + Podman<br/>Disposable passes only"]
    end
    SINGLE -.->|"ADR 0012 separation"| FOUR
```

### B. Administrator Authorization & `launchd` Service Startup

```mermaid
sequenceDiagram
    participant Admin as Owner (Admin, one-time sudo)
    participant FS as root:wheel /Library/LaunchDaemons & /bin
    participant LD as macOS launchd (PID 1, root)
    participant SVC as Service Processes (non-admin UIDs)

    Admin->>FS: sudo install_four_account_daemons.py install
    Note over FS: Plists (0644) & launchers (0755) owned root:wheel<br/>No sudoers / no passwordless sudo
    LD->>FS: Read root-owned plists on boot (RunAtLoad)
    LD->>SVC: Drop privileges to UserName (505–508) & exec
    Note over SVC: Unprivileged processes cannot edit plists<br/>or cross 0700 home directories
```

### C. Runtime Trust Boundaries, Credential Ownership & Permitted Communication

```mermaid
flowchart TB
    AG["agentguard (506)<br/>Holds: Entra secret, cookie.secret<br/>Ports: 9443, 4180"]
    AH["agenthost (505)<br/>Holds: relay-pass, web-pass ONLY<br/>Port: 18771 + Hermes sandbox"]
    AR["agentrelay (507)<br/>Holds: backend-api.key, passes<br/>Ports: 18085, 18086"]
    AM["agentmodel (508)<br/>Holds: GGUF (0400), backend-api.key<br/>Port: 18001 (--offline)"]

    AG -->|"Entra-verified HTTPS->HTTP"| AH
    AH -->|"Bearer relay-pass / web-pass"| AR
    AR -->|"Bearer backend-api.key"| AM
```

### D. Microsoft Entra Application Auth vs. Local OS Process Authorization

```mermaid
flowchart LR
    H["Human Owner<br/>(Browser / Phone)"] -->|"1. Passkey MFA + Agent.Owner role<br/>(Microsoft Entra ID)"| G["Guard (agentguard:9443)"]
    G -->|"2. Authenticated owner request"| OS["openshelld (agenthost:18771)"]
    LD["macOS launchd (PID 1)"] -.->|"Local OS UID/GID binding<br/>(No Entra, no sudoers)"| G
    LD -.->|"Local OS UID/GID binding"| OS
```

## 6. Implementation Assurance Matrix

| Control | Status | Evidence & Code Reference |
| :--- | :--- | :--- |
| Four non-admin macOS accounts (`agenthost`, `agentguard`, `agentrelay`, `agentmodel`, `0700` homes) | **`OWNER_VERIFIED`** | Created via [agent_accounts.py](../../plugins/secure-agent-host/.apm/skills/hardening-mac-hosts/scripts/agent_accounts.py); audited by `install_four_account_daemons.py status` (`accounts_ok: true`, UIDs `505`–`508`, `is_admin: false`, `home_mode: 0o700`) |
| Root-owned LaunchDaemon generator, umask `0077`, zero `sudoers`, fail-closed PID-owner audit | **`MOCK_ONLY` (Implemented)** | [install_four_account_daemons.py](../../scripts/install_four_account_daemons.py), [test_four_account_daemons.py](../../tests/test_four_account_daemons.py) (`2/2 OK`), `T34` in [owner_acceptance_test.py](../../scripts/owner_acceptance_test.py) |
| Live services running under all four accounts + cross-account denial verified live | **`BLOCKED` (Pending one-time `sudo` cutover)** | `install_four_account_daemons.py status` confirms `plists_ok: false`, `process_owners_ok: false` until owner executes `sudo python3 scripts/install_four_account_daemons.py install && sudo python3 scripts/install_four_account_daemons.py start` |
| Emergency containment (`stop_agent.py`) unloading LaunchDaemons & terminating account processes | **`PARTIALLY_VERIFIED`** | Root/admin refusal verified live (`T33` `PASS`); live four-account containment pending LaunchDaemon cutover |
