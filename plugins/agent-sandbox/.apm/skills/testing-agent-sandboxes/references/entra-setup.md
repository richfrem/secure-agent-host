# Set up sign-in with Microsoft Entra

Checked against Microsoft's documentation on 2026-12-24. The owner does every step in the browser. `check_signin.py setup` shows these steps one at a time.

| Setting | Use exactly |
| :--- | :--- |
| App name | `secure-agent-host-app` |
| Role display name | `Agent owner` |
| Role value | `Agent.Owner` |
| Sign-in user | `agent-owner` |
| Redirect address | `http://localhost` |

Your Outlook account **manages** Entra. A separate user, `agent-owner`, **signs in to the agent**. Microsoft doesn't support registering a passkey for an outside account, which is what an Outlook account is here. It also keeps the all-powerful account out of daily use.

## Step 1: Open your own Entra directory

Go to https://entra.microsoft.com and sign in with your Outlook account. Never use a work account.
On the Overview page, check that the directory is yours and that your role is Global Administrator.
If you have no directory, create a free Azure account at https://azure.microsoft.com/free first. It makes one for you, and may ask for a card.

## Step 2: Protect everyone with MFA

Go to Entra ID > Overview > Properties > Manage security defaults. Make sure it says Enabled.

## Step 3: Create the app

Go to Entra ID > App registrations > New registration.
Name: secure-agent-host-app
Supported account types: Single tenant only
Redirect URI: choose Public client/native (mobile & desktop), and enter: http://localhost
Then select Register.

## Step 4: Check the redirect address

The app's Overview should say: 0 web, 0 spa, 1 public client.
If not, open Authentication, add Mobile and desktop applications, and enter: http://localhost
Don't create a client secret. This test doesn't need one.

## Step 5: Create the role

In the app, open App roles > Create app role.
Display name: Agent owner
Allowed member types: Users/Groups
Value: Agent.Owner
Description: May use the agent (approvals happen only at the host)
Leave it enabled, then select Apply.

## Step 6: Allow only people you choose

Go to Entra ID > Enterprise apps > All applications > secure-agent-host-app > Properties.
Set Assignment required? to Yes, then Save.

## Step 7: Approve the app's basic permission

Go back to App registrations > secure-agent-host-app > API permissions.
It should list only User.Read. Select Grant admin consent, then Yes.

## Step 8: Create the sign-in user

Go to Entra ID > Users > New user > Create new user.
User principal name: agent-owner
Give it no administrator roles. Save its password in your password manager, never in chat.

## Step 9: Give that user the role

Go to Entra ID > Enterprise apps > secure-agent-host-app > Users and groups > Add user/group.
Choose agent-owner, choose the role Agent owner, then select Assign.
Keep at least one account in the directory without the role. The test uses it to check that it is refused.
A guest works, once it has accepted its invitation. Your own administrator account is the stricter test, because it can get past Assignment required.

## Step 10: Set up MFA

In a private browser window, sign in as agent-owner at https://mysignins.microsoft.com/security-info
Set up Microsoft Authenticator when asked. Ordinary MFA, where you approve or type a number, is enough for this test.
To prove it works, open https://portal.azure.com in another private window and sign in as agent-owner. With security defaults on, Microsoft must ask for MFA there. An empty portal afterwards is normal.
A passkey is optional for now: Add sign-in method > Passkey in Microsoft Authenticator. The real Guard should use one, because a fake site can trick you into approving ordinary MFA.

## What this doesn't settle

- **MFA at every sign-in.** Security defaults ask ordinary users for MFA "when necessary". Requiring a passkey every time needs Conditional Access, which needs a paid Entra ID P1 licence. Per-user MFA is free and asks at each sign-in, with some exceptions, but can't insist on a passkey. Both mean turning security defaults off, so have the replacement ready for every account first. Decide before the real Guard is built.
- **The real Guard.** It needs its own app registration, with its real address and its own credential. Don't reuse this test app.
- **Global Administrators** get past "Assignment required". So the Guard must check for `Agent.Owner` itself.
