"""Nothing is installed or signed up for until the owner has read what it is and said yes.

Purpose:
    Checks that every outside product has all its facts and a fair set of options, that the options document matches
    the interview, that each step which adds a product explains it, and that a "no" or an unclear answer changes nothing.

Usage Examples:
    python3 tests/test_explain.py                   run these tests alone
    python3 -m unittest discover -s tests           run every test in this skill

Key Input Dependencies:
    - scripts/explain.py, and references/options.md, which must match explain.summary()
    - scripts/progress.py, for the list of steps that name a product
    - scripts/check_guard.py, scripts/check_signin.py and scripts/check_tailscale.py, whose setup functions are tried with no yes
    - assets/services.json, read through explain.py
    - Python standard library only: contextlib, io, sys, unittest, pathlib, unittest.mock

Key Functions:
    Explain.test_every_product_has_every_fact() - Checks that each product has every fact and a source to read.
    Explain.test_options_are_fair_and_only_one_is_built() - Checks that each product has at least two options and only the first is built.
    Explain.test_the_document_matches_the_interview() - Checks that references/options.md is exactly what explain.summary() makes.
    Explain.test_every_step_that_adds_a_product_names_it() - Checks that every step that adds a product names it in the list of products.
    Explain.test_explanation_comes_before_the_question_and_no_means_no() - Checks that a product is explained before any question, and that a no changes nothing.
    Explain.test_a_choice_and_all_three_answers_are_needed() - Checks that agree() needs a built choice and three clear yeses.
    Explain.test_tailscale_setup_shows_every_step() - Checks that the Tailscale setup asks about all seven steps in order.
"""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import explain  # noqa: E402
import progress  # noqa: E402
import check_guard as guard  # noqa: E402
import check_signin as signin  # noqa: E402
import check_tailscale as tailscale  # noqa: E402


# Each test reads the real product facts and the real step list, so a missing fact fails here.
class Explain(unittest.TestCase):
    """Tests that an outside product is explained, and that nothing is done without a clear yes."""

    def test_every_product_has_every_fact(self) -> None:
        """Checks that each product has every fact and a source to read."""
        for name, service in explain.SERVICES.items():
            for key, _ in explain.PARTS:
                self.assertGreater(len(service[key]), 10, (name, key))
            self.assertTrue(service["sources"] and service["reports"], name)

    def test_options_are_fair_and_only_one_is_built(self) -> None:
        """Checks that each product has at least two options and only the first one is built."""
        for name, service in explain.SERVICES.items():
            options = service["options"]
            self.assertGreater(len(options), 1, name)
            self.assertEqual([option["built"] for option in options], [True] + [False] * (len(options) - 1), name)
            for option in options:
                self.assertTrue(option["pros"] and option["cons"] and option["cost"], option["name"])

    def test_the_document_matches_the_interview(self) -> None:
        """Checks that references/options.md is exactly what explain.summary() makes."""
        self.assertEqual(explain.OPTIONS.read_text(), explain.summary())

    def test_every_step_that_adds_a_product_names_it(self) -> None:
        """Checks that every step which adds a product names it in the list of products."""
        named = {stage["service"] for stage in progress.STAGES.values() if "service" in stage}
        self.assertEqual(named, set(explain.SERVICES))

    # Each product is tried with an empty, an 'n' and an unclear answer. Only one question may be asked each time.
    def test_explanation_comes_before_the_question_and_no_means_no(self) -> None:
        """Checks that a product is explained before any question, and that a no or an unclear answer changes nothing."""
        for name, start in (("guard", guard.download), ("tailscale", tailscale.setup), ("entra", signin.setup)):
            for answer in ("", "n", "maybe"):
                said = io.StringIO()

                def reply(question: str) -> str:
                    """Check the explanation was printed before the question, then return the answer.

                    Args:
                        question: The question being asked. It is not checked, only the explanation is.

                    Returns:
                        The answer the test gives, from the loop above.
                    """
                    self.assertIn(explain.SERVICES[name]["name"], said.getvalue())
                    self.assertIn("Be careful", said.getvalue())
                    self.assertIn("Your options:", said.getvalue())
                    return answer
                with self.subTest(name=name, answer=answer), contextlib.redirect_stdout(said), \
                        mock.patch.object(guard, "verified", return_value=False), \
                        mock.patch.object(guard.urllib.request, "urlopen", side_effect=AssertionError("downloaded")), \
                        mock.patch.object(sys.stdin, "isatty", return_value=True, create=True), \
                        mock.patch("builtins.input", side_effect=reply) as asked:
                    self.assertEqual(start(), 3)
                    self.assertEqual(asked.call_count, 1)

    def test_a_choice_and_all_three_answers_are_needed(self) -> None:
        """Checks that agree() needs a built choice and three clear yeses, and returns False otherwise."""
        for answers, expected in ((["1", "y", "y", "y"], True), (["1", "n"], False), (["1", "y", ""], False), (["1", "y", "y", "n"], False),
                                  ([""], False), (["q"], False), (["2"], False), (["0"], False), (["9"], False)):
            with mock.patch("builtins.input", side_effect=answers), mock.patch("builtins.print"), \
                    mock.patch.object(sys.stdin, "isatty", return_value=True, create=True):
                self.assertEqual(explain.agree("guard"), expected, answers)

    def test_tailscale_setup_shows_every_step(self) -> None:
        """Checks that the Tailscale setup asks about all seven steps in order."""
        with mock.patch.object(tailscale.explain, "agree", return_value=True), mock.patch("builtins.print"), \
                mock.patch("builtins.input", return_value="") as asked:
            self.assertEqual(tailscale.setup(), 0)
        self.assertEqual([call.args[0].strip()[0] for call in asked.call_args_list], list("1234567"))


if __name__ == "__main__":
    unittest.main()
