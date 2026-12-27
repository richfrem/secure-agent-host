# Options for each outside product

Made by `explain.py --write` from `assets/services.json`. Facts checked 2026-12-24. Don't edit it by hand.

Read this before choosing. The first option in each table is the one this design uses.

## OpenShell

The locked room. It keeps the agent away from the Mac, controls its only way out and holds the keys.

| Option | Cost | For | Against |
| :--- | :--- | :--- | :--- |
| **OpenShell** (in use) | Free and open source (Apache 2.0). | Separate kernel for each agent. Network rules, key hiding and logs are built in, outside the agent's reach | Very new, since February 2026. The Mac version has two critical flaws for now, so it is for rehearsal only |
| A Linux VM with Lima | Free and open source (Apache 2.0). | Older and simpler, since 2021. Also gives the agent its own kernel | You build the network rules, key hiding and logs yourself. More of your own code to get wrong |
| Containers with Podman | Free and open source (Apache 2.0). | Widely used and well documented. Light and fast | All containers share one kernel, so one flaw can let the agent out. You build the network rules and key hiding yourself |

Security reports: <https://github.com/ai-openshell/openshell/security/advisories>

## Qwen3 0.6B (tiny model)

A stand-in for the real model, so the plumbing can be tested free of charge.

| Option | Cost | For | Against |
| :--- | :--- | :--- | :--- |
| **Qwen3 0.6B** (in use) | Free, open model. | Tiny, so it runs beside everything else on a small Mac. Works offline | Poor answers. It's only a stand-in |
| Another small model | Usually free. Check its licence. | You can pick a maker you prefer | The test and its checksum would have to be changed |

Security reports: <https://huggingface.co/Qwen/Qwen3-0.6B-GGUF>

## Microsoft Entra ID

The ID check. It proves who you are, asks for MFA and says whether you have the Agent.Owner role.

| Option | Cost | For | Against |
| :--- | :--- | :--- | :--- |
| **Microsoft Entra ID** (in use) | Free level is enough for the test. Requiring a passkey every time needs a paid licence. | Nothing to run yourself. Roles, MFA and passkeys built in. Large company with outside audits | Many settings, and easy to get lost in. Microsoft sees each sign-in. Not open source |
| Pocket ID or Keycloak, run yourself | Free and open source. | No outside company sees your sign-ins. Full control | You must run, protect and update it. A mistake can lock you out or let others in. Keycloak had a critical account takeover flaw in November 2026 |

Security reports: <https://learn.microsoft.com/compliance/regulatory/offering-soc-2>, <https://msrc.microsoft.com/update-guide>

## Tailscale

The private road to your Mac. It lets your phone reach the Guard without opening a port on your router. It checks the device, not the person.

| Option | Cost | For | Against |
| :--- | :--- | :--- | :--- |
| **Tailscale** (in use) | Free for personal use. The core program is open source; the central server isn't. | Easiest to set up, on Mac and iPhone. No open router port. Device approval and access rules are built in | You trust the company's closed server. It sees device names and connection times |
| Plain WireGuard | Free and open source. | No company to trust. Small, well-studied program | Needs an open port on your router, which this design forbids. You manage every key and device by hand |
| Headscale | Free and open source. | You run the central server, so no company controls it. Works with Tailscale's own apps | You must run and protect a server that is always reachable. Run by volunteers, and doesn't have every Tailscale feature |
| No remote access | Free. | Nothing to attack from outside. Nothing to maintain | You can use the agent only while at the Mac |

Security reports: <https://tailscale.com/security-bulletins>, <https://www.pk-sharma.com/briefing/tailworm-tailscale-headscale-11-claimed-flaws-no-cve-no-fixed-release-18-code-changes-merged>

## Nginx + oauth2-proxy

The Guard. Tailscale checks the device, and this checks that the person is you and has the owner role. Nginx lets nobody through until oauth2-proxy says yes.

| Option | Cost | For | Against |
| :--- | :--- | :--- | :--- |
| **Nginx + oauth2-proxy** (in use) | Both free and open source (BSD and MIT). Nginx also has a paid edition. | Nginx has a long history, very wide use and a large company behind it (F5). Lots of guides and people who know it. Needs only one web name, which is what Tailscale gives a Mac | Two programs to install, connect and keep updated. A missed line can leave a page open with no sign-in. oauth2-proxy had 4 critical sign-in bypass advisories in 2026, mostly in optional settings. Nginx listed 43 security fixes in 2026, so it needs frequent updates. The role check works by treating roles as groups, which its Entra guide doesn't describe. The test must prove it |
| Pomerium | Free and open source (Apache 2.0). Paid editions exist but aren't needed. | One program does sign-in, role check and front door. Made for this job: refuses everyone unless a rule lets them in. Has a Mac build. Fewer recent serious flaws: 2 high-severity advisories in 2026, both fixed | Small company, since 2019, with less history. Fewer users and less industry support, so fewer people to ask. No published independent code audit found. Normally needs two web names, and Tailscale gives a Mac one |

Security reports: <https://github.com/oauth2-proxy/oauth2-proxy/security/advisories>, <https://nginx.org/en/security_advisories.html>
