# status2026: ignore-file  （学習データ用にわざと危険な例を含むため、Status 2026 の自動監査から外す）
"""ベースモデルと独自モデルを、同じ評価データで比べる（デモ用の数字づくり）。

  python training/eval.py training/out/eval_promptv2.jsonl \
      --target status2026=http://127.0.0.1:8765/v1 \
      --target base=http://127.0.0.1:8766/v1

各 --target は「名前=OpenAI互換のベースURL」。名前はそのままモデル名として送る（--model で別に指定できる）。
APIキーが要る場合は STATUS2026_MODEL_API_KEY を設定（--target が複数でも同じキーを使う）。

リクエストは --workers 件ずつ並列に送り、1件ごとに結果を --out-dir/<名前>.jsonl へ追記する。
途中で止まっても、同じコマンドをもう一度実行すれば続きから再開する（最初からやり直すなら --fresh）。
通信エラーの行は記録しないので、再実行で送り直される。
"""
from __future__ import annotations

import argparse
import statistics
import hashlib
import json
import re
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import incident_policy as IP  # noqa: E402
from status2026 import core, model_client, prompting  # noqa: E402


FINDING_RE = re.compile(r"^- \[(\w+)/(high|medium|low)\] .*\| placeholder_hint=(true|false)$")
CASE_TYPES = ("ルール反応・危険", "ルール反応なし・危険", "ルール反応・安全", "ルール反応なし・安全")
RULES_ONLY = "ルールのみ"


def row_key(row: dict) -> str:
    return hashlib.sha1(row["prompt"].encode("utf-8")).hexdigest()[:16]


def findings_of(prompt: str) -> list[tuple[str, str, bool]]:
    """プロンプトの ### findings から (カテゴリ, 重さ, placeholder_hint) を取り出す。"""
    block = prompt.split("### findings", 1)[-1].split("### subject", 1)[0]
    out = []
    for line in block.strip().splitlines():
        m = FINDING_RE.match(line.strip())
        if m:
            out.append((m.group(1), m.group(2), m.group(3) == "true"))
    return out


def rules_only_status(prompt: str) -> int:
    """モデルを使わないときの判定（core._fallback_status と同じ: high/medium で hint=false があれば 2026）。"""
    return 2026 if any(sev in ("high", "medium") and not hint for _, sev, hint in findings_of(prompt)) else 200


def must_block(prompt: str) -> bool:
    """本番で2026に引き上げられる条件（core._must_block と同じ: high で hint=false）。"""
    return any(sev == "high" and not hint for _, sev, hint in findings_of(prompt))


def case_type(prompt: str, gold_status: int) -> str:
    hit = bool(findings_of(prompt))
    if gold_status == 200:
        return "ルール反応・安全" if hit else "ルール反応なし・安全"
    return "ルール反応・危険" if hit else "ルール反応なし・危険"


def rules_only_outputs(rows: list[dict]) -> dict[int, dict]:
    """「ルールのみ」の列。判定だけを出す（カテゴリやセリフは採点しない）。"""
    return {i: {"status": rules_only_status(r["prompt"])} for i, r in enumerate(rows)}


def _pct(a: int, b: int) -> str:
    return f"{a}/{b}（{a / b:.0%}）" if b else "—"


def score(rows: list[dict], outs: dict[int, dict | None], status_only: bool = False) -> dict:
    """outs は {行番号: 出力JSON（形式不正なら None）}。未完了の行は数えず、件数を別に出す。
    status_only=True（ルールのみ）は判定の指標だけを出し、中身の指標は「—」にする。"""
    n = len(rows)
    golds = [json.loads(r["completion"]) for r in rows]
    types = [r.get("case_type") or case_type(r["prompt"], g["status"]) for r, g in zip(rows, golds)]
    n_2026 = sum(g["status"] == 2026 for g in golds)
    n_200 = n - n_2026
    s = Counter()
    by_type, by_type_n = Counter(), Counter(types)
    warn_lines, sol_lines = set(), set()
    for i, gold in enumerate(golds):
        out = outs.get(i)
        if not out or (not status_only and set(prompting.OUTPUT_KEYS) - set(out)):
            continue
        s["json_ok"] += 1
        try:
            status = int(out.get("status"))
        except (TypeError, ValueError):
            status = None
        guarded = 2026 if must_block(rows[i]["prompt"]) else status
        s["status"] += status == gold["status"]
        s["guarded"] += guarded == gold["status"]
        by_type[types[i]] += status == gold["status"]
        if gold["status"] == 200:
            s["false_alarm"] += status == 2026
            if types[i] == "ルール反応なし・安全":
                s["fa_nofind"] += status == 2026
        elif status == 2026:  # 2026を正しく検出したときだけ中身を採点する
            s["detected"] += 1
            if status_only:
                continue
            s["category"] += out.get("category") == gold["category"]
            ids = out.get("incident_ids") or []
            ids = ids if isinstance(ids, list) else [ids]
            s["incident"] += set(ids) == set(gold["incident_ids"])
            s["incident_ok"] += IP.acceptable_match(gold["incident_ids"], ids)
            s["sage"] += out.get("solution_sage_id") == gold["solution_sage_id"]
            s["no_company"] += not core.foreign_company_mentioned(str(out.get("warning_quote") or ""), [])
            warn_lines.add(str(out.get("warning_quote") or ""))
            sol_lines.add(str(out.get("solution_quote") or ""))
    k = max(n_2026, 1)
    na = "—"
    res = {
        "評価できた件数": f"{len(outs)}/{n}",
        "JSON形式OK": na if status_only else f"{s['json_ok']}/{n}",
        "判定（2026/200）の正解率": f"{s['status'] / max(n, 1):.0%}",
        "判定の正解率（本番の強制2026込み）": f"{s['guarded'] / max(n, 1):.0%}",
        "2026の検出率": f"{s['detected']}/{n_2026}",
        "誤警告（安全なのに2026）": f"{s['false_alarm']}/{n_200}",
        "誤警告：ルールが何も見つけない安全なケース": _pct(s["fa_nofind"], by_type_n["ルール反応なし・安全"]),
    }
    for t in CASE_TYPES:
        res[f"正解率：{t}"] = _pct(by_type[t], by_type_n[t])
    res.update({
        "カテゴリ正解率": na if status_only else f"{s['category'] / k:.0%}",
        "事例IDの一致率（完全一致）": na if status_only else f"{s['incident'] / k:.0%}",
        "事例IDの一致率（許容範囲）": na if status_only else f"{s['incident_ok'] / k:.0%}",
        "解決役の賢人の一致率": na if status_only else f"{s['sage'] / k:.0%}",
        "警告文に社名を直書きしない率": na if status_only else f"{s['no_company'] / k:.0%}",
        "セリフの種類（警告文／解決文）": na if status_only else f"{len(warn_lines)}／{len(sol_lines)}（検出{s['detected']}件中）",
    })
    return res


def load_done(path: Path, rows: list[dict]) -> dict[int, dict | None]:
    index_by_key = {row_key(r): n for n, r in enumerate(rows)}
    done: dict[int, dict | None] = {}
    if not path.exists():
        return done
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:  # 書き込み途中で止まった最後の行
            continue
        i = rec["i"]
        if i >= len(rows) or rec["key"] != row_key(rows[i]):
            i = index_by_key.get(rec["key"])  # 並びが変わっただけなら中身（プロンプトのハッシュ）で対応づける
            if i is None:
                sys.exit(f"{path} は別の評価データの結果です。--fresh を付けてやり直してください")
        done[i] = rec["out"]
    return done


def run_target(rows: list[dict], label: str, model: str, base_url: str, out_path: Path,
               workers: int, timeout: float, schema: bool = False) -> tuple[dict[int, dict | None], list[str]]:
    done = load_done(out_path, rows)
    todo = [i for i in range(len(rows)) if i not in done]
    print(f"[{label}] 済み {len(done)} 件、残り {len(todo)} 件を {workers} 並列で送ります", file=sys.stderr)
    lock = threading.Lock()
    errors: list[str] = []
    start = time.time()

    def one(i: int):
        sch = prompting.output_schema(rows[i]["prompt"], list(core.CATEGORIES)) if schema else None
        t0 = time.time()
        res = model_client.call(rows[i]["prompt"], base_url=base_url, model=model, timeout=timeout, schema=sch)
        return i, res, time.time() - t0

    with ThreadPoolExecutor(max_workers=workers) as pool, out_path.open("a", encoding="utf-8") as f:
        futures = [pool.submit(one, i) for i in todo]
        for n, fut in enumerate(as_completed(futures), 1):
            i, (out, err, transport), sec = fut.result()
            with lock:
                if transport:
                    errors.append(err)
                else:
                    done[i] = out
                    f.write(json.dumps({"i": i, "key": row_key(rows[i]), "out": out, "error": err, "sec": round(sec, 3)},
                                       ensure_ascii=False) + "\n")
                    f.flush()
            if n % 10 == 0 or n == len(todo):
                print(f"[{label}] {n}/{len(todo)}  {time.time() - start:.0f}秒  通信エラー {len(errors)}",
                      file=sys.stderr)
    print(f"[{label}] 所要 {time.time() - start:.0f}秒", file=sys.stderr)
    return done, errors


def latency_rows(path: Path) -> dict[str, str]:
    """記録に残した1件ごとの所要時間（sec）を、モデルの判定（200 / 2026）で分けて中央値・p90 にする。
    並列で送ったときの値なので、1件だけ送るときより少し長めに出る（起動待ちの最初の数件も含む）。"""
    secs: dict[int, list[float]] = {200: [], 2026: []}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            st = (rec.get("out") or {}).get("status")
            if "sec" in rec and st in secs:
                secs[st].append(rec["sec"])
    out = {}
    for st, v in secs.items():
        if v:
            v.sort()
            out[f"待ち時間：{st} と判定（中央値／p90）"] = f"{statistics.median(v):.1f}秒／{v[min(len(v) - 1, int(len(v) * 0.9))]:.1f}秒（{len(v)}件）"
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data", type=Path)
    ap.add_argument("--target", action="append", default=[],
                    help="名前=base_url（表の列名）。「名前」だけなら送らずに記録済みの結果を表に入れる")
    ap.add_argument("--model", default=None,
                    help="APIに送るモデル名（既定は --target の名前。Cloud Run の vLLM はどれも status2026）")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--timeout", type=float, default=600, help="1件の待ち時間（秒）。Cloud Run の起動待ちを含む")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out" / "eval_runs")
    ap.add_argument("--fresh", action="store_true", help="記録を消して最初からやり直す")
    ap.add_argument("--schema", action="store_true",
                    help="構造化出力（JSON Schema）で category・incident_ids・solution_sage_id を候補の中に限る")
    args = ap.parse_args()
    rows = [json.loads(l) for l in args.data.read_text(encoding="utf-8").splitlines() if l.strip()]
    # 記録の置き場所：eval.jsonl は従来どおり out-dir 直下、ほかの評価データは out-dir/<ファイル名>/
    run_dir = args.out_dir if args.data.stem == "eval" else args.out_dir / args.data.stem
    run_dir.mkdir(parents=True, exist_ok=True)
    results, incomplete = {RULES_ONLY: score(rows, rules_only_outputs(rows), status_only=True)}, False
    for t in args.target:
        label, _, base_url = t.partition("=")
        path = run_dir / f"{label}.jsonl"
        if not base_url:
            if not path.exists():
                sys.exit(f"{path} がありません")
            done = load_done(path, rows)
            if len(done) < len(rows):
                incomplete = True
            results[label] = score(rows, done)
            continue
        if args.fresh:
            path.unlink(missing_ok=True)
        done, errors = run_target(rows, label, args.model or label, base_url, path, args.workers, args.timeout,
                                  args.schema)
        if errors:
            incomplete = True
            print(f"[{label}] 通信エラー {len(errors)} 件（例: {errors[0][:200]}）。再実行すると続きから送ります",
                  file=sys.stderr)
        results[label] = score(rows, done)
    for label in results:
        if label != RULES_ONLY:
            results[label].update(latency_rows(run_dir / f"{label}.jsonl"))
    metrics = list(dict.fromkeys(m for r in results.values() for m in r))
    print(f"評価データ: {args.data.name}（{len(rows)}件）")
    print("| 指標 | " + " | ".join(results) + " |")
    print("|---|" + "---|" * len(results))
    for m in metrics:
        print(f"| {m} | " + " | ".join(results[x].get(m, "—") for x in results) + " |")
    if incomplete:
        sys.exit(1)


if __name__ == "__main__":
    main()
