"""README などの Markdown の相対リンクと、バッククォートで書いたファイルのパスが切れていないこと。"""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)|<img[^>]*\ssrc=\"([^\"]+)\"")
PATH_RE = re.compile(r"`((?:docs|extension|training|serving|status2026|hooks|tests|e2e)/[^`\s]*)`")
# 作られるもの・置き場所の例（リポジトリには無くてよい）
GENERATED = ("training/out/", "serving/adapter", "docs/hello2.md")


def markdown_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "*.md"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    return [ROOT / f for f in out] or [ROOT / "README.md"]


class DocsLinkTests(unittest.TestCase):
    def test_relative_links_resolve(self):
        broken = []
        for md in markdown_files():
            for target in (a or b for a, b in LINK_RE.findall(md.read_text(encoding="utf-8"))):
                if re.match(r"[a-z]+:", target) or target.startswith("#"):
                    continue  # http(s)・mailto・ページ内リンク
                path = (md.parent / target.split("#")[0]).resolve()
                if not path.exists():
                    broken.append(f"{md.relative_to(ROOT)} → {target}")
        self.assertEqual(broken, [])

    def test_backtick_paths_exist(self):
        missing = []
        for md in markdown_files():
            for ref in PATH_RE.findall(md.read_text(encoding="utf-8")):
                if ref.startswith(GENERATED) or "<" in ref:
                    continue
                if not (ROOT / ref.split(":")[0].split("#")[0]).exists():
                    missing.append(f"{md.relative_to(ROOT)}: {ref}")
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
