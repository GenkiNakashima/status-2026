"""賢人のアイコン（SVG）：README 用と拡張に同梱するものが同じで、軽く、外部を読み込まないこと。"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs/images/sages"
EXT = ROOT / "extension/images/sages"
SAGES = json.loads((ROOT / "status2026/data/sages.json").read_text(encoding="utf-8"))


class SageIconTests(unittest.TestCase):
    def ids(self):
        return sorted({SAGES["warning_sage"], *(s["id"] for s in SAGES["sages"])})

    def test_every_sage_has_an_icon_in_both_places(self):
        for sid in self.ids() + ["pending"]:
            self.assertTrue((DOCS / f"{sid}.svg").is_file(), sid)
            self.assertEqual((DOCS / f"{sid}.svg").read_bytes(), (EXT / f"{sid}.svg").read_bytes(), f"{sid}.svg が2か所で違う")
        self.assertEqual(sorted(p.name for p in DOCS.glob("*.svg")), sorted(p.name for p in EXT.glob("*.svg")))

    def test_icons_are_small_and_self_contained(self):
        for p in EXT.glob("*.svg"):
            svg = p.read_text(encoding="utf-8")
            self.assertLess(len(svg.encode()), 4096, p.name)
            self.assertIn('viewBox="0 0 128 128"', svg)
            self.assertIsNone(re.search(r"(?:href|src)\s*=\s*[\"'](?!#)|url\((?!#)|<script|@import", svg), p.name)

    def test_background_lists_the_same_icons(self):
        bg = (ROOT / "extension/background.js").read_text(encoding="utf-8")
        listed = re.search(r"SAGE_IDS = \[([^\]]*)\]", bg).group(1)
        self.assertEqual(sorted(re.findall(r'"(\w+)"', listed)), sorted(p.stem for p in EXT.glob("*.svg")))


if __name__ == "__main__":
    unittest.main()
