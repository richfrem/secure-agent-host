# Lessons from real runs

Add to this after each run. Keep results about a particular Mac out of it.

| What happened | What to do |
| :--- | :--- |
| The newest OpenShell release had no Mac VM driver, found only after downloading it | Check every needed file is published before downloading. `ready` does this |
| The VM driver also needs `e2fsprogs`, which isn't in its release | List outside tools before asking for approval |
| Long commands and heredocs broke when pasted into Terminal | Put the work in a script. Otherwise give short commands, one per block |
| One browser tab used nearly all the memory | Run `ready` first, and say what is using memory |
| Background test runs ignored Ctrl+C signals and were slow to stop | Stop the gateway with SIGTERM, then check nothing is left |
| The Hugging Face skill wanted a token for a public model | Public files need none. Set `HF_HUB_DISABLE_IMPLICIT_TOKEN=1` so it isn't sent |
| A connection timeout was first labelled "refused" | Report a timeout as no answer. Check the listening address as well |
| Ollama makes its own copy of a model file | Use a temporary model folder for tests, so the copy is removed |
| An outside account, such as Outlook, can't register a passkey in someone's Entra directory | Use it to manage Entra, and create a separate user for sign-in |
| An Entra Global Administrator gets past "Assignment required" | Check the role in the token as well |
| Entra's free security defaults don't ask ordinary users for MFA every time | Decide on Conditional Access (needs P1) before the real Guard |
| Making the test account took several clicks in System Settings | `trial_vm.py create-account` does it, and `trial` offers it when the account is missing |
| Creating the account prints a warning that it can't use FDE | Expected, and wanted: the test account can't unlock the encrypted disk when the Mac starts |
| The network check read `/sys`, which OpenShell hides, so it got no answer | Read `/proc/net` and try a direct connection. `dummy0` is Linux's pretend card, not a way out. `recheck` repeats this without a new trial |
| In the trial, any account on the Mac can control the VM, because its gateway has no sign-in | Fine for made-up data only. The real gateway must require sign-in, and a test must show another account is refused |
| OpenShell's log runs about a second behind | Wait and read it again before calling a line missing |
| Automatic layout made the progress diagram too tall, or a very wide strip | It is now `progress.svg`, placed by hand. `progress.py` only writes the colours; run `progress.py draw` after moving a box |
| The progress diagram named the gateway as the VM's way out, and "join 1" explained nothing | The supervisor is the way out, over vsock. Check each line against the test scripts and OpenShell's docs for that version, and label what crosses it |
| The progress diagram showed the Guard going straight to the VM | The design sends it through the gateway. Check the picture against technology_architecture.md |
| The VM's request to the model got error 403, `request_authority_mismatch` | The Host line must include the port, such as `host.openshell.internal:11435` |
| It wasn't known whether the model had to be opened to the network | It doesn't. `host.openshell.internal` reaches a model that listens only on 127.0.0.1 |
| The search for the key in the VM first matched nothing useful, then every line | Plant a marker and prove the search finds it before trusting "no key found" |
| The stop script would have accepted macOS's `nobody` account, whose number is huge | Check for both a lowest and a highest account number |
| One sign-in test mixed three questions, so a stray Return looked like a failure | Test who gets in, who is refused and MFA separately. Use a private window and give no default answer |
| OpenShell's request checkers must be gRPC services | Test the decision alone first. At join 4 our own relay replaced this idea |
| Python's tar reader treated an archive that was cut short as complete, so missing files looked deleted | Require the archive's proper ending, with nothing after it |
| Either Guard needs a client secret from Entra, and a web redirect address. The sign-in test's app needs neither | The owner adds both when the real Guard is set up. Test the Guard alone with a made-up sign-in service first |
| Pomerium normally uses two web names, and Tailscale gives a Mac one | Nginx + oauth2-proxy needs only one name |
| The tunnel test failed because an old page was probably still open on the phone, and its test word was easy to mistype | Count what really arrives at the Mac, and use a 4-digit number with three tries |
| The owner was sent to create a Tailscale account and install a VPN with no explanation of what it was, why, or who makes it | Explain first, every time, and put it at the top of the setup guide |
| A claim that Microsoft and Nvidia use Tailscale came from a search summary, and no primary source was found | Check trust claims at the source. Say when a claim is the company's own |
| The owner was offered one product, not a choice | Show the options with cost, pros and cons in the interview, and record the choice as a decision |
| The installed Nginx was old, with known flaws | The Guard test refuses an old version. Update with `brew upgrade nginx`, after checking the owner's own settings are kept |
| oauth2-proxy doesn't check the sign-in's one-time nonce unless told to | Set `insecure-oidc-skip-nonce=false`. The Guard test now replays a token from another visit |
| Entra accepts `localhost` as a return address, but not names ending in `.localhost` | The Entra test uses `https://localhost:9443` |
| Microsoft's own refusal hides whether the Guard checks the role | Test with an administrator account: it gets past Assignment required, so the Guard has to decide |
| A check for "the key never arrived" passed when no request had arrived at all | Every "nothing bad happened" check first needs proof that the request was sent and answered. Otherwise it is not tested |
| Two join tests run at once disturbed each other's rules in the one trial VM | Run the join tests one at a time |
| A copied session cookie still worked after signing out and after the role was removed | oauth2-proxy keeps the whole session in the cookie. End all sessions by changing the cookie secret, and test it with a copied cookie |
| The Guard passed the session cookie and made-up identity headers to the gateway | Pass a short fixed list of headers. Removing known bad ones misses the next one |
| Practice results made on one computer showed as passed on any computer | Each result now records its computer and the code it tested. Anything else doesn't count |
| "Nothing is running" and "the list couldn't be read" looked the same | An empty answer is never a pass. Look for something that must be there, such as root's own programs |
| A changed probe passed its unit tests, then couldn't read the real replies | Pretend replies only test what we imagined. After any change, run `regression.py` with the real VM |
| The readiness check called the port busy because our own trial was using it | A check must know its own parts from a stranger's, so it can be run again |
| A file stored encrypted in git was packed readable | Compare each packed file with what git stores, and stop when they differ |
| macOS refused a test service with "Bootstrap failed: 5" | A service for an account nobody is logged in to needs `LimitLoadToSessionType` set to `Background` |
| A long command wrapped when copied, and split the folder name in two | Give the owner short commands. Find the folder by itself |
| A later failure hid when a test had last passed | Add every run to a log, and work out the status from it |
| `mfa` failed although Entra was set up as designed | Free Entra doesn't ask every time. Say what the setting promises before calling it a failure |
| The design said OpenShell replaces any key the VM sends. It passed a made-up attacker's key straight on | Test the attack itself, not only the normal use. Something outside the VM must drop every key the agent supplies |
| OpenShell never shows `Authorization` to connected middleware | Read what a control can't see before relying on it |
| A lookup test passed because the lookup command had failed quietly. The missing log line showed it | Require an answer before judging it, and check the log as well |
| The practice VM has no program that speaks HTTPS | Let Python on the Mac do the encryption, and perl in the VM pass the bytes on |
| The request checker counted 125 MB of questions as 500 tokens | Limit what is sent as well as what comes back |
| The stop script watched for 15 seconds, but a timed job can start up to a minute later | Switch off the account's timed jobs, keep a copy, and watch for longer |
| A standard Mac account can't use `sudo`, so the stop script couldn't work from the owner's everyday account | Try emergency steps from the account that will really be used |
| A relay gave an answer without its length, so the VM read nothing | Pass the length on. It also shows when an answer was cut short |
| The `pre-commit` tool let a push to `main` through, because the commit was already on the remote | Let git run that check itself, and try it with real pushes to a throwaway remote |
| The stop script looked at timed jobs before it ended programs, so one could be added in between | Look again after everything has ended |
| Idle connections could have used up the relay's threads, outside the VM's own limits | Limit connections before each one costs anything |
| A second practice VM was made with a bigger disk, and the first then refused to start | OpenShell accepts one disk size for all VMs. Set it once, in `trial_vm.py` |
| The Hermes test used `provider profile create`, which OpenShell doesn't have | Copy commands from a test that has run, and run a changed test before calling it working |
| A new rule against other websites also refused the owner, right after a good sign-in with a typed password | The browser marks the return from Microsoft as cross-site too. Test each new block with what a real browser sends in normal use, not only with the attack |
| The Guard's client secret ran out after a day or so | Check the end date when making it. The hint for `AADSTS7000222` says what to do |
