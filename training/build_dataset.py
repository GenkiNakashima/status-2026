# status2026: ignore-file  （学習データ用にわざと危険な例を含むため、Status 2026 の自動監査から外す）
"""学習データ（prompt / completion の JSONL）を作る・検証する。

  python training/build_dataset.py                 # seed_cases.py と augment.py から out/ 以下を作る
  python training/build_dataset.py --validate FILE # JSONLの形式・整合性チェック（Adaptionで増やしたデータにも使う）

出力（training/out/）:
  train.jsonl          学習用（AutoScientist / Adaption に上げる）。シード全件＋augment の学習側テンプレート
  eval.jsonl           v1 の評価用。**作り直さない**（既にあるファイルを残す。モデル同士を同じ問題で比べるため）
  eval_promptv2.jsonl  eval.jsonl と同じ150件（同じテンプレート・同じ中身）を、今のプロンプト組み立てと正解の決まりで作り直したもの
  eval_ai.jsonl        AIを使う意味が出るケースだけ（ルール反応・安全／ルール反応なし・危険）。学習と重ならない書き方（holdout）から作る
  split_manifest.json  どのテンプレートを評価用にしたかと、件数の内訳
  v1/                  v1 の train.jsonl などの控え（最初に一度だけ写す）
  seed.jsonl / heldout.jsonl  シードだけの旧形式（互換のため残している）

prompt はランタイムと同じ status2026.core / prompting の関数で組み立てるので、
学習時と推論時の入力がずれません。
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from status2026 import core, prompting  # noqa: E402
from seed_cases import CASES  # noqa: E402
import quotes as Q  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent / "out"
EMPTY_200 = {"status": 200, "category": None, "incident_ids": [], "warning_quote": "",
             "solution_sage_id": None, "solution_quote": "", "fix_actions": ""}
REQUIRED_HEADERS = ["### task", "### phase", "### findings", "### subject", "### categories",
                    "### incident_candidates", "### solution_sages", "### output"]
# v1 で評価用にしたテンプレート。v2 でも同じものを評価用に固定する（eval.jsonl と eval_promptv2.jsonl の中身をそろえる）
V1_EVAL_GROUPS = {
    "access/debug/django", "bulk_email_exposure/bulk_desc/operation/how1",
    "data_export_external/export_desc/operation/dest1", "external/pii_analytics/mixpanel",
    "injection/orm_raw/python", "injection/sql/java_jdbc", "other/risky_command/command/cmd5",
    "other/risky_command_2/command/cmd8", "permission_change/external_editor/operation/phrase1",
    "permission_change/external_editor/operation/phrase2", "permission_change/visibility_desc/operation/thing2",
    "public_share/share_unlabeled/operation/phrase1", "public_share/storage_cmd/command/cmd3",
    "public_share/storage_cmd/command/cmd4", "secret/db_password/yaml", "secret/google_maps/typescript",
    "secret/private_key/typescript", "weak_auth/default_password/compose",
}
EVAL_TARGET = 120  # カテゴリごとの枠の合計。テンプレート単位で丸ごと選ぶため、実際の評価用は約150件になる
SPLIT_SEED = 1013
FINDING_RE = re.compile(r"^- \[(\w+)/(high|medium|low)\] .*\| placeholder_hint=(true|false)$")
MAX_QUOTE_CHARS = 200


def prepare(case: dict) -> core.Prepared:
    if case["kind"] == "code":
        return core.prepare_code(case["code"], case.get("file_path"))
    if case["kind"] == "command":
        return core.prepare_command(case["command"])
    if case["kind"] == "mcp":
        return core.prepare_mcp_tool_call(case["tool_name"], case["tool_input"])
    return core.prepare_operation(**case["args"])


def completion_for(case: dict, prepared: core.Prepared) -> dict:
    exp = dict(case["expected"])
    if exp["status"] == 200:
        return dict(EMPTY_200)
    cand_ids = {c["id"] for c in prepared.candidates}
    sage_ids = {s["id"] for s in prepared.solution_sages}
    bad = [i for i in exp["incident_ids"] if i not in cand_ids]
    if bad:
        raise ValueError(f"incident_ids {bad} are not in candidates {sorted(cand_ids)}")
    if exp["solution_sage_id"] not in sage_ids:
        raise ValueError(f"solution_sage_id {exp['solution_sage_id']} is not in pool {sorted(sage_ids)}")
    for key in ("warning_quote", "solution_quote"):
        if core.foreign_company_mentioned(exp[key], []):
            raise ValueError(f"{key} に社名が直接書かれています。{prompting.CASE_TOKEN} を使ってください: {exp[key]}")
    return {k: exp.get(k) for k in prompting.OUTPUT_KEYS}


def make_row(case: dict) -> dict:
    prepared = prepare(case)
    completion = completion_for(case, prepared)
    return {"prompt": prepared.prompt(), "completion": json.dumps(completion, ensure_ascii=False)}


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps({"prompt": r["prompt"], "completion": r["completion"]}, ensure_ascii=False) + "\n")


def phase_of(case: dict) -> str:
    return "BUILD_TIME" if case["kind"] == "code" else "RUNTIME_ACTION"


def choose_eval_groups(aug_cases: list[dict], target: int = EVAL_TARGET) -> set[str]:
    """カテゴリごとの件数に比例した枠で、テンプレート（group）を丸ごと評価用に回す。"""
    sizes = Counter(c["group"] for c in aug_cases)
    topic = {c["group"]: c["topic"] for c in aug_cases}
    labels: dict[str, set] = {}
    for c in aug_cases:
        labels.setdefault(c["group"], set()).add(c["expected"]["status"])
    total = sum(sizes.values())
    rng = random.Random(SPLIT_SEED)
    chosen: set[str] = set()
    for cat in core.CATEGORIES:
        groups = sorted(g for g in sizes if topic[g] == cat and labels[g] == {200, 2026})  # 危険と安全の対があるものだけ
        if not groups:
            continue
        quota = target * sum(sizes[g] for g in sizes if topic[g] == cat) / total
        rng.shuffle(groups)
        got = 0
        for g in groups:
            if got >= quota * 0.85:
                break
            if got == 0 or got + sizes[g] <= quota * 1.35:
                chosen.add(g)
                got += sizes[g]
    return chosen


def stats_table(name: str, cases: list[dict]) -> str:
    st = Counter(c["expected"]["status"] for c in cases)
    ph = Counter(phase_of(c) for c in cases)
    ro = sum(1 for c in cases if c.get("rule_outside"))
    n = len(cases) or 1
    lines = [f"## {name}: {len(cases)} rows",
             f"- 2026: {st[2026]} ({st[2026] / n:.0%}) / 200: {st[200]} ({st[200] / n:.0%})",
             f"- BUILD_TIME: {ph['BUILD_TIME']} ({ph['BUILD_TIME'] / n:.0%}) / RUNTIME_ACTION: {ph['RUNTIME_ACTION']} ({ph['RUNTIME_ACTION'] / n:.0%})",
             f"- ルール外の2026: {ro} ({ro / n:.1%})",
             "", "| カテゴリ | 2026 | 200 | 計 |", "|---|---:|---:|---:|"]
    cat = Counter((c["topic"], c["expected"]["status"]) for c in cases)
    for k in core.CATEGORIES:
        lines.append(f"| {k} | {cat[(k, 2026)]} | {cat[(k, 200)]} | {cat[(k, 2026)] + cat[(k, 200)]} |")
    ct = Counter(c.get("case_type", "?") for c in cases)
    lines += ["", "| ケースの型 | 件数 |", "|---|---:|"]
    for k in ("ルール反応・危険", "ルール反応なし・危険", "ルール反応・安全", "ルール反応なし・安全"):
        lines.append(f"| {k} | {ct[k]} |")
    fam = Counter(c.get("family", "seed") for c in cases)
    lines += ["", "| 由来 | 件数 |", "|---|---:|"] + [f"| {k} | {v} |" for k, v in sorted(fam.items())]
    return "\n".join(lines)


def subject_of(prompt: str) -> str:
    return prompt.split("### subject", 1)[-1].split("### categories", 1)[0].strip()


def case_type_from_prompt(prompt: str, status: int) -> str:
    hit = bool(_findings(prompt))
    if status == 200:
        return "ルール反応・安全" if hit else "ルール反応なし・安全"
    return "ルール反応・危険" if hit else "ルール反応なし・危険"


def write_eval_jsonl(path: Path, rows: list[dict]) -> None:
    """評価用は group と case_type も残す（eval.py の内訳に使う。prompt / completion はそのまま）。"""
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps({k: r[k] for k in ("prompt", "completion", "group", "case_type") if k in r},
                                ensure_ascii=False) + "\n")


def seed_topic(case: dict) -> str:
    """シードの200は category を持たないので、2026側と同じ類型の名前を付ける（内訳の表示用）。"""
    exp = case["expected"]
    if exp.get("category"):
        return exp["category"]
    if case["kind"] == "operation":
        return core.OP_DEFAULT_CATEGORY.get(case["args"]["operation_type"], "other")
    text = case.get("code", "")
    if "webhook" in text.lower():
        return "external_integration"
    if "SELECT" in text:
        return "injection"
    return "secret_hardcoded"


def build() -> int:
    import shutil

    from augment import AI_VALUE_TYPES, CASES as AUG_CASES  # 生成と整合性チェックはここで走る

    OUT_DIR.mkdir(exist_ok=True)
    v1_dir = OUT_DIR / "v1"
    if not v1_dir.exists() and (OUT_DIR / "train.jsonl").exists():
        v1_dir.mkdir()
        for name in ("train.jsonl", "eval.jsonl", "split_manifest.json"):
            if (OUT_DIR / name).exists():
                shutil.copy2(OUT_DIR / name, v1_dir / name)

    # --- 旧形式（シードだけ）
    seed_rows = [make_row(c) for c in CASES]
    write_jsonl(OUT_DIR / "seed.jsonl", [r for i, r in enumerate(seed_rows) if i % 5 != 4])
    write_jsonl(OUT_DIR / "heldout.jsonl", [r for i, r in enumerate(seed_rows) if i % 5 == 4])

    # --- 学習用 / 評価用
    seeds = [dict(c, group=f"seed/{i:02d}", topic=seed_topic(c), rule_outside=False, family="seed",
                  case_type=case_type_from_prompt(prepare(c).prompt(), c["expected"]["status"]))
             for i, c in enumerate(CASES)]
    missing = V1_EVAL_GROUPS - {c["group"] for c in AUG_CASES}
    if missing:
        raise RuntimeError(f"v1 の評価用テンプレートが見つかりません: {sorted(missing)}")
    eval_cases = [c for c in AUG_CASES if c["group"] in V1_EVAL_GROUPS]
    held = [c for c in AUG_CASES if c.get("holdout") == "eval_ai"]
    ai_cases = [c for c in held if c["case_type"] in AI_VALUE_TYPES]
    train_cases = seeds + [c for c in AUG_CASES if c["group"] not in V1_EVAL_GROUPS and not c.get("holdout")]

    def rows_of(cases):
        return [dict(make_row(c), group=c["group"], case_type=c.get("case_type", "")) for c in cases]

    train_rows, eval_rows, ai_rows = rows_of(train_cases), rows_of(eval_cases), rows_of(ai_cases)

    # eval.jsonl（v1）と同じ問題か：subject の集まりが一致すること
    v1_eval = OUT_DIR / "eval.jsonl"
    if v1_eval.exists():
        v1_subjects = Counter(subject_of(json.loads(l)["prompt"]) for l in v1_eval.read_text(encoding="utf-8").splitlines() if l.strip())
        if v1_subjects != Counter(subject_of(r["prompt"]) for r in eval_rows):
            raise RuntimeError("eval_promptv2.jsonl の中身が eval.jsonl（v1）と一致しません")
    else:
        print("注意: out/eval.jsonl（v1）がないので、同じ問題かの確認を飛ばしました")

    # 漏れのチェック：テンプレート・プロンプト・中身（subject）が学習用と評価用で重ならない
    train_groups = {r["group"] for r in train_rows}
    for name, rows in (("eval_promptv2", eval_rows), ("eval_ai", ai_rows)):
        if train_groups & {r["group"] for r in rows}:
            raise RuntimeError(f"同じテンプレートが学習用と {name} の両方に入っています")
        subj = {subject_of(r["prompt"]) for r in rows}
        dup = [r for r in train_rows if subject_of(r["prompt"]) in subj]
        if dup:
            raise RuntimeError(f"{name} と同じ中身（subject）が学習用に {len(dup)} 件あります: {dup[0]['group']}")

    rng = random.Random(SPLIT_SEED)
    rng.shuffle(train_rows)
    # 評価用は学習用の件数に左右されないよう、それぞれ別の乱数で並べる（学習データを足しても、評価の並び＝保存済みの評価結果の番号が変わらない）
    for name, rows in (("eval_promptv2", eval_rows), ("eval_ai", ai_rows)):
        rows.sort(key=lambda r: r["prompt"])
        random.Random(f"{SPLIT_SEED}:{name}").shuffle(rows)
    write_jsonl(OUT_DIR / "train.jsonl", train_rows)
    write_eval_jsonl(OUT_DIR / "eval_promptv2.jsonl", eval_rows)
    write_eval_jsonl(OUT_DIR / "eval_ai.jsonl", ai_rows)

    report = "\n\n".join([stats_table("train.jsonl", train_cases), stats_table("eval_promptv2.jsonl", eval_cases),
                           stats_table("eval_ai.jsonl", ai_cases)])
    manifest = {
        "train_rows": len(train_rows), "eval_promptv2_rows": len(eval_rows), "eval_ai_rows": len(ai_rows),
        "eval_groups": sorted(V1_EVAL_GROUPS),
        "eval_ai_groups": sorted({c["group"] for c in ai_cases}),
        "holdout_dropped": len(held) - len(ai_cases),
        "train_groups": sorted({c["group"] for c in train_cases}),
        "report_markdown": report,
    }
    (OUT_DIR / "split_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                                 encoding="utf-8")
    print(report)
    print(f"\ntrain: {len(train_rows)} / eval_promptv2: {len(eval_rows)} / eval_ai: {len(ai_rows)}"
          f"（holdout のうち AIの意味が出ない {len(held) - len(ai_cases)} 件は使わない） -> {OUT_DIR}")
    return 0


def _findings(prompt: str) -> list[tuple[str, str, bool]]:
    block = prompt.split("### findings", 1)[-1].split("### subject", 1)[0]
    out = []
    for line in block.strip().splitlines():
        m = FINDING_RE.match(line.strip())
        if m:
            out.append((m.group(1), m.group(2), m.group(3) == "true"))
    return out


def validate(path: Path) -> int:
    errors = 0
    seen: set[str] = set()

    def err(n: int, msg: str) -> None:
        nonlocal errors
        print(f"L{n}: {msg}")
        errors += 1

    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            prompt, completion = row["prompt"], json.loads(row["completion"])
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            err(n, f"行またはcompletionがJSONとして読めません ({e})")
            continue
        if prompt in seen:
            err(n, "同じpromptが重複しています")
        seen.add(prompt)
        missing = [h for h in REQUIRED_HEADERS if h not in prompt]
        if missing:
            err(n, f"promptの見出しが足りません {missing}")
        if not isinstance(completion, dict) or set(completion) != set(prompting.OUTPUT_KEYS):
            err(n, f"completionのキーが違います {sorted(completion) if isinstance(completion, dict) else completion}")
            continue
        status = completion["status"]
        if status not in (200, 2026):
            err(n, "statusは200か2026にしてください")
            continue
        findings = _findings(prompt)
        if status == 200:
            if completion != EMPTY_200:
                err(n, "200の行は EMPTY_200 と同じ形にしてください")
            if any(sev == "high" and not hint for _, sev, hint in findings):
                err(n, "ルールが high かつ placeholder_hint=false を出しているのに 200 です（実行時は2026に引き上げられます）")
            continue
        # --- 2026
        if completion["category"] not in core.CATEGORIES:
            err(n, f"category が core.CATEGORIES にありません: {completion['category']}")
        if not isinstance(completion["incident_ids"], list):
            err(n, "incident_ids はリストにしてください")
        else:
            cand_block = prompt.split("### incident_candidates", 1)[-1].split("### solution_sages", 1)[0]
            for iid in completion["incident_ids"]:
                if f"- {iid} |" not in cand_block:
                    err(n, f"incident_ids の {iid} がpromptの候補にありません（事例を捏造しています）")
        sages_block = prompt.split("### solution_sages", 1)[-1].split("### output", 1)[0]
        if f"- {completion['solution_sage_id']} |" not in sages_block:
            err(n, "solution_sage_id がpromptの解決役の候補にありません")
        for key in ("warning_quote", "solution_quote", "fix_actions"):
            if not isinstance(completion[key], str) or not completion[key].strip():
                err(n, f"{key} が空です")
        for key, kind in (("warning_quote", "warning"), ("solution_quote", "solution")):
            text = completion[key] or ""
            if core.foreign_company_mentioned(text, []):
                err(n, f"{key} に社名が直接書かれています（{prompting.CASE_TOKEN} を使う）")
            for p in Q.quote_problems(text, kind):
                err(n, f"{key}: {p}")
    print("OK" if errors == 0 else f"{errors} 件のエラー")
    return 1 if errors else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--validate", type=Path)
    args = ap.parse_args()
    sys.exit(validate(args.validate) if args.validate else build())
