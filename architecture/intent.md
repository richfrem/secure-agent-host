# Secure Agent Host: Architectural Intent

**Purpose of this document**: to record *why* the architecture exists, what it hosts, what it protects and from whom. Every component and every future change (including the Dec 2026 refactor) must be judged against this intent. A component may be replaced only by something that serves the same intent better. It may never be dropped because it "seems unnecessary".

---

## 1. Why this exists

Autonomous agents are genuinely useful. They write and run code, browse, use tools and act for you. But **the agent itself cannot be made trustworthy**:

- An LLM follows whatever instructions end up in its context: yours, a web page's, a chat message's, a skill's or a memory file's. That can't be patched out of the model.
- The upstream defaults are unsafe: root user, open network, local browser, gateway exposed.
- 2026 proved it in practice: internet-exposed OpenClaw gateways, gateway-token theft leading to RCE even on localhost (CVE-2026-25253), sandbox escapes (CVE-2026-24763), prompt injection via web content (CVE-2026-22708), and malicious marketplace skills.

**Core assumption: the agent will eventually be compromised, and attackers will actively try to take it over.** The architecture makes sure that neither event harms the owner, the host, the network or anyone else, while the agent stays fully capable for its owner.

**Goal**: run a powerful autonomous agent on my own hardware, reachable by me and only me, without trusting the agent, its upstream code, anything it reads, or anyone who finds it. Do it to an enterprise / government-grade standard (zero trust, default deny, audited, proven by attack).

---

## 2. What it hosts

| Component | Role | Trust level |
| :--- | :--- | :--- |
| **Agent** (any runtime, replaceable) | The brain: plans, calls models, uses tools | **Untrusted.** Wrapped, never trusted. |
| **Scout** (browser) | The eyes: touches hostile web content | **Hostile.** Isolated and disposable. |
| **Exec sandbox** | Where code and shell commands run | **Hostile.** Isolated and disposable. |
| **Guard** (identity-aware reverse proxy) | The only way in: authenticates, authorizes, logs | Trusted control point |
| **Egress control** (proxy + DNS filter) | The only way out: allowlists destinations, logs everything | Trusted control point |
| **Local model** (on the host) | Answers the agent privately. A cloud model is optional | Protected asset, reached only through a controlled path |
| **Identity provider** | Proves *who* is asking, with strong MFA | External trust anchor |
| **Policy & approvals config** | What the agent may do autonomously, with approval, or never | Read-only to the agent |
| **Red Agent** | Attacks the running stack to prove the defenses | Validation tool |

Host: a personal computer the owner controls. The worked example is a Mac with Apple silicon, but the intent doesn't depend on it. The isolation technology is a design choice, see [design.md](design.md).

---

## 3. What it protects

| Asset | Why it matters |
| :--- | :--- |
| **The host computer**: files, SSH keys, saved passwords, browser profiles | A takeover means my identity and everything I can access are compromised |
| **Credentials**: LLM API keys, bot tokens, repo access | Direct monetary loss and impersonation; the main target of exfiltration |
| **Workspace data**: source code, documents | Confidentiality and integrity of my work |
| **My home / work network**: router, NAS, other devices, VPN-reachable systems | The agent machine must not become a launch point into everything else |
| **Other local services**: databases, container socket, dev servers, local LLM | Localhost is not a trust boundary |
| **The agent itself**: its control channel, memory, persona, skills | A hijacked agent is a free, credentialed, autonomous foothold for an attacker |
| **Third parties** | My agent must not be used to attack, spam or scan others |

**The host is protected in its own right.** It is often also the owner's everyday computer, so it needs defending against ordinary threats such as malware, phishing, theft and network attacks, whether or not an agent is running. See [host hardening](host_hardening.md).

---

## 4. Who it protects against: the three directions

![The three attack directions](diagrams/attack_directions.png)

[Diagram source](diagrams/attack_directions.mermaid)

1. **Outside → in (takeover).** Bad actors try to find, take over or drive my agent and its machine: internet scanning, gateway exploits, stolen tokens, strangers messaging the bot. *Answer*: the agent is invisible (no published ports). There is one way in, through the Guard, with identity and MFA. Chat bots answer only my ID. The host is hardened first.
2. **Inside → out (hijacked agent).** Injected instructions make the agent leak data or call attacker infrastructure. *Answer*: there is one way out, through the egress control, to exact allowlisted destinations, with DNS filtered so it can't tunnel and every attempt logged. An allowed service that can fetch web addresses, such as a model provider, counts as a way out too. Secrets are kept out of the agent's reach.
3. **Inside → sideways (lateral movement).** A compromised part moves to another part, the host, local services or my network. *Answer*: networks are split by purpose. Scout can't initiate to the agent. There's no container socket, a non-root user, read-only filesystems, syscall/capability limits, and no route to the LAN.

---

## 5. Owner-only access (a requirement in its own right)

**I must be able to reach and command my bot from where I choose. Nobody else can, and the default answer to anyone else is silence.**

- **Identity, not just network.** The Guard is an identity-aware proxy: OIDC against an identity provider, authorized to *my* account/role only, with strong MFA (passkeys / WebAuthn).
- **Network as the outer layer.** A private tunnel (e.g. Tailscale/WireGuard, or SSH) keeps the Guard off the public internet. Being on the network never equals being authorized.
- **Approvals require an authenticated human.** Dangerous actions are approved only at the host, so a stolen session or a stranger can't approve anything ([0005](decisions/0005-approvals-at-the-host.md)).
- **Chat channels** (Telegram/Discord/etc.) can't do OIDC. They answer only my numeric user ID, ignore groups and strangers, and can't approve anything: sensitive actions wait for me at the host.

---

## 6. Principles and change rules

These now live in [principles.md](principles.md).
