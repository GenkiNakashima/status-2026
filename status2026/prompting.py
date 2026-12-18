"""独自モデルへの入力（プロンプト）の組み立て。

学習データの生成（training/build_dataset.py）とランタイム（core.py）の両方が
この関数を使います。学習時と推論時でプロンプトの形が1文字でもずれると精度が落ちるため、
形式を変えるときは必ずここだけを直し、学習データを作り直してください。
"""
from __future__ import annotations

from typing import Any

PROMPT_VERSION = "status2026-v2"
OUTPUT_KEYS = ["status", "category", "incident_ids", "warning_quote", "solution_sage_id",
               "solution_quote", "fix_actions"]
CASE_TOKEN = "{{CASE}}"
MAX_SUBJECT_CHARS = 4000


def _get(f: Any, key: str):
    return f.get(key) if isinstance(f, dict) else getattr(f, key)


def build_prompt(phase: str, findings: list, subject: str, candidates: list[dict],
                 solution_sages: list[dict], categories: list[str]) -> str:
    lines = [f"### task\n{PROMPT_VERSION}", f"### phase\n{phase}", "### findings"]
    if findings:
        for f in findings:
            line_no = _get(f, "line")
            lines.append(
                f"- [{_get(f, 'category')}/{_get(f, 'severity')}] "
                f"L{line_no if line_no else '-'} {_get(f, 'message')} | {_get(f, 'excerpt')} | "
                f"placeholder_hint={'true' if _get(f, 'placeholder_hint') else 'false'}"
            )
    else:
        lines.append("- (none)")

    subject = (subject or "").strip()
    if len(subject) > MAX_SUBJECT_CHARS:
        subject = subject[:MAX_SUBJECT_CHARS] + "\n...(truncated)"
    lines.append("### subject\n" + (subject or "(empty)"))

    lines.append("### categories\n" + ", ".join(categories))
    lines.append("### incident_candidates")
    if candidates:
        # prompt_case は学習時の文（出典を確かめて reference_case を直したあとも、学習済みモデルの入力を変えないため）
        lines += [f"- {c['id']} | {c['short_label']} | {c.get('prompt_case') or c['reference_case']}" for c in candidates]
    else:
        lines.append("- (none)")
    lines.append("### solution_sages")
    lines += [f"- {s['id']} | {s['name']} | {s['theme']}" for s in solution_sages]
    lines.append(
        "### output\nJSON object with keys: " + ", ".join(OUTPUT_KEYS)
        + f"\nwarning_quote: 藤原道長（1013年・摂関政治準備期）の口調。社名は書かず {CASE_TOKEN} と書く"
    )
    return "\n".join(lines)


def _section(prompt: str, name: str) -> list[str]:
    """プロンプトの ### <name> の中身（行のリスト）。subject に同じ見出しが紛れても、最後に出てくるものを使う。"""
    head = f"\n### {name}\n"
    if head not in prompt:
        return []
    body = prompt.rsplit(head, 1)[1].split("\n### ", 1)[0]
    return [l for l in body.splitlines() if l.strip()]


def output_schema(prompt: str, all_categories: list[str]) -> dict:
    """構造化出力（vLLM の response_format: json_schema）に渡す JSON Schema。

    category・incident_ids・solution_sage_id を、プロンプトに書いた候補の中からしか選べないようにする。
    カテゴリを候補に限るのは、ルールが何か拾ったとき（findings があるとき）だけ。何も拾っていないときの categories は
    操作の種類から決めた目安で、正解がその外にあることがある（学習データの約3%）ので、全種類から選べるようにする。
    200 のときの null と空配列も通す。キーの順は学習データと同じ（OUTPUT_KEYS の順）。
    """
    has_findings = _section(prompt, "findings") not in ([], ["- (none)"])
    cats = [c.strip() for c in ", ".join(_section(prompt, "categories")).split(",") if c.strip()]
    if not has_findings or not cats:
        cats = list(all_categories)
    ids = [l[2:].split(" | ", 1)[0].strip() for l in _section(prompt, "incident_candidates")
           if l.startswith("- ") and l != "- (none)"]
    sages = [l[2:].split(" | ", 1)[0].strip() for l in _section(prompt, "solution_sages") if l.startswith("- ")]
    incident = {"type": "array", "maxItems": 3}
    incident["items"] = {"enum": ids} if ids else {"type": "string"}
    if not ids:
        incident["maxItems"] = 0
    props = {
        "status": {"enum": [200, 2026]},
        "category": {"enum": cats + [None]},
        "incident_ids": incident,
        "warning_quote": {"type": "string"},
        "solution_sage_id": {"enum": sages + [None]},
        "solution_quote": {"type": "string"},
        "fix_actions": {"type": "string"},
    }
    return {"type": "object", "properties": {k: props[k] for k in OUTPUT_KEYS}, "required": list(OUTPUT_KEYS),
            "additionalProperties": False}
