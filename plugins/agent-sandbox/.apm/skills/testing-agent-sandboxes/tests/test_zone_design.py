"""Check that the diagrams keep the local model protected: in zone 1, and reached only through the request checker.

Purpose:
    A change once moved the local model in with the controls, without asking. These tests fail if a diagram does that,
    or draws a way to the model that skips the supervisor or the request checker. The reasons are in ARCHITECTURE.md.
    If a test fails, fix the diagram. Change a test only after the owner has agreed to a new decision record.
    It reads files only. It can't judge the wording of the documents.

Usage Examples:
    python3 tests/test_zone_design.py        (from this skill's folder)
    python3 -m unittest discover -s tests    (runs every test of this skill)

Key Input Dependencies:
    - architecture/terminology.json, and the three diagrams in architecture/diagrams/ that draw machines or parts
    - architecture/diagrams/overview.svg and docs/results/rehearsal/progress.svg, the hand-placed pictures
    - scripts/application.py, which finds the project that holds those files
    - Python standard library only: json, re, sys, unittest, pathlib

Key Functions:
    read() - Read a diagram: which box is inside which frames, and which boxes are joined.
    find() - Find the one box whose text holds some words.
    ZoneDesign.test_each_part_is_in_its_zone() - Proves the model, the controls and the agent are drawn in the right zones.
    ZoneDesign.test_only_the_request_checker_reaches_the_model() - Proves nothing else is joined to the model, and only the supervisor to the checker.
    ZoneDesign.test_hand_placed_pictures_keep_the_model_in_zone_1() - Proves the same places in the two hand-placed pictures.
    ZoneDesign.test_the_zone_list_keeps_the_model_in_zone_1() - Proves the shared list of zones says the same.
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import application  # noqa: E402

ROOT = application.scripts().parent
DIAGRAMS = ("technology_topology", "network_architecture", "application_components")
PICTURES = (ROOT / "architecture/diagrams/overview.svg", ROOT / "docs/results/rehearsal/progress.svg")


# Mermaid's invisible links (~~~) only place boxes, so they don't count as joined.
def read(text: str) -> tuple[dict[str, tuple[str, str]], list[tuple[str, str]]]:
    """Read a diagram: which box is inside which frames, and which boxes are joined.

    Args:
        text: The Mermaid source of a flowchart.

    Returns:
        Each box's text and the frames around it, by its short name, then each joined pair in the order drawn.
    """
    boxes: dict[str, tuple[str, str]] = {}
    joined: list[tuple[str, str]] = []
    frames: list[str] = []
    for line in map(str.strip, text.splitlines()):
        if frame := re.match(r'subgraph \w+\["(.*)"\]', line):
            frames.append(frame[1])
        elif line == "end":
            frames.pop()
        elif not line.startswith("style"):
            for name, words in re.findall(r'\b(\w+)\["([^"]*)"\]', line):
                boxes[name] = (words, " > ".join(frames))
            plain = re.sub(r'\["[^"]*"\]|\|[^|]*\||"[^"]*"', " ", line)
            if "~~~" not in plain and (pair := re.match(r"(\w+)\s+[-<.x].*?(\w+)$", plain)):
                joined.append((pair[1], pair[2]))
    return boxes, joined


def find(boxes: dict[str, tuple[str, str]], *words: str) -> str:
    """Find the one box whose text starts with one of some names.

    Args:
        boxes: The boxes, as returned by read().
        words: The names it may start with.

    Returns:
        The short name of that box. Fails when there isn't exactly one.
    """
    found = [name for name, (text, _) in boxes.items() if text.replace("<b>", "").startswith(words)]
    if len(found) != 1:
        raise AssertionError(f"expected one box named {words}, found {found}")
    return found[0]


# Protects the owner's main choices about where things go. The reasons are in ARCHITECTURE.md.
class ZoneDesign(unittest.TestCase):
    """The local model is protected, and the controls stand in front of it."""

    def test_each_part_is_in_its_zone(self) -> None:
        """Proves the model, the controls and the agent are drawn in the right zones."""
        for name in DIAGRAMS:
            boxes, _ = read((ROOT / f"architecture/diagrams/{name}.mermaid").read_text())
            for words, zone in ((("Local model",), "Zone 1"), (("Request checker",), "Zone 2"), (("VM 1: Agent", "Agent"), "Zone 3"),
                                (("OpenShell supervisor", "Egress service"), "OpenShell segment"), (("VM 4: Chat", "Chat"), "Zone 3")):
                with self.subTest(diagram=name, part=words[0]):
                    self.assertIn(zone, boxes[find(boxes, *words)][1])
            self.assertNotIn("segment", boxes[find(boxes, "Request checker")][1], name)

    def test_only_the_request_checker_reaches_the_model(self) -> None:
        """Proves nothing else is joined to the model, and only the supervisor sends to the checker."""
        for name in DIAGRAMS:
            boxes, joined = read((ROOT / f"architecture/diagrams/{name}.mermaid").read_text())
            model, checker = find(boxes, "Local model"), find(boxes, "Request checker")
            supervisor = find(boxes, "OpenShell supervisor", "Egress service")
            with self.subTest(diagram=name):
                self.assertEqual([pair for pair in joined if model in pair], [(checker, model)])
                self.assertEqual([pair for pair in joined if pair[1] == checker], [(supervisor, checker)])

    def test_hand_placed_pictures_keep_the_model_in_zone_1(self) -> None:
        """Proves the model's box is inside zone 1 and the checker's inside zone 2, in both hand-placed pictures."""
        for path in PICTURES:
            text = path.read_text()
            for part, zone in (("MODEL", "restricted"), ("CHECK", "management"), ("AGENT", "sandbox")):
                with self.subTest(picture=path.name, part=part):
                    size = r'[^>]*x="(\d+)" y="(\d+)" width="(\d+)" height="(\d+)"'
                    x, y, wide, high = map(int, re.search(rf'<g id="{part}"[^>]*>\s*<rect{size}', text).groups())
                    left, top, across, down = map(int, re.search(rf'<rect class="{zone}"{size}', text).groups())
                    self.assertTrue(left <= x and x + wide <= left + across and top <= y and y + high <= top + down)

    def test_the_zone_list_keeps_the_model_in_zone_1(self) -> None:
        """Proves the shared list of zones puts the model in zone 1 and the request checker in zone 2."""
        holds = {zone["number"]: zone["holds"] for zone in json.loads((ROOT / "architecture/terminology.json").read_text())["zones"]}
        self.assertEqual([n for n, text in holds.items() if "local model" in text], [1])
        self.assertEqual([n for n, text in holds.items() if "request checker" in text], [2])


if __name__ == "__main__":
    unittest.main()
