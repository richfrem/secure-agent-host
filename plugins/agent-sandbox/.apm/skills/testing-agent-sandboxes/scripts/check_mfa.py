#!/usr/bin/env python3
"""Check that Microsoft asks agent-owner for a second proof, at least from time to time.

Exit 0 means passed, 1 failed and 3 not tested.

Purpose:
    Runs one sign-in and asks whether MFA appeared. Free Entra lets Microsoft decide when to ask, so a sign-in
    without it isn't a failure when it was asked for in the last 30 days. The owner's answer is the only proof.

Usage Examples:
    python3 scripts/check_mfa.py

Key Input Dependencies:
    - scripts/check_signin.py, which runs the sign-in and reads the saved IDs
    - A person at Terminal, and Google Chrome

Key Functions:
    ask() - Ask a yes or no question until it is answered.
    judge() - Decide the result from the owner's answers.
    main() - Run the sign-in and judge it.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_signin  # noqa: E402


def ask(question: str) -> bool:
    """Ask a yes or no question until it is answered. There is no default, so a stray Return decides nothing.

    Args:
        question: The question.

    Returns:
        True for yes.
    """
    answer = ""
    while answer not in ("y", "n"):
        answer = input(f"{question} Type y or n: ").strip().lower()
    return answer == "y"


# A sign-in without MFA passes only when the owner remembers a recent one with it.
def judge() -> int:
    """Decide the result from the owner's answers.

    Returns:
        0 when MFA was asked for now or in the last 30 days, otherwise 1.
    """
    if ask("Did Microsoft ask for your Authenticator or passkey this time?"):
        print("WORKS       Microsoft asked for MFA at this sign-in")
        return 0
    print("That can be normal. Free Entra lets Microsoft decide when to ask.")
    if ask("Has it asked agent-owner for MFA, such as an approval on your phone, in the last 30 days?"):
        print("WORKS       MFA is set up, and Microsoft asks for it when it chooses\n"
              "INFO        it won't ask every time, so someone with the password might not be asked")
        return 0
    print("NOT WORKING MFA hasn't been asked for. In Entra, check that security defaults are on and agent-owner has Authenticator set up.")
    return 1


# Exit 3 when nobody is at a terminal, so an automated run can't count as a pass.
def main() -> int:
    """Run the sign-in and judge it.

    Returns:
        0 when passed, 1 when failed, 3 when not tested.
    """
    if not sys.stdin.isatty() or not check_signin.CONFIG.exists():
        print("Not tested: a person has to run this in Terminal, after sign-in is set up.")
        return 3
    try:
        outcome, detail = check_signin.attempt("\nTest: sign in as agent-owner, and watch whether it asks for MFA.")
        if outcome != "in":
            print(f"Not tested: the sign-in didn't finish ({outcome}).")
            return 3
        check_signin.describe(detail)
        return judge()
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Nothing was recorded.")
        return 3


if __name__ == "__main__":
    sys.exit(main())
