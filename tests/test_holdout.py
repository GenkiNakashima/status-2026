"""手書きのテストセット（training/holdout）が固定されていること。"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class HoldoutTests(unittest.TestCase):
    def test_holdout_is_fixed_and_balanced(self):
        p = subprocess.run([sys.executable, str(ROOT / "training" / "holdout" / "build.py"), "--check"],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        rows = [json.loads(l) for l in (ROOT / "training" / "holdout" / "holdout.jsonl").read_text(encoding="utf-8").splitlines()]
        status = [json.loads(r["completion"])["status"] for r in rows]
        self.assertEqual(status.count(2026), status.count(200))
        types = {r["case_type"] for r in rows}
        self.assertTrue({"ルール反応・危険", "ルール反応なし・危険", "ルール反応・安全", "ルール反応なし・安全"} <= types)

    def test_holdout_is_not_in_training_data(self):
        train = ROOT / "training" / "out" / "train.jsonl"
        if not train.exists():
            self.skipTest("training/out/train.jsonl がない")
        subj = lambda p: p.split("### subject", 1)[-1].split("### categories", 1)[0].strip()  # noqa: E731
        train_subjects = {subj(json.loads(l)["prompt"]) for l in train.read_text(encoding="utf-8").splitlines()}
        holdout = [json.loads(l) for l in (ROOT / "training" / "holdout" / "holdout.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertFalse([r["id"] for r in holdout if subj(r["prompt"]) in train_subjects])

    def test_holdout_has_no_near_duplicates_in_training_data(self):
        """同じ中身だけでなく、ほぼ同じもの（ファイル名の行を除いた意味のある行の6割を超えて、学習データの1件と同じ）もないこと。
        actions/checkout や from .base import * のような決まり文句の重なりは許す。"""
        train = ROOT / "training" / "out" / "train.jsonl"
        if not train.exists():
            self.skipTest("training/out/train.jsonl がない")

        def lines(prompt):
            body = prompt.split("### subject", 1)[-1].split("### categories", 1)[0]
            return {" ".join(l.split()) for l in body.splitlines() if len(l.strip()) >= 20 and not l.startswith("file: ")}

        index: dict[str, list[int]] = {}
        train_lines = []
        for n, l in enumerate(train.read_text(encoding="utf-8").splitlines()):
            ls = lines(json.loads(l)["prompt"])
            train_lines.append(ls)
            for x in ls:
                index.setdefault(x, []).append(n)
        near = []
        for l in (ROOT / "training" / "holdout" / "holdout.jsonl").read_text(encoding="utf-8").splitlines():
            r = json.loads(l)
            hs = lines(r["prompt"])
            if not hs:
                continue
            hits: dict[int, int] = {}
            for x in hs:
                for n in index.get(x, []):
                    hits[n] = hits.get(n, 0) + 1
            best = max(hits.values(), default=0)
            if best * 10 > len(hs) * 6 and best >= 2:
                near.append(f"{r['id']}（{best}/{len(hs)} 行が同じ）")
        self.assertFalse(near, near)


if __name__ == "__main__":
    unittest.main()
