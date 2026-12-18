"""README などの Markdown の相対リンクと、バッククォートで書いたファイルのパスが切れていないこと。"""
import re
import subprocess
import unicodedata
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

    def test_bold_markers_render(self):
        # CommonMark の決まり：開く ** の内側が記号（「 など）なら、外側は空白か記号でないと太字にならない（閉じる側も同じ）。
        # 「**「…」**です」は GitHub で ** のまま出るので、<b> を使う
        def kind(ch):
            return "space" if not ch or ch.isspace() else "punct" if unicodedata.category(ch)[0] in "PS" else "word"
        found = []
        for md in markdown_files():
            text = re.sub(r"```.*?```", "", md.read_text(encoding="utf-8"), flags=re.S)
            for line in text.splitlines():
                line = re.sub(r"`[^`]*`", "x", line)
                marks = [m.start() for m in re.finditer(r"(?<!\*)\*\*(?!\*)", line)]
                for n, pos in enumerate(marks):
                    before, after = kind(line[pos - 1] if pos else ""), kind(line[pos + 2:pos + 3])
                    inner, outer = (after, before) if n % 2 == 0 else (before, after)
                    if inner == "space" or (inner == "punct" and outer == "word"):
                        found.append(f"{md.relative_to(ROOT)}: {line.strip()[:60]}")
                        break
        self.assertEqual(found, [])

if __name__ == "__main__":
    unittest.main()
