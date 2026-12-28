# Set up the Guard's own Entra app

Checked against Microsoft's documentation on 2026-12-25. Do [entra-setup.md](entra-setup.md) first: it creates your directory, MFA and the `agent-owner` user. `check_guard_entra.py setup` shows these steps one at a time.

**Why a second app?** The first app only proved that sign-in works, and has no secret. The Guard is a server, so Microsoft must be sure it is talking to the real Guard. A client secret does that. It is like a password for the Guard itself.

**Is it safe?** The secret alone doesn't let anyone in: they would still need your account and MFA. It is still a real key, so it never goes in chat, the repository or a VM. It costs nothing. To undo everything, delete the app in Entra.

| Setting | Use exactly |
| :--- | :--- |
| App name | `secure-agent-host-guard` |
| Redirect address, type Web | `https://localhost:9443/oauth2/callback` |
| Role value | `Agent.Owner` |

`localhost` means this Mac, so this address works only for the rehearsal. The real Guard gets its real address later.

## Step 1: Create the app

Sign in at https://entra.microsoft.com with the account that manages Entra.
Go to Entra ID > App registrations > New registration.
Name: secure-agent-host-guard
Supported account types: Single tenant only
Redirect URI: choose Web, and enter: https://localhost:9443/oauth2/callback
Then select Register. The app's Overview should say: 1 web, 0 spa, 0 public client.
The first app used Public client. This one must be Web. If it isn't, open Authentication, delete the address, and add it again as Web.

## Step 2: Create the role

In the app, open App roles > Create app role.
Display name: Agent owner
Allowed member types: Users/Groups
Value: Agent.Owner
Description: May use the agent (approvals happen only at the host)
Leave it enabled, then select Apply.

## Step 3: Approve the app's basic permission

Open API permissions. It should list only User.Read.
Select Grant admin consent, then Yes.

## Step 4: Allow only people you choose

Go to Entra ID > Enterprise apps > All applications > secure-agent-host-guard > Properties.
Set Assignment required? to Yes, then Save.

## Step 5: Give agent-owner the role

In the same place, open Users and groups > Add user/group.
Choose agent-owner, choose the role Agent owner, then select Assign. Scroll right to check the role.
Don't add your administrator account. The second test checks that the Guard refuses it. Keep it that way: agent-owner is for daily use, and the administrator account only manages Entra.

## Step 6: Create the client secret

Go back to App registrations > secure-agent-host-guard > Certificates & secrets > New client secret.
Description: rehearsal
Expires: choose Custom, and an end date about two weeks away.
Select Add, then copy the VALUE, not the Secret ID. Microsoft shows it only once.
The Value is about 40 mixed characters. An ID has groups split by dashes. Copy the Value last, just before you paste it.
Paste it only into this script, when it asks. Never paste it into chat.

## After the rehearsal

- Delete the secret in Entra, or the whole app if the real Guard will get a new one.
- Delete `guard.json` and `guard-client-secret` from `~/.config/secure-agent-host/`.
