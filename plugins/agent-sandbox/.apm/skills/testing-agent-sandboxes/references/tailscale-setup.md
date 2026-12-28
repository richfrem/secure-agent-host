# Set up the private tunnel

Read "Before you decide" first. Checked against public sources on 2026-12-24. Check again before relying on it later.

## Before you decide

**What it does.** Tailscale is a VPN that joins only your own devices, wherever they are. Your phone and your Mac each make an outgoing, encrypted connection and meet. It isn't like a commercial VPN: ordinary web browsing doesn't go through it unless you choose an exit node.

**Why this design uses it.** To reach the agent from a phone without opening a port on the home router, so strangers have nothing to connect to. It checks the **device**. The Guard then checks that it is **you**. You need it only for remote access. If you only use the agent at the Mac, skip it.

**Who makes it.** Tailscale Inc., a Canadian company based in Toronto. Its code project dates from January 2020. It raised US$160 million in 2025, and says its customers include Cohere, Perplexity, Mistral and SAP. That is the company's own statement. Of the customers checked, only Instacart and Cribl have a published story on its site. The free Personal plan is for non-commercial use, with up to 6 users.

**In its favour**
- Traffic is encrypted from device to device with WireGuard. Tailscale says it can't read it, and the private keys stay on your devices.
- The core program is open source, so anyone can inspect it.
- It publishes its security problems, including embarrassing ones, and says what to do about each.

**Against it**
- **You are trusting the company.** Its central server, which is closed source, decides which devices belong to your network. If that server were taken over, someone could try to add a device. Device approval doesn't stop that, but Tailnet Lock is designed to. The console doesn't allow both at once.
- **Its security reviews aren't public.** It says it has completed SOC 2 Type II, an outside audit of how a company runs its security, and that a firm called Latacora reviews it. Customers must ask for the reports. I found no published test of the closed central server, and it has no reward programme for people who report flaws.
- **It has mixed up accounts before.** On 11 May 2022, a mistake put 44 Gmail users in one shared network for about two hours. It was fixed that day, and no malicious traffic was found. In January 2023, it fixed a flaw that let outsiders share themselves into other networks. Its logs showed no misuse. Device approval and rules that name your exact account limit this kind of mistake.
- **It sees details, not contents:** your email address, device names, IP addresses, and which devices connect and when.
- **Your sign-in account becomes a key to your network.** Protect it with a passkey.
- **It has had serious flaws.** In October 2026, researchers published 11 claimed flaws before fixes were ready. The worst needed Tailscale SSH, which this design keeps off. Some involved `serve`, which the test uses briefly and the Guard may use later. Tailscale's own bulletins list fixes in 1.104.4. Keep it updated, and read its bulletins.

**Tailscale and AI agents.** Tailscale also advertises itself as a network *for agents*: each agent gets its own identity and reaches private databases, APIs and tools with no open ports. That is a different job from the one here.

| Use | Who uses the tunnel | In this design? |
| :--- | :--- | :--- |
| Reach the agent from my phone | Me | Yes. This is its only job |
| Let the agent reach private systems | The agent | **No** |

The agent stays off the tunnel on purpose. Its VM has no network interface, and OpenShell decides each destination and adds keys outside the VM. Putting a hijackable agent on the same private network as my phone and Mac would give it a second way out. "No open ports" stops strangers getting in, but it doesn't stop a tricked agent misusing what it can already reach.

It could make sense later if the agent and the model are on two computers. Then the host, not the agent, would join the tunnel, limited to that one port. Decide that separately.

**What it changes on the Mac:** an app, a network extension and a VPN setting. It needs your approval and your Mac password.

**Other choices:** no remote access; plain WireGuard, which trusts no company but needs an open router port; or Headscale, which means running the central server yourself.

**To undo it:** remove the devices in the admin page, quit the app and move it to the Trash, which also removes its extension. Check that Tailscale is gone from System Settings > VPN. Delete the network under Settings in the admin page if you no longer want the account. Remove the phone app too.

Sources: [security](https://tailscale.com/security), [bulletins](https://tailscale.com/security-bulletins), [privacy](https://tailscale.com/privacy-policy), [open source](https://tailscale.com/opensource), [pricing](https://tailscale.com/pricing), [its statement on agents](https://tailscale.com/use-cases/secure-ai-agent-connectivity), [customers](https://tailscale.com/customers), [funding and named customers](https://betakit.com/corporate-vpn-startup-tailscale-secures-230-million-cad-series-c-on-back-of-surprising-growth/), [October 2026 claims](https://www.pk-sharma.com/briefing/tailworm-tailscale-headscale-11-claimed-flaws-no-cve-no-fixed-release-18-code-changes-merged).

## Steps

The owner does these steps. They create an account, add a network extension to the Mac and change who can reach it. Allow about 20 minutes. Never open a router port for this.

1. **Account.** Go to tailscale.com and sign up. Use a sign-in protected by a passkey, and **not** the Entra account that opens the Guard. Otherwise one stolen account opens both locks.
2. **Device approval.** In the admin page, open Device management and turn on device approval. A new device then can't join until you approve it.
3. **Mac app.** Install the Standalone version from tailscale.com/download. If another VPN is on, including a work one, turn it off for the first test.
   - Allow **VPN configurations**. Apple's warning about monitored traffic is the same for every VPN.
   - Allow the **system extension**: System Settings > General > Login Items & Extensions > Network Extensions > Tailscale.
   - Choose **Sign in to your network**, not Sign up, then Connect. Approve the Mac in the admin page if it asks.
4. **Access rules.** By default, every device can reach every other one. From the skill folder, copy the new rules with your own sign-in name in place of YOU@EXAMPLE.COM:
   `sed 's/MY-ACCOUNT/YOU@EXAMPLE.COM/g' assets/tailscale-policy.json | pbcopy`
   Open Access controls > JSON editor, select everything, paste and Save. Saving fails if a rule doesn't do what its test says.
5. **Tag.** In Machines, choose the Mac's menu > Edit ACL tags > `tag:agent-host`. Until then, the rules let nothing reach it. The Mac then belongs to the tag instead of to you, which is expected.
6. **Phone.** Do this after the rules. Install the Tailscale app, sign in with the same account, and approve the phone in Machines. Don't tag it.
7. **Never** turn on Funnel, Tailscale SSH, an exit node or subnet routes on the Mac.

Then run `python3 scripts/check_tailscale.py`. It checks the settings, then asks you to open two addresses on your phone. The pages exist only while the test runs. The second address, and the first with Tailscale off, should not load.
