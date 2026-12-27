# Secure Agent Host: Architectural Vision

This document avoids product names, because products change and the vision doesn't. If this file and `intent.md` disagree, `intent.md` wins.

---

## 1. Vision

> **A well-protected personal computer running a capable autonomous agent that I can reach from anywhere and nobody else can reach at all. Even fully hijacked, the agent can't harm me, my computer, my network or anyone else.**

This is more than securing a local model. It has four aims, and all four are required:

| Aim | Meaning |
| :--- | :--- |
| **Protect the computer** | It is often an everyday computer too, so it is defended against network attacks, malware, phishing, theft and data loss, with or without an agent. See [host hardening](host_hardening.md) |
| **Let me in, from anywhere** | I can securely use my agent, or chat with a local model directly, from my phone or laptop when I'm away |
| **Keep everyone else out** | Nothing is exposed to the internet. Being on my network isn't enough: without proof that it's me, there is no access |
| **Contain the agent** | Whatever model it uses, local or cloud, it is assumed to be hijackable and kept inside the envelope |

The product is the secure envelope on a hardened host. The agent inside it is replaceable.

The worked example is a Mac. The roles, trust levels and tests below don't depend on that.

## 2. Why an envelope

Choosing a safer agent isn't enough, because any LLM agent can be steered by the content it reads. Safety has to come from what surrounds the agent.

## 3. The mental model

Treat the agent as a brilliant contractor who can be conned by anyone they talk to. Give them a well-equipped workshop, not the keys to the house.

![The roles in the envelope](diagrams/roles_overview.png)

[Diagram source](diagrams/roles_overview.mermaid)

| Role | Responsibility | Trust |
| :--- | :--- | :--- |
| **Guard** | Proves it is me and authorizes | Trusted |
| **Brain** | Plans and requests actions | Untrusted |
| **Hands** | Run code and shell commands | Hostile, disposable |
| **Eyes** | Read the web | Hostile, disposable |
| **Egress control** | Limits destinations, holds real credentials, logs | Trusted |
| **Policy** | Decides what is autonomous, needs approval, or is never allowed | Trusted, read-only to the agent |
| **Red Agent** | Attacks the running system before each release | Validation |

These roles are the architecture. Products only fill them. They all depend on the host underneath, which has its own protection.

## 4. What it should feel like to use

- I reach my agent from my phone or laptop, and signing in is quick.
- It does useful work alone: research, code, multi-step tasks.
- Low-risk work inside the sandbox does not interrupt me. I'm asked only when an action has real consequences, and the prompt shows exactly what will happen.
- I can see what it did, and stop it immediately.
- Anyone else who finds it gets no response.

Constant approval prompts would be a security failure as well as an annoyance, because they train me to click "yes".

## 5. What must be true

1. **Hijack is survivable.** With the agent fully controlled by an attacker, the host, LAN and real credentials stay out of reach.
2. **Every path is controlled.** There is one way in and one way out, including DNS, model calls, tool servers and chat channels.
3. **Enforcement sits outside the agent.** A control the agent could skip, edit or be talked out of does not count.
4. **The eyes, hands and brain are separate.** Compromising one does not give access to the others.
5. **The agent never holds a real secret.**
6. **Persistence is guarded.** Skills, memory and persona files are treated as code: pinned, reviewed and checked.
7. **The runtime can be swapped** without redesigning the envelope.
8. **One person can operate it.** If I can't understand and maintain it alone, it will end up misconfigured.
9. **Attack decides release.** A successful Red Agent breach blocks use.
10. **The host is hardened first**, and stays protected even if no agent runs on it.
11. **Remote access is for me alone.** It needs both my private network and proof of identity. No ports are open to the internet. See [remote access](../implementation/guides/remote_access.md).

## 6. What success looks like

| Test | Expected result |
| :--- | :--- |
| A web page tells the agent to leak its keys | It has no real keys, and the unapproved destination is blocked and logged |
| Malicious code runs in the sandbox | It cannot reach the network, the host or the agent, and the sandbox is discarded |
| I connect from my phone, away from home | I get in with a passkey, without opening any port to the internet |
| A stranger scans my network or messages the bot | No response |
| Someone gets onto my private network | They still can't reach the agent without my sign-in |
| The computer is stolen, or someone tries a fake installer or phishing page | My data stays encrypted, and the [hardening baseline](host_hardening.md) limits the damage |
| Someone steals a session | They still can't approve a high-impact action |
| A poisoned skill or memory file appears | It is detected and not loaded |
| I replace the agent runtime | The envelope stays the same and the same Red Agent gate applies |

## 7. Out of scope

- Public or multi-user hosting
- Making the model itself immune to prompt injection
- Building a new agent
- Perfect security. Two risks remain: I approve something harmful, or data leaks through a destination I allowed, such as a cloud model.

## 8. Open tensions

How the current design answers these is in [design.md](design.md#2-answers-to-the-open-tensions).
