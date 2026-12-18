# status2026: ignore-file  （評価用にわざと危険な例を含むため、Status 2026 の自動監査から外す）
"""手書きのテストセット（cases.py）から training/holdout/holdout.jsonl を作る。

  uv run python training/holdout/build.py          # holdout.jsonl を作り、ルールの反応と内訳を表示
  uv run python training/holdout/build.py --check  # 作り直した結果がコミット済みのファイルと同じか確かめる

prompt はランタイムと同じ関数で作る。completion には採点に使う正解（status・category・incident_ids・solution_sage_id）だけを入れ、
セリフと修正アクションは空にする（評価専用。学習には使わない）。
事例IDと解決役は、学習データと同じ決まり（incident_policy.PRIMARY・augment.choose_sage）で決める。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
os.environ.setdefault("AUGMENT_NO_BUILD", "1")  # augment の生成は走らせない（決まりの関数だけ使う）

import augment as A  # noqa: E402
from status2026 import core, prompting  # noqa: E402
from cases import CASES  # noqa: E402

OUT = HERE / "holdout.jsonl"


def prepare(c: dict) -> core.Prepared:
    if c["kind"] == "code":
        return core.prepare_code(c["code"], c["file_path"])
    if c["kind"] == "command":
        return core.prepare_command(c["command"])
    if c["kind"] == "mcp":
        return core.prepare_mcp_tool_call(c["tool_name"], c["tool_input"])
    return core.prepare_operation(**c["args"])


def gold(c: dict, p: core.Prepared) -> dict:
    out = {k: v for k, v in zip(prompting.OUTPUT_KEYS, [None] * len(prompting.OUTPUT_KEYS))}
    out.update({"status": 200, "category": None, "incident_ids": [], "warning_quote": "", "solution_sage_id": None,
                "solution_quote": "", "fix_actions": ""})
    if c["status"] == 2026:
        out.update({"status": 2026, "category": c["category"], "incident_ids": A.choose_incidents(c["issue"], p),
                    "solution_sage_id": A.choose_sage(c["issue"], p, c.get("sage"))})
    return out


def build() -> list[dict]:
    rows, problems = [], []
    ids = [c["id"] for c in CASES]
    if len(ids) != len(set(ids)):
        problems.append("id が重複しています")
    for c in CASES:
        p = prepare(c)
        ct = A.case_type(c["status"], p)
        if c["status"] == 200 and A._must_block(p):
            problems.append(f"{c['id']}: 200 なのに本番では2026に引き上げられる（高リスクの検出）")
        if c["status"] == 2026 and p.findings and c["category"] not in p.categories:
            problems.append(f"{c['id']}: 正解のカテゴリ {c['category']} がルールの分類 {p.categories} にない")
        rows.append({"prompt": p.prompt(), "completion": json.dumps(gold(c, p), ensure_ascii=False),
                     "group": f"holdout/{c['id']}", "case_type": ct, "id": c["id"],
                     "rules": [f"{f.rule_id}/{f.severity}{'/hint' if f.placeholder_hint else ''}" for f in p.findings]})
    if problems:
        raise SystemExit("\n".join(problems))
    return rows


def dump(rows: list[dict]) -> str:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    rows = build()
    if args.check:
        same = OUT.exists() and OUT.read_text(encoding="utf-8") == dump(rows)
        print("同じ" if same else "違います（cases.py かプロンプトの組み立てが変わっています）")
        return 0 if same else 1
    OUT.write_text(dump(rows), encoding="utf-8")
    st = Counter(json.loads(r["completion"])["status"] for r in rows)
    print(f"{len(rows)} 件 -> {OUT}  （2026: {st[2026]} / 200: {st[200]}）")
    for k, v in sorted(Counter(r["case_type"] for r in rows).items()):
        print(f"  {k}: {v}")
    for r in rows:
        g = json.loads(r["completion"])
        print(f"  {r['id']:32s} {g['status']} {r['case_type']:12s} {','.join(r['rules']) or '-'}  {g['incident_ids']} {g['solution_sage_id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
