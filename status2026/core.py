"""Status 2026 の判定コア。

流れ: ルールで一次検出 → 独自モデル（Adaptionで学習）が文脈を見て 2026 / 200 を判定し、
事例表の候補から該当事例を選び、藤原道長の警告・解決役の賢人の知恵・具体的な修正アクションを書く
→ 社名・公表時期・出典は事例表から差し込む。

安全のための決まり:
  1. 事例の社名・日付・出典は必ず incidents.json（verified=true）から取る。モデルには候補IDを選ばせるだけ。
     モデルの文に、選んだ事例以外の社名が書かれていたら、その文は使わず予備の文に差し替える。
  2. 高リスクのルール検出（本番キー、一般公開など）は、モデルが 200 と言っても 2026 に引き上げる。
"""
from __future__ import annotations

import json
import os
import re
import shlex
import zlib
from dataclasses import dataclass
from pathlib import Path

from . import model_client, prompting, rules

DATA_DIR = Path(__file__).parent / "data"
STATUS_OK_MESSAGE = "✅ Status: 200 OK（2026年インシデントパターン未検出）"
NO_CASE_TEXT = "数多の家々"
MAX_CASES = 3

CATEGORIES: dict[str, dict] = {
    "secret_hardcoded": {
        "label": "APIキー・秘密情報の平文埋め込み", "solution_sages": ["seimei", "murasaki"],
        "fix": "キーを環境変数（本番はSecret Manager）から読み込む形に変えて直書きを削除し、すでにコミット・共有したキーは失効させて再発行する",
    },
    "access_control": {
        "label": "テスト設定・アクセス制御の不備", "solution_sages": ["murasaki", "seimei"],
        "fix": "`DEBUG` などのテスト用設定を環境変数で切り替えて本番では無効化し、認証ミドルウェアと許可リストでアクセスできる相手を限定する",
    },
    "injection": {
        "label": "SQLインジェクション・コマンドインジェクション", "solution_sages": ["seimei"],
        "fix": "パラメータ化クエリに置き換え、シェルを経由せず引数を配列で渡す。入力値は許可した形式だけ受け付ける",
    },
    "weak_auth": {
        "label": "弱い認証・既定パスワード", "solution_sages": ["seimei", "murasaki"],
        "fix": "既定パスワードを削除し、ハッシュ化した資格情報をSecret Manager等で管理。管理機能に多要素認証とログイン試行回数の制限を入れる",
    },
    "external_integration": {
        "label": "外部SaaS・Webhook連携（外戚）からの侵食", "solution_sages": ["sweyn", "seimei"],
        "fix": "Webhookは署名を検証し、外部サービスに渡すデータは識別子など最小限にする。連携先に預けたデータの種類と保存期間を棚卸しする",
    },
    "public_share": {
        "label": "共有リンク・ストレージの一般公開", "solution_sages": ["murasaki"],
        "fix": "相手を指定して権限を付与し、有効期限を設定する。外部に渡すなら不要な項目を除いたファイルを用意する",
    },
    "permission_change": {
        "label": "公開範囲・権限の変更", "solution_sages": ["murasaki"],
        "fix": "公開範囲を広げる前に中身（履歴を含む）を確認し、秘密情報を削除・再発行する。不要なら公開しない",
    },
    "bulk_email_exposure": {
        "label": "一斉送信での宛先露出", "solution_sages": ["murasaki"],
        "fix": "To/CCに顧客を並べず、BCCかメール配信ツールで個別に送る。送信前に宛先欄の件数を確認する",
    },
    "data_export_external": {
        "label": "顧客データの外部持ち出し（外戚への預け入れ）", "solution_sages": ["sweyn", "murasaki"],
        "fix": "渡す項目を最小限にし（仮名化・ハッシュ化）、承認済みの経路だけで送る。委託先での保存期間と削除方法を取り決める",
    },
    "other": {
        "label": "その他の危険な操作", "solution_sages": ["murasaki"],
        "fix": "操作の対象・公開範囲・相手を確認し、必要最小限の範囲で実行する",
    },
}

PHASE_LABEL = {"BUILD_TIME": "BUILD_TIME (開発時コード監査)", "RUNTIME_ACTION": "RUNTIME_ACTION (操作時アクション監査)"}


def _load(name: str) -> dict:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


_INCIDENT_DATA = _load("incidents.json")["incidents"]
INCIDENTS: list[dict] = [i for i in _INCIDENT_DATA if i.get("verified")]
INCIDENTS_BY_ID = {i["id"]: i for i in INCIDENTS}
ALL_COMPANY_NAMES: dict[str, set[str]] = {i["id"]: set(i.get("names", [])) | {i["company"]} for i in _INCIDENT_DATA}

_SAGE_DATA = _load("sages.json")
SAGES: dict[str, dict] = {s["id"]: s for s in _SAGE_DATA["sages"]}
WARNING_SAGE = SAGES[_SAGE_DATA["warning_sage"]]


def candidates_for(categories: list[str], limit: int = 5) -> list[dict]:
    """事例の候補。ルールが何も見つけない（分類が空）ときは、どの類型か決められないので確認済みの事例すべてを渡す。
    学習データ（training/）も本番も、この関数で候補を作る。"""
    if not categories:
        return list(INCIDENTS)
    out: list[dict] = []
    for cat in categories:
        for inc in INCIDENTS:
            if cat in inc["categories"] and inc not in out:
                out.append(inc)
    return out[:limit]


SOLUTION_SAGE_IDS = ["murasaki", "seimei", "sweyn"]


def solution_pool(categories: list[str]) -> list[dict]:
    """解決役の候補。分類が空（ルールの検出なし）のときは、どの類型か決められないので解決役の賢人全員を候補にする。"""
    if not categories:
        return [SAGES[i] for i in SOLUTION_SAGE_IDS]
    ids: list[str] = []
    for cat in categories:
        for sid in CATEGORIES.get(cat, CATEGORIES["other"])["solution_sages"]:
            if sid not in ids:
                ids.append(sid)
    return [SAGES[i] for i in (ids or CATEGORIES["other"]["solution_sages"])]


def foreign_company_mentioned(text: str, allowed_ids: list[str]) -> bool:
    """選んだ事例以外の社名（事例表に載っている名前）が文に含まれていれば True。"""
    allowed = set().union(*(ALL_COMPANY_NAMES.get(i, set()) for i in allowed_ids)) if allowed_ids else set()
    for names in ALL_COMPANY_NAMES.values():
        for name in names - allowed:
            if name and name in text:
                return True
    return False


# 事例の具体的な出来事に触れる言い回しと、その言い回しが事実に合う事例。
# カードに並ぶ社名（{{CASE}}）が、すべてこの組に入るときだけ、その文を残す（入らなければ一般的な言い方に直す）。
# 例：コマツは設定の不備で、攻撃を受けたわけではない。楽天証券（年代・性別など）・日経（変換済みのメール・電話、性別、生年月）・
# Francfranc（流出の可能性）に「名簿が流れた」は言い過ぎ。アサヒはパスワードの弱点を突かれたので「盗まれた」とは言えない
# （各社の公表資料・会見で確かめた内容。incidents.json の source_url / source_note）
EVENT_PHRASES = [
    (r"合言葉を盗まれ", set()),  # どの事例にも当てはまらない（アサヒは「パスワードの弱点を突かれた」）
    (r"本番の蔵まで入られ|本殿まで攻め込まれ|本番の鍵を取られ|が突かれた", {"zozo-devenv-2026"}),
    (r"管理の座を奪われ|商いまで止まっ", {"asahi-2025"}),
    (r"他の者の名や連絡先まで見え|名簿が見え", {"komatsu-2026"}),
    (r"共有の札", {"unitedarrows-2026"}),
    (r"連携の鍵", {"karte-plaid-2026"}),
    (r"名簿が流れ|客の素性が漏れ", {"zozo-karte-2026"}),  # 会員ID・年齢・性別・郵便番号、一部はメール・電話も
    (r"宛先が流れ", {"arara-2026"}),
]
# 出来事を言い切る動詞。上の言い回しに当たらない文でこれを含み、{{CASE}} があるものは、確かめようがないので一般的な言い方に直す
EVENT_VERB_RE = re.compile(r"突かれ|晒され|攻め込まれ|破られ|盗まれ|奪われ|取られ|抜かれ|持ち出され|入られ|流れ|漏れ|"
                           r"止まっ|襲われ|侵され|狙われ|乗っ取られ|攻められ|暴かれ")
GENERIC_CASE_SENTENCE = "{{CASE}}の例を、他人事と思うでない。"


def fix_event_sentences(text: str, case_ids: list[str]) -> str:
    """{{CASE}} を含む文のうち、選んだ事例の実際の内容と合わない出来事に触れている文を、一般的な言い方に直す。"""
    if not text or prompting.CASE_TOKEN not in text:
        return text
    ids = set(case_ids or [])
    out = []
    for sent in re.split(r"(?<=[。！？])", text):
        if prompting.CASE_TOKEN in sent:
            allowed = next((ok for pat, ok in EVENT_PHRASES if re.search(pat, sent)), None)
            if allowed is not None:
                fits = bool(ids) and ids <= allowed
            else:
                fits = not EVENT_VERB_RE.search(sent)
            if not fits:
                sent = GENERIC_CASE_SENTENCE if GENERIC_CASE_SENTENCE not in "".join(out) else ""
        out.append(sent)
    return "".join(out)


@dataclass
class Prepared:
    phase: str
    findings: list
    subject: str
    categories: list[str]
    candidates: list[dict]
    solution_sages: list[dict]

    def prompt(self) -> str:
        return prompting.build_prompt(self.phase, self.findings, self.subject,
                                      self.candidates, self.solution_sages, self.categories)


def _ordered_categories(findings: list) -> list[str]:
    cats: list[str] = []
    for f in sorted(findings, key=lambda f: -rules.SEVERITY_ORDER[f.severity]):
        if f.category not in cats:
            cats.append(f.category)
    return cats


def _prepare(phase: str, findings: list, subject: str, default_categories: list[str]) -> Prepared:
    cats = _ordered_categories(findings) or default_categories
    return Prepared(phase, findings, subject, cats, candidates_for(cats), solution_pool(cats))


def prepare_code(code: str, file_path: str | None = None) -> Prepared:
    findings = rules.scan_code(code, file_path)
    header = f"file: {file_path}\n" if file_path else ""
    return _prepare("BUILD_TIME", findings, header + rules.mask_text(code), [])


def prepare_file(path: str, content: str | None) -> Prepared:
    """画面から置くファイル（ブラウザ拡張のコミット・Gist）。prepare_code に、ファイル名だけで危ないもの（.env など）と、
    個人の連絡先の一覧（メールアドレス・電話番号が合わせて3件以上なら high）と、ランダムな秘密の値の直書き（high）の検出を足す。
    content が None（画像などテキストでないもの）のときは、ファイル名だけを見る。"""
    findings = rules.scan_filename(path)
    if content is not None:
        findings += rules.scan_code(content, path) + rules.scan_pii_list(content) + rules.scan_random_secret(content)
    body = rules.mask_text(content) if content is not None else "(テキストでないファイル)"
    return _prepare("BUILD_TIME", findings, f"file: {path}\n" + body, [])


OP_DEFAULT_CATEGORY = {
    "share_link": "public_share", "permission_change": "permission_change",
    "bulk_email": "bulk_email_exposure", "data_export": "data_export_external",
}


def prepare_operation(operation_type: str, description: str, target: str = "", audience: str = "",
                      recipients: list[str] | None = None, data_fields: list[str] | None = None,
                      destination: str = "") -> Prepared:
    findings = rules.scan_operation(operation_type, description, target, audience,
                                    recipients, data_fields, destination)
    parts = [f"operation_type: {operation_type}", f"description: {description}"]
    if target:
        parts.append(f"target: {target}")
    if audience:
        parts.append(f"audience: {audience}")
    if recipients:
        domains = sorted({r.split("@")[-1] for r in recipients if "@" in r})
        parts.append(f"visible_recipients: {len(recipients)}件 (domains: {', '.join(domains)})")
    if data_fields:
        parts.append("data_fields: " + ", ".join(data_fields))
    if destination:
        parts.append(f"destination: {destination}")
    default = [OP_DEFAULT_CATEGORY.get(operation_type, "other")]
    return _prepare("RUNTIME_ACTION", findings, rules.mask_text("\n".join(parts)), default)


def prepare_command(command: str) -> Prepared:
    findings = rules.scan_command(command)
    return _prepare("RUNTIME_ACTION", findings, "shell_command: " + rules.mask_text(command), ["other"])


# ---------------------------------------------------------------- 判定

def _text(value, limit: int) -> str | None:
    if isinstance(value, list):
        value = "、".join(str(v) for v in value if v)
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip().strip("「」\"").strip()[:limit]


def _validate(out: dict | None, prepared: Prepared) -> dict | None:
    if not isinstance(out, dict):
        return None
    try:
        status = int(out.get("status"))
    except (TypeError, ValueError):
        return None
    if status not in (200, 2026):
        return None
    cand_ids = [c["id"] for c in prepared.candidates]
    raw_ids = out.get("incident_ids")
    if isinstance(raw_ids, str):
        raw_ids = [raw_ids]
    ids: list[str] = []
    for i in raw_ids if isinstance(raw_ids, list) else []:
        if i in cand_ids and i not in ids:  # 候補にないID（捏造）は捨てる
            ids.append(i)
    sage_ids = {s["id"] for s in prepared.solution_sages}
    return {
        "status": status,
        "category": out.get("category") if out.get("category") in CATEGORIES else None,
        "incident_ids": ids[:MAX_CASES],
        "solution_sage_id": out.get("solution_sage_id") if out.get("solution_sage_id") in sage_ids else None,
        "warning_quote": _text(out.get("warning_quote"), 200),
        "solution_quote": _text(out.get("solution_quote"), 200),
        "fix_actions": _text(out.get("fix_actions"), 600),
    }


def _fallback_status(findings: list) -> int:
    blocking = [f for f in findings if f.severity in ("high", "medium") and not f.placeholder_hint]
    return 2026 if blocking else 200


def _must_block(findings: list) -> bool:
    return any(f.severity == "high" and not f.placeholder_hint for f in findings)


def _pick(quotes: dict, category: str, seed: str) -> str:
    bank = quotes.get(category) or quotes["_default"]
    return bank[zlib.crc32(seed.encode("utf-8")) % len(bank)]


def incident_line(cases: list[dict], category: str) -> str:
    if not cases:
        return f"{CATEGORIES.get(category, CATEGORIES['other'])['label']} 類型"
    names = " / ".join(c["short_label"] for c in cases)
    years = sorted({c["date"][:4] for c in cases if c.get("date")})
    year_text = years[0] if len(years) == 1 else f"{years[0]}〜{years[-1]}"
    return f"{names} 類型（{year_text}年公表）"


def output_schema(prepared: Prepared) -> dict:
    return prompting.output_schema(prepared.prompt(), list(CATEGORIES))


def run(prepared: Prepared, call_model: bool = True) -> dict:
    raw = None
    error = ""
    if call_model:
        raw = model_client.generate(prepared.prompt(), schema=output_schema(prepared))
        error = model_client.LAST_ERROR or "invalid output"
    return finish(prepared, raw, error if call_model else None)


def finish(prepared: Prepared, raw: dict | None, model_error: str | None = None) -> dict:
    """モデルの出力（なければ None）から結果を組み立てる。model_error は、モデルを呼んだが使えなかったときの理由（呼ばなかったときは None）。"""
    model_out = _validate(raw, prepared)
    note = ""
    if model_error is not None and model_out is None:
        note = f"独自モデルの応答を得られなかったため、ルールのみで判定しました（{model_error or 'invalid output'}）"
    cfg = model_client.settings()
    engine = f"custom-model:{cfg['model']}" if model_out else "fallback-rules"

    status = model_out["status"] if model_out else _fallback_status(prepared.findings)
    if status == 200 and _must_block(prepared.findings):
        status = 2026
        if model_out:
            note = "独自モデルは200と判定しましたが、高リスクのルール検出があるため2026に引き上げました"

    findings_out = [f.to_dict() for f in prepared.findings]
    if status == 200:
        result = {"status": 200, "phase": prepared.phase, "message": STATUS_OK_MESSAGE,
                  "findings": findings_out, "engine": engine}
        if note:
            result["engine_note"] = note
        return result

    m = model_out or {}
    category = m.get("category") or (prepared.categories[0] if prepared.categories else "other")
    cat_info = CATEGORIES.get(category, CATEGORIES["other"])

    if model_out:
        case_ids = m["incident_ids"]
    else:
        case_ids = [c["id"] for c in prepared.candidates if category in c["categories"]][:2]
    cases = [INCIDENTS_BY_ID[i] for i in case_ids]
    case_text = "・".join(dict.fromkeys(c["company"] for c in cases)) or NO_CASE_TEXT

    warning = m.get("warning_quote")
    if not warning or foreign_company_mentioned(warning, case_ids):
        warning = _pick(WARNING_SAGE["warning_quotes"], category, prepared.subject)
    warning = fix_event_sentences(warning, case_ids).replace(prompting.CASE_TOKEN, case_text)

    sage = SAGES.get(m.get("solution_sage_id") or "") or SAGES[cat_info["solution_sages"][0]]
    solution = m.get("solution_quote")
    if not solution or foreign_company_mentioned(solution, case_ids):
        solution = _pick(sage["solution_quotes"], category, prepared.subject)
    solution = fix_event_sentences(solution, case_ids).replace(prompting.CASE_TOKEN, case_text)

    result = {
        "status": 2026,
        "phase": prepared.phase,
        "category": category,
        "category_label": cat_info["label"],
        "warning": {"sage_id": WARNING_SAGE["id"], "name": WARNING_SAGE["name"],
                    "title": WARNING_SAGE["card_title"], "quote": warning},
        "solution": {"sage_id": sage["id"], "name": sage["name"], "title": sage["card_title"],
                     "quote": solution},
        "incident_2026": {
            "reference_case": incident_line(cases, category),
            "cases": [{k: c[k] for k in ("id", "company", "date", "reference_case", "source_url")} for c in cases],
            "verified_case": bool(cases),
        },
        "fix_actions": m.get("fix_actions") or cat_info["fix"],
        "findings": findings_out,
        "engine": engine,
    }
    if note:
        result["engine_note"] = note
    result["card_markdown"] = render_card(result)
    return result


def render_card(r: dict) -> str:
    inc = r["incident_2026"]
    lines = [
        "---",
        "### ⚠️ HTTP 2026: Incident Inevitable (`2 × 1013`)",
        f"**検知フェーズ**: {PHASE_LABEL.get(r['phase'], r['phase'])}",
        "",
        f"> **⚡ 【警告：{r['warning']['title']}】**",
        f"> 「{r['warning']['quote']}」",
        "",
        f"> **💡 【解決の知恵：{r['solution']['title']}より】**",
        f"> 「{r['solution']['quote']}」",
        "",
        f"* **該当する2026年インシデント類型**: {inc['reference_case']}",
        f"* **具体的な修正アクション**: {r['fix_actions']}",
    ]
    sources = [c["source_url"] for c in inc["cases"] if c.get("source_url")]
    if sources:
        lines.append("* **出典**: " + " / ".join(sources))
    lines.append(f"* **判定エンジン**: {r['engine']}")
    lines.append("---")
    return "\n".join(lines)


# ---------------------------------------------------------------- モデルを呼ぶかどうか（フックとMCPツールで共通）
#
# STATUS2026_HOOK_MODEL（未設定なら DEFAULT_HOOK_MODEL）:
#   on_findings  ルールが何か拾ったときだけ呼ぶ
#   risky        ルールが反応しなくても、危なくなりやすい対象（下の3つ）なら呼ぶ
#   always       毎回呼ぶ
#   never        呼ばない（ルールだけ）
CALL_MODEL_MODES = ("always", "risky", "on_findings", "never")
# フックの既定。risky に切り替えるときはこの1行だけを変える（テスト・README の表もこの値を参照する）
DEFAULT_HOOK_MODEL = "risky"

RISKY_PATH_RE = re.compile(
    r"(?i)("
    # APIのルート・ハンドラ、DB・認証・メール・外部API・ログを扱うコード
    r"(^|/)(routes?|api|apis|handlers?|controllers?|views?|endpoints?|resolvers?|middlewares?|auth|authn|authz|"
    r"login|sessions?|db|database|repositor(y|ies)|models?|migrations?|queries|sql|mail(ers?)?|emails?|"
    r"notifications?|webhooks?|clients?|integrations?|payments?|billing|logging|loggers?|admin)/"
    r"|(^|/)[\w.-]*(auth|login|session|password|token|db|database|sql|query|repo|repository|mail|email|smtp|"
    r"webhook|client|api|logger|logging|payment|admin|settings|config)[\w.-]*\.\w+$"
    # 設定・インフラ
    r"|(^|/)(dockerfile|containerfile|docker-compose[\w.-]*|compose[\w.-]*\.ya?ml|\.env[\w.-]*|"
    r"nginx[\w.-]*\.conf|[\w.-]+\.(tf|tfvars|ya?ml|toml|ini|conf|cfg|properties|json|sh|ps1))$"
    r"|(^|/)(deploy|deployment|infra|terraform|k8s|kubernetes|helm|charts|ansible|\.github/workflows|"
    r"cloudrun|config|settings)/"
    r")"
)

# 中身で見る「危なくなりやすいコード」：外部AI・解析・CRM などの SDK や、外部へデータを送る呼び出し。
# パス（services/ など）では見分けられない「外部AI・外部サービスへの個人情報」のため（ルールは反応しない）
RISKY_CONTENT_RE = re.compile(
    r"(?im)("
    r"^\s*(from|import)\s+(openai|anthropic|google\.generativeai|google\.genai|vertexai|cohere|mistralai|groq|"
    r"langchain[\w.]*|llama_index[\w.]*|litellm|replicate|together|analytics|segment[\w.]*|mixpanel|amplitude|"
    r"posthog|sentry_sdk|intercom|hubspot|salesforce|simple_salesforce|zendesk|slack_sdk|twilio|sendgrid)\b"
    r"|\b(require|import)\s*\(?\s*[\"'](openai|@anthropic-ai/sdk|@google/generative-ai|@google/genai|"
    r"@segment/analytics-node|analytics-node|mixpanel|@amplitude/[\w-]+|posthog-node|@sentry/[\w-]+|"
    r"@slack/web-api|twilio|@sendgrid/mail|langchain[\w/-]*)[\"']"
    r"|^\s*import\s+[\w{}*,\s]+\s+from\s+[\"'](openai|@anthropic-ai/sdk|@google/generative-ai|@google/genai|"
    r"@segment/analytics-node|mixpanel|@amplitude/[\w-]+|posthog-node|@sentry/[\w-]+|@slack/web-api|langchain[\w/-]*)[\"']"
    r"|\b(requests|httpx|session|client|axios|got|ky)\.(post|put|patch)\s*\("
    r"|\bfetch\s*\([^)]*\bmethod\s*:\s*[\"'](POST|PUT|PATCH)"
    r")"
)


def is_risky_content(code: str | None) -> bool:
    return bool(code) and bool(RISKY_CONTENT_RE.search(code[:MAX_FILE_BYTES]))


# 変更・送信を伴うときだけモデルを呼ぶコマンド（読み取りは対象外）
_CLOUD_CLIS = {"gcloud", "aws", "gsutil", "az", "kubectl", "helm", "terraform", "gh", "docker", "podman",
               "firebase", "vercel", "netlify", "heroku", "flyctl", "doctl", "oci", "bq"}
_MUTATING_VERBS = {
    "create", "delete", "deploy", "update", "patch", "apply", "set", "put", "cp", "mv", "rm", "rsync", "sync",
    "acl", "iam", "defacl", "setmeta", "mb", "rb", "web", "add-iam-policy-binding", "remove-iam-policy-binding",
    "set-iam-policy", "grant", "revoke", "publish", "push", "edit", "enable", "disable", "scale", "expose",
    "replace", "destroy", "submit", "import", "export", "share", "invite", "release", "upload", "set-permission",
    "run", "exec", "login", "rollout", "annotate", "label", "taint", "transfer", "archive", "fork", "secret",
    "visibility", "add", "remove", "attach", "detach", "authorize", "modify", "start", "stop", "restart", "cordon",
}
_MUTATING_PREFIXES = ("put-", "attach-", "detach-", "create-", "delete-", "update-", "modify-", "authorize-",
                      "revoke-", "set-", "add-", "remove-", "enable-", "disable-", "put_")
_READ_VERBS = {"list", "ls", "describe", "get", "logs", "log", "read", "show", "status", "view", "cat", "version",
               "help", "info", "print-access-token", "print-identity-token", "whoami", "top", "explain", "diff",
               "plan", "inspect", "validate", "fmt", "search", "browse", "watch", "wait", "history", "lint",
               "output", "show-account", "get-caller-identity", "images", "ps", "events", "tail"}
_SYSTEM_CMDS = {"chmod", "chown", "chgrp", "ufw", "iptables", "ip6tables", "nft", "firewall-cmd", "setenforce",
                "scp", "sftp", "nc", "ncat", "netsh", "set-mppreference", "add-mppreference", "icacls", "takeown",
                "ngrok", "cloudflared", "useradd", "usermod", "passwd", "visudo", "crontab", "launchctl"}
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish", "python", "python3", "perl", "ruby", "node", "iex",
           "invoke-expression", "pwsh", "powershell"}
_PREFIX_WORDS = {"sudo", "doas", "env", "time", "nohup", "nice", "command", "exec", "xargs", "caffeinate", "uv",
                 "npx", "bunx", "pnpm", "poetry", "pipenv"}
_SEGMENT_SPLIT = re.compile(r"\|\||&&|[;|\n]|\$\(|`|<\(")
_HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1.*?\n\2\b", re.S)
_CURL_SEND = re.compile(r"(?:^|\s)(-d|--data(-\w+)?|-F|--form(-string)?|-T|--upload-file|--json|--post-data|"
                        r"--post-file|--body-data|--body-file|-X\s*(POST|PUT|PATCH|DELETE)|--request\s*(POST|PUT|PATCH|DELETE)|"
                        r"--method=(POST|PUT|PATCH|DELETE))(?=\s|=|$|['\"])", re.I)
MCP_EGRESS_PATTERN = (r"mcp__.*(post|send|share|invite|upload|export|publish|permission|forward|reply|comment|"
                      r"create_draft|update_file|create_file|transfer|grant).*")
MCP_EGRESS_RE = re.compile(MCP_EGRESS_PATTERN, re.I)


def _words(segment: str) -> list[str]:
    try:
        return shlex.split(segment, comments=False, posix=True)
    except ValueError:
        return segment.split()


def _strip_prefix(words: list[str]) -> tuple[list[str], bool]:
    """sudo / env X=1 / uv run などの前置きを外す。sudo が付いていたかも返す。"""
    sudo = False
    i = 0
    while i < len(words):
        w = words[i]
        base = os.path.basename(w).lower()
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", w):
            i += 1
        elif base in ("sudo", "doas"):
            sudo = True
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 1
        elif base in _PREFIX_WORDS:
            i += 1
            if base in ("uv", "poetry", "pipenv", "pnpm") and i < len(words) and words[i] in ("run", "exec"):
                i += 1
            while i < len(words) and words[i].startswith("-") and base != "env":
                i += 1
        else:
            break
    return words[i:], sudo


def _cloud_mutates(words: list[str]) -> bool:
    cli = os.path.basename(words[0]).lower()
    verbs = [w.lower() for w in words[1:] if not w.startswith("-") and "=" not in w and "/" not in w and ":" not in w]
    if cli == "gh" and len(words) > 1 and words[1] == "api":
        return bool(re.search(r"(-X|--method)[\s=]*(POST|PUT|PATCH|DELETE)|(^|\s)(-f|-F|--field|--raw-field|--input)\s",
                              " ".join(words), re.I))
    if cli == "gcloud" and verbs[:1] == ["run"]:  # gcloud run は Cloud Run のコマンド群の名前（実行ではない）
        verbs = verbs[1:]
    verbs = verbs[:6]
    muts = [i for i, v in enumerate(verbs) if v in _MUTATING_VERBS or v.startswith(_MUTATING_PREFIXES)]
    if not muts:
        return False
    # 読み取りの動詞が変更の動詞より前にあれば読み取りとみなす（例: kubectl get secret）
    return not any(v in _READ_VERBS for v in verbs[:muts[0]])


def is_risky_command(command: str) -> bool:
    """変更や送信を伴う（ネットワーク・権限・防御設定・公開・デプロイ）コマンドか。ヒアドキュメントの本文は見ない。"""
    text = _HEREDOC.sub("", command or "")
    segments = [s.strip() for s in _SEGMENT_SPLIT.split(text) if s and s.strip()]
    piped_into_shell = False
    for seg in re.split(r"\|(?!\|)", text):
        words, _ = _strip_prefix(_words(seg.strip()))
        if words and os.path.basename(words[0]).lower() in _SHELLS and piped_into_shell:
            return True
        if words and os.path.basename(words[0]).lower() in ("curl", "wget", "iwr", "invoke-webrequest", "irm"):
            piped_into_shell = True
        else:
            piped_into_shell = False
    if re.search(r"(?i)\b(bash|sh|zsh)\s+<\(\s*(curl|wget)\b|\b(bash|sh)\s+-c\s+[\"']?\$\(\s*(curl|wget)\b|"
                 r"\biex\s*\(?\s*(iwr|irm|invoke-webrequest|\(new-object)", text):
        return True
    for seg in segments:
        words, sudo = _strip_prefix(_words(seg))
        if not words:
            continue
        cmd = os.path.basename(words[0]).lower()
        if sudo:
            return True
        if cmd in ("curl", "wget") and _CURL_SEND.search(" " + seg):
            return True
        if cmd in _CLOUD_CLIS and _cloud_mutates(words):
            return True
        if cmd in _SYSTEM_CMDS:
            return True
        if cmd == "rsync" and any(":" in w and not w.startswith("-") for w in words[1:]):
            return True
        if cmd == "git" and len(words) > 1 and words[1] == "push":
            return True
        if cmd in ("npm", "yarn", "pnpm", "twine", "cargo", "gem") and "publish" in words[1:3]:
            return True
        if cmd == "systemctl" and any(w in ("stop", "disable", "mask") for w in words[1:]):
            return True
    return False


def is_risky_path(path: str | None) -> bool:
    return bool(path) and bool(RISKY_PATH_RE.search(path.replace("\\", "/")))


def is_egress_tool(tool_name: str) -> bool:
    return bool(MCP_EGRESS_RE.fullmatch(tool_name or ""))


def hook_call_mode() -> str:
    mode = os.environ.get("STATUS2026_HOOK_MODEL", DEFAULT_HOOK_MODEL).strip().lower()
    return mode if mode in CALL_MODEL_MODES else DEFAULT_HOOK_MODEL


def should_call_model(mode: str, findings: list, kind: str, *, path: str | None = None,
                      command: str | None = None, tool_name: str | None = None, code: str | None = None) -> bool:
    """モデルを呼ぶかどうかの判定（フック・MCPツール・テストで共通）。kind は code / command / mcp / operation。"""
    if mode == "never":
        return False
    if mode == "always" or findings:
        return True
    if mode != "risky":
        return False
    if kind == "code":
        return is_risky_path(path) or is_risky_content(code)
    if kind == "command":
        return is_risky_command(command or "")
    if kind == "mcp":
        return is_egress_tool(tool_name or "")
    return False


# ---------------------------------------------------------------- 公開API

MAX_FILE_BYTES = 512_000


def audit_code(code: str | None = None, file_path: str | None = None, call_model: str = "always") -> dict:
    """call_model: always（MCPツール）/ risky / on_findings / never。判定は should_call_model。"""
    if code is None:
        if not file_path or not os.path.isfile(file_path):
            return {"status": 200, "phase": "BUILD_TIME", "message": "対象のコードがありません", "findings": [],
                    "engine": "none"}
        with open(file_path, "rb") as fh:
            code = fh.read(MAX_FILE_BYTES).decode("utf-8", errors="replace")
    prepared = prepare_code(code, file_path)
    return run(prepared, should_call_model(call_model, prepared.findings, "code", path=file_path, code=code))


def audit_operation(operation_type: str, description: str, target: str = "", audience: str = "",
                    recipients: list[str] | None = None, data_fields: list[str] | None = None,
                    destination: str = "", call_model: str = "always") -> dict:
    prepared = prepare_operation(operation_type, description, target, audience, recipients,
                                 data_fields, destination)
    return run(prepared, should_call_model(call_model, prepared.findings, "operation"))


def audit_command(command: str, call_model: str = DEFAULT_HOOK_MODEL) -> dict:
    prepared = prepare_command(command)
    return run(prepared, should_call_model(call_model, prepared.findings, "command", command=command))


def prepare_mcp_tool_call(tool_name: str, tool_input: dict) -> Prepared:
    """他のMCPツール（Drive共有、メール送信など）の呼び出しを、操作として監査できる形にする。

    hooks（audit_mcp_tool_call）と学習データの生成（training/augment.py）が同じ関数を使うので、
    実行時と学習時でプロンプトがずれない。
    """
    name = tool_name.lower()
    if "permission" in name or "invite" in name or "collaborator" in name:
        op = "permission_change"
    elif "share" in name:
        op = "share_link"
    elif "send" in name or "mail" in name:
        op = "bulk_email"
    elif "upload" in name or "export" in name or "publish" in name:
        op = "data_export"
    else:
        op = "other"
    recipients = rules.recipients_from_tool_input(tool_input) if op == "bulk_email" else None
    description = f"{tool_name}: " + json.dumps(tool_input, ensure_ascii=False)[:3000]
    return prepare_operation(op, description, recipients=recipients)


def audit_mcp_tool_call(tool_name: str, tool_input: dict, call_model: str = DEFAULT_HOOK_MODEL) -> dict:
    """他のMCPツール（Drive共有、メール送信など）の呼び出しを、実行前に検査する。"""
    prepared = prepare_mcp_tool_call(tool_name, tool_input)
    return run(prepared, should_call_model(call_model, prepared.findings, "mcp", tool_name=tool_name))
