"""Check that every diagram uses the zone labels in architecture/terminology.json, and that the document lists them.

Purpose:
    Reads the shared terminology file and checks the names used in the diagrams, the one-page summary and
    the information systems document against it. It also checks that the progress picture has a box or arrow
    for every part the build checklist colours. It reads files only and changes nothing.

Usage Examples:
    python3 tests/test_terminology.py
    python3 -m unittest discover -s tests    (runs every test in the repository)

Key Input Dependencies:
    - architecture/terminology.json, the list of zones, labels and segments
    - The diagrams: architecture/**/*.mermaid, architecture/**/*.svg and implementation/rehearsal/progress.svg
    - ARCHITECTURE.md and architecture/information_systems_architecture.md
    - plugins/agent-sandbox/.apm/skills/building-secure-agent-environments/assets/stages.json, read as the build checklist
    - Python standard library only: json, re, unittest, pathlib

Key Functions:
    Terminology.test_diagrams_use_only_the_agreed_zone_labels() - Proves every diagram uses only the agreed zone labels and part names.
    Terminology.test_progress_picture_has_every_box_and_line_the_checklist_colours() - Proves the progress picture has each box and arrow the checklist names, exactly once.
    Terminology.test_one_page_summary_uses_the_agreed_zone_labels() - Proves the one-page summary names exactly the agreed zone labels.
    Terminology.test_document_lists_every_label() - Proves the information systems document lists every zone label and part name.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
ZONES = json.loads((ROOT / "architecture/terminology.json").read_text())["zones"]
LABELS = {label for zone in ZONES for label in zone["labels"]}
SEGMENTS = {name for zone in ZONES for name in zone.get("segments", [])}
DIAGRAMS = [*(ROOT / "architecture").rglob("*.mermaid"), *(ROOT / "architecture").rglob("*.svg"),
            ROOT / "implementation/rehearsal/progress.svg"]


# Checks the diagrams and documents against the one shared terminology file.
class Terminology(unittest.TestCase):
    """The shared zone labels and part names, checked against the diagrams and documents."""

    def test_diagrams_use_only_the_agreed_zone_labels(self) -> None:
        """Proves every diagram uses only the agreed zone labels, part names and zone numbers."""
        self.assertGreater(len(DIAGRAMS), 5)
        numbers = {str(zone["number"]) for zone in ZONES}
        for path in DIAGRAMS:
            text = path.read_text()
            with self.subTest(diagram=path.name):
                self.assertEqual({x.strip() for x in re.findall(r"Zone \d:[^\"<\]]*", text)} - LABELS, set())
                self.assertLessEqual(set(re.findall(r'\["([^"]* segment[^"]*)"\]', text)), SEGMENTS)
                self.assertLessEqual(set(re.findall(r'class="part"[^>]*>([^<]*)<', text)), SEGMENTS)
                self.assertLessEqual(set(re.findall(r"Zones? (\d)", text)), numbers)

    def test_progress_picture_has_every_box_and_line_the_checklist_colours(self) -> None:
        """Proves the progress picture has each box and arrow the checklist names, exactly once."""
        text = (ROOT / "implementation/rehearsal/progress.svg").read_text()
        skill = ROOT / "plugins/agent-sandbox/.apm/skills/building-secure-agent-environments"
        for name, stage in json.loads((skill / "assets/stages.json").read_text()).items():
            for part in [*stage["boxes"], *(f"a{n}" for n in stage["arrows"])]:
                self.assertEqual(text.count(f'id="{part}"'), 1, f"{name}: {part}")

    def test_one_page_summary_uses_the_agreed_zone_labels(self) -> None:
        """Proves the one-page summary names exactly the agreed zone labels."""
        text = (ROOT / "ARCHITECTURE.md").read_text()
        self.assertEqual(set(re.findall(r"\*\*(Zone \d: [^*]*)\*\*", text)), LABELS)

    def test_document_lists_every_label(self) -> None:
        """Proves the information systems document lists every zone label and part name."""
        text = (ROOT / "architecture/information_systems_architecture.md").read_text()
        self.assertEqual({label for label in LABELS if label not in text}, set())
        self.assertEqual({name for name in SEGMENTS if name not in text}, set())


if __name__ == "__main__":
    unittest.main()
