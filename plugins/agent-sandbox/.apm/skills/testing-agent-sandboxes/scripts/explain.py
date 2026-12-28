#!/usr/bin/env python3
"""Say what an outside product is, its role, why it's trusted and what to be careful of, before anyone installs it.

  explain.py          list the products
  explain.py NAME     explain one, with the other options
  explain.py --write  rewrite references/options.md from the same facts

The facts are in assets/services.json, with the date they were checked. Changes nothing.

Purpose:
    Shows the owner the facts about an outside product and its options before anything is installed or signed up for.
    The other scripts call agree(), which records nothing and changes nothing; only a clear yes returns True.

Usage Examples:
    python3 scripts/explain.py                  list the products
    python3 scripts/explain.py tailscale        explain Tailscale, then compare its options
    python3 scripts/explain.py --write          rewrite references/options.md after editing assets/services.json

Key Input Dependencies:
    - assets/services.json, the facts and options for each product (read)
    - references/options.md, the document written by --write (written only by --write)
    - Python standard library only: json, sys, textwrap, pathlib
    - A person at a Terminal for agree(). Without one, agree() says nothing was done and returns False
    - Imported by progress.py, trial_vm.py, check_tailscale.py, check_tiny_model.py, check_signin.py, check_guard.py
      and check_guard_entra.py, and by tests/test_explain.py

Key Functions:
    explain() - Print one product's facts and the sources to read first.
    compare() - Print a product's options side by side, with cost, pros and cons.
    choose() - Ask the owner to pick one option, and return True only if it is built.
    agree() - Explain, compare, ask for a choice, then ask three yes-or-no questions.
    summary() - Build the text of references/options.md from the same facts as the interview.
"""
from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

OPTIONS = Path(__file__).resolve().parents[1] / "references" / "options.md"
CHECKED = "2026-12-24"
SERVICES = json.loads((Path(__file__).resolve().parents[1] / "assets" / "services.json").read_text())
PARTS = (("what", "What it is"), ("role", "Its role here"), ("path", "Where it sits"), ("trust", "Why trust it"), ("careful", "Be careful"),
         ("changes", "What it changes"), ("undo", "To undo it"))


# The 'Facts checked' date is printed so the owner can see how old the facts are.
def explain(name: str) -> None:
    """Print one product's facts and the sources to read first.

    Args:
        name: A key of SERVICES, such as 'tailscale'.
    """
    service = SERVICES[name]
    print(f"\n=== {service['name']} ===")
    for key, label in PARTS:
        print(textwrap.fill(service[key], 92, initial_indent=f"{label + ':':<17}", subsequent_indent=" " * 17,
                            break_long_words=False, break_on_hyphens=False))
    for title, key in (("Security reports. Read these before you decide:", "reports"), ("More about it:", "sources")):
        print(title)
        for source in service[key]:
            print(f"  {source}")
    print(f"Facts checked {CHECKED}.\n")


def compare(name: str) -> None:
    """Show the options side by side: cost, pros and cons.

    Args:
        name: A key of SERVICES. Each of its options is printed with a number.
    """
    print("Your options:")
    for number, option in enumerate(SERVICES[name]["options"], 1):
        print(f"\n{number}. {option['name']}{' (this design uses it, ready to set up)' if option['built'] else ' (not built yet)'}")
        print(textwrap.fill("Cost: " + option["cost"], 92, initial_indent="   ", subsequent_indent="         "))
        for sign, key in (("+", "pros"), ("-", "cons")):
            for line in option[key]:
                print(textwrap.fill(line, 92, initial_indent=f"   {sign} ", subsequent_indent="     "))
    print()


def choose(name: str) -> bool:
    """Let the owner pick. No default, so a stray Return picks nothing. Return True only for an option that is built.

    Args:
        name: A key of SERVICES whose options are offered.

    Returns:
        True only when the owner picked an option that is built. False for anything else, including q.
    """
    options = SERVICES[name]["options"]
    answer = input(f"Which do you want? Type 1 to {len(options)}, or q to decide later: ").strip().lower()
    if not (answer.isdecimal() and 1 <= int(answer) <= len(options)):
        print("Nothing chosen. Nothing was changed.")
        return False
    option = options[int(answer) - 1]
    if not option["built"]:
        print(f"You chose {option['name']}. It isn't built yet, so nothing was changed. Tell your assistant, who can plan it.")
    return option["built"]


# The order matters: the explanation prints before any question, and only a clear yes counts.
def agree(name: str, question: str = "Go ahead?") -> bool:
    """Explain, let the owner choose, check it was read and understood, then ask. Every answer must be a clear yes.

    Args:
        name: A key of SERVICES to explain and offer.
        question: The final yes-or-no question, asked after the two checks. Defaults to 'Go ahead?'.

    Returns:
        True only when a person at Terminal picked a built option and answered y to all three questions.
        False in every other case, and nothing is changed by this function.
    """
    explain(name)
    compare(name)
    if not sys.stdin.isatty():
        print("Not done: a person has to agree to this in Terminal.")
        return False
    if not choose(name):
        return False
    for ask, otherwise in (("Have you looked at its security reports above?", "Read them first. There's no hurry."),
                           ("Do you understand its role, and what to be careful of?", "Ask your assistant to explain it before you go on."),
                           (question, "")):
        if input(f"{ask} [y/N] ").strip().lower() not in ("y", "yes"):
            print(otherwise)
            return False
    return True


# Regenerated by --write. A hand edit to references/options.md is lost, and the test fails until it matches.
def summary() -> str:
    """The options as a document, so it can't disagree with the interview.

    Returns:
        The whole text of references/options.md, ending with a newline.
    """
    lines = ["# Options for each outside product", "", f"Made by `explain.py --write` from `assets/services.json`. Facts checked {CHECKED}. "
             "Don't edit it by hand.", "", "Read this before choosing. The first option in each table is the one this design uses."]
    for service in SERVICES.values():
        lines += ["", f"## {service['name']}", "", service["role"], "", "| Option | Cost | For | Against |", "| :--- | :--- | :--- | :--- |"]
        lines += [f"| {'**' + o['name'] + '** (in use)' if o['built'] else o['name']} | {o['cost']} | {'. '.join(o['pros'])} | {'. '.join(o['cons'])} |"
                  for o in service["options"]]
        lines += ["", "Security reports: " + ", ".join(f"<{link}>" for link in service["reports"])]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        OPTIONS.write_text(summary())
    elif len(sys.argv) == 2 and sys.argv[1] in SERVICES:
        explain(sys.argv[1])
        compare(sys.argv[1])
    elif len(sys.argv) == 1:
        print("\n".join(f"{key:<10} {value['name']}: {value['what']}" for key, value in SERVICES.items()))
    else:
        sys.exit(__doc__.split("\n\nPurpose:")[0])
