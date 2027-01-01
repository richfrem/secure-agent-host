# Rehearsal tests

Practise the design with a tiny model, made-up keys and made-up files. Test each part alone, join one part at a time, then test everything together. After each join, rerun the earlier tests.

A pass shows the parts fit together on this Mac. It doesn't approve the version or replace any gate in the build plan. Each block test needs a matching allowed case that works. Otherwise a broken network looks like a pass.

## 1. Each part alone

| Part | Tests | Needs the VM? | Built? |
| :--- | :--- | :--- | :--- |
| VM | Start, own kernel, limits, no network interface, stop, start, delete, files kept | Yes | `trial_vm.py` |
| Tiny model | Checksum, answers, speed, memory, listens only on this Mac | No | `check_tiny_model.py` |
| Request checker | Normal requests pass. Unknown fields, web tools, outside addresses and repeated names are refused | No | In the project: `tests/test_request_checker.py` for the decision, `tests/test_model_relay.py` for the relay |
| Three small jobs | A stand-in agent finds a fact in a text, reads a file and writes a file, with the tiny model through the relay. Each runs three times and needs two right. An unknown setting is refused | No | `check_small_agent.py` |
| Bigger model | One that Hermes accepts. Holds 64,000 tokens at once, listens only on this Mac, and does the same three jobs through the relay. Hermes isn't used | No | `check_bigger_model.py` |
| Sign-in | The user with the role gets in, an account without it is refused | No | `check_signin.py allowed`, then `check_signin.py refused` |
| MFA | Microsoft asks for MFA now, or did in the last 30 days | No | `check_mfa.py` |
| Work in and out | A made-up project is packed, changed and returned as a patch | No | `tests/test_work_in_and_out.py` in the `delegating-code-to-agents` skill |
| Guard | The owner's role gets in. No sign-in, no role, another role and a forged sign-in don't. Nobody gets through when it stops | No | `check_guard.py` |
| Guard with real Entra | The owner signs in and gets in, while another browser stays out. A real account without the role is refused by the Guard itself | No | `check_guard_entra.py allowed`, then `check_guard_entra.py refused` |
| Private tunnel | A phone on mobile data reaches one port and no other, and nothing with Tailscale off | No | `check_tailscale.py` |
| Stop script | Stops the trial, a stubborn program, a service that restarts itself and a timed job, leaves the owner's programs alone, refuses other accounts | Yes | `check_stop_agent.py`, which checks `scripts/stop_agent.py` in the project |

## 2. Join one at a time

1. **VM + network rules:** one allowed site works. Another site, a direct IPv4 or IPv6 address, the home router and other ports on this Mac are blocked and logged. A lookup of an unlisted name gets no outside address and is logged. Over HTTPS, a request that names another site inside is refused.
2. **+ tiny model:** the VM gets an answer, and reaches nothing else on the Mac.
3. **+ made-up key:** the VM sees only a placeholder. A test server the owner controls receives the key. It's refused for any other site. A different key brought by the VM still gets through: a known gap, closed in step 4.
4. **+ request checker:** `check_relay_from_vm.py`. The VM reaches the model only through the relay. Unknown content and a key brought by the VM never arrive, going around the relay is blocked, and nothing gets through when it stops.
5. **+ work in and out:** `check_work_with_vm.py`. A made-up project goes in without git history, is changed in the VM, and comes back as a patch that fits. The real project isn't touched. A planted link or new program stops the patch, and build and CI files are listed as risky. Files outside the VM's work folder can't be downloaded, and a project with a key in it is never sent.

## 3. Everything together

- `check_everything_together.py`. A small harmless script plays the agent and does one job inside the VM: it reads a made-up file, asks the tiny model through the relay and writes the answer. The work comes back as a reviewed patch. With the relay stopped, the same job must fail. Never a real agent such as Hermes: this OpenShell version has known critical flaws.
- Break it on purpose. Built: stop the relay, try a blocked site, and the stop script (tested alone). Not built: restart the Mac, log out, rebuild from nothing.
- The owner's way in, through the tunnel and Guard, isn't part of this test.

## 4. The real agent alone

`check_hermes_alone.py`. Runs the real Hermes in a sealed temporary Podman container. It shows whether the agent, the request checker and a local model work together, not whether anything is secure. The Guard and OpenShell's gateway aren't in it. Ask the owner first: it is an exception to "no agent yet", and a container is weaker than a VM.

- **Model:** check what the agent needs first. Hermes 1.1.1 refuses a model that holds less than 64,000 tokens at once, and the tiny practice model holds 40,960. So this test uses Qwen3.5 2B, kept in `~/models/qwen3.5-2b`.
- **Machine:** a Podman machine of its own with no shared folders. The usual one shares the home folder. The top of the script has the commands.
- **Limits:** the pinned release, no network, no real keys, an ordinary user, and one private line to the relay. A harmless script proves this before the agent starts, and the same script must reach the internet from outside the container.
- **Extras off:** Hermes downloads chat add-ons at its first start unless `security.allow_lazy_installs` is off. The test fails if its logs show it tried another address.
- **Jobs:** find a fact, read a file, write a file, and bundle the `plugins` folder with the `bundling-context` skill. The files are compared, and what the agent says doesn't count. Give a small model full paths and the exact text: with short paths and a loose request it failed the last job.
- **Record:** each job's score, the requests passed and the reasons for refusals go in the test log. Keep "requests got through" and "job done" apart, because a small model may be too weak for the job.
- **After an agent update:** run it again. A new refusal means a new setting: find out what it does before allowing it, and add a test.
- **Afterwards:** the container is deleted each time. Delete the Podman machine when you have finished, because it takes several GB.

## 5. The real agent in the OpenShell practice VM

`check_hermes_in_vm.py`. Runs the real Hermes inside a practice VM named `hermes-vm`. It first checks that the VM can reach only our relay. Then Hermes does small jobs with the local model, through the supervisor and the request checker. Last, it stops the relay and checks that Hermes can't work without it.

This is a one-time exception ([decision 0010](../../../../../../architecture/decisions/0010-hermes-in-openshell-practice-vm.md)): made-up files only, and it never counts towards a gate. The results are saved in `temp/evidence/`.

## Not covered

- Whether a name lookup ever leaves the Mac. That needs a test address the owner controls.
- Remote access as a whole. The Guard is joined to Entra, but not to the tunnel or the gateway.
- Speed and quality with the full-size model.
- Whether the version is safe. While the trial uses a release with known critical flaws, repeat every VM test on the approved release before relying on it.
