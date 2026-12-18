"""ルールベースの一次検出。

ここは「怪しい箇所を広めに拾う網」です。最終的に 2026 / 200 を決めるのは
Adaptionで学習した独自モデル（model_client）で、ルールはその判断材料になります。
標準ライブラリだけで動くので、hooks からも高速に呼べます。
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Iterable

SEVERITY_ORDER = {"low": 0, "medium": 1, "high": 2}


def _compile(pattern: str) -> re.Pattern:
    r"""すべての正規表現を re.ASCII で作る。

    既定（Unicode）だと日本語の文字も \w 扱いになり、「BCCで送る」「publicに変更」のように
    英単語の直後に日本語が続くと \b が効かず、英単語を取りこぼすため。
    """
    return re.compile(pattern, re.ASCII)


@dataclass
class Finding:
    rule_id: str
    category: str
    severity: str  # "low" | "medium" | "high"
    message: str
    line: int | None = None
    excerpt: str = ""
    placeholder_hint: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Rule:
    rule_id: str
    category: str
    severity: str
    pattern: str
    message: str
    is_secret: bool = False  # 値をマスクし、プレースホルダ判定の対象にする
    value_group: int = 0

    def __post_init__(self) -> None:
        self.regex = _compile(self.pattern)


# ---------------------------------------------------------------- 開発時（コード）

CODE_RULES: list[Rule] = [
    # 秘密情報の直書き（具体的なものを先に並べる）
    Rule("live_api_key", "secret_hardcoded", "high",
         r"\b(sk[-_]live[-_][0-9A-Za-z]{4,}|rk_live_[0-9A-Za-z]{8,})",
         "本番用APIキーがコードに直書きされています", True, 1),
    Rule("aws_access_key", "secret_hardcoded", "high", r"\b(AKIA[0-9A-Z]{16})\b",
         "AWSアクセスキーが直書きされています", True, 1),
    Rule("google_api_key", "secret_hardcoded", "high", r"\b(AIza[0-9A-Za-z\-_]{35})\b",
         "Google APIキーが直書きされています", True, 1),
    Rule("github_token", "secret_hardcoded", "high", r"\b(gh[pousr]_[A-Za-z0-9]{36,})\b",
         "GitHubトークンが直書きされています", True, 1),
    Rule("slack_token", "secret_hardcoded", "high", r"\b(xox[baprs]-[A-Za-z0-9-]{10,})",
         "Slackトークンが直書きされています", True, 1),
    Rule("private_key", "secret_hardcoded", "high",
         r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----",
         "秘密鍵がファイルに含まれています"),
    # 弱い認証
    Rule("default_password", "weak_auth", "high",
         r"""(?i)\b\w*(password|passwd|pwd)\w*["']?\s*(?:=>|[:=])\s*["'](admin|admin123|password|password123|123456|12345678|root|changeme|letmein|qwerty)["']""",
         "推測しやすい既定パスワードが設定されています"),
    Rule("generic_secret", "secret_hardcoded", "medium",
         r"""(?i)\b\w*(api[_-]?key|secret|token|passwd|password|client[_-]?secret)\w*["']?\s*(?:=>|[:=])\s*["']([^"'\s]{6,})["']""",
         "秘密情報らしき値が直書きされています", True, 2),
    Rule("tls_verify_off", "weak_auth", "medium",
         r"verify\s*=\s*False|rejectUnauthorized\s*:\s*false|InsecureSkipVerify:\s*true",
         "TLS証明書の検証が無効になっています"),
    # アクセス制御・公開設定
    Rule("public_bucket", "access_control", "high",
         r"""allUsers|allAuthenticatedUsers|public-read(?:-write)?|"Principal"\s*:\s*"\*\"""",
         "ストレージが一般公開される設定です"),
    Rule("debug_true", "access_control", "medium",
         r"""(?i)(?:\b|_)debug["']?\]?\s*[:=]\s*(true\b|1\b|["']true["'])""",
         "DEBUGが有効のままです"),
    Rule("cors_wildcard", "access_control", "medium",
         r"""(?i)(access-control-allow-origin["']?\s*[:,]\s*["']\*["']|\borigins?\s*[:=]\s*["']\*["']|allow_origins\s*=\s*\[\s*["']\*["'])""",
         "CORSが全オリジンに開いています"),
    Rule("allowed_hosts_wildcard", "access_control", "medium",
         r"""ALLOWED_HOSTS\s*=\s*\[\s*["']\*["']""",
         "ALLOWED_HOSTSが全ホストを許可しています"),
    # インジェクション
    Rule("sql_fstring", "injection", "high",
         r"""(?i)\.(execute|executemany|raw|query)\(\s*f["']""",
         "SQLをf文字列で組み立てています"),
    Rule("sql_concat", "injection", "high",
         r"""(?i)\.(execute|executemany|executequery|executeupdate|query|exec)\(\s*(?:"[^"\n]*\b(select|insert|update|delete)\b[^"\n]*"|'[^'\n]*\b(select|insert|update|delete)\b[^'\n]*')\s*(\+|%)""",
         "SQLを文字列連結で組み立てています"),
    Rule("sql_format", "injection", "high",
         r"""(?i)(?:"[^"\n]*\b(select|insert|update|delete)\b[^"\n]*"|'[^'\n]*\b(select|insert|update|delete)\b[^'\n]*')\s*\.format\(""",
         "SQLを.format()で組み立てています"),
    Rule("sql_template_literal", "injection", "high",
         r"""\.query\(\s*`[^`]*\$\{""",
         "SQLをテンプレート文字列で組み立てています"),
    Rule("shell_injection", "injection", "high",
         r"""os\.system\(\s*f["']|subprocess\.\w+\([^)]*shell\s*=\s*True|child_process\.exec\(\s*`|\bexec\(\s*`""",
         "外部入力がシェルコマンドに渡る可能性があります"),
    # 外部連携
    Rule("pii_to_third_party", "external_integration", "medium",
         r"""(?i)\b(analytics|segment|mixpanel|amplitude|gtag|karte|tracker)\b[\w.]*\(.*\b(email|phone|tel|address|birthday|birth_date|full_?name)\b""",
         "外部の解析サービスに個人情報を送っています"),
]

PLACEHOLDER_RE = _compile(
    r"(?i)(example|dummy|placeholder|your[_-]|x{3,}|changeme|\btest\b|_test_|-test-|sample|fake|<[^>]+>|\{\{[^}]+\}\}|\$\{[^}]+\}|\*{3,}|\.\.\.)"
)
TEST_PATH_RE = _compile(
    r"(?i)((^|/)(tests?|__tests__|spec|fixtures?|examples?|samples?)(/|$)|\.(example|sample|template)(\.|$)|_test\.|\.test\.|\.spec\.)"
)
WEBHOOK_ROUTE_RE = _compile(r"(?i)(@\w+\.(post|route)\(|router\.post\(|app\.post\()[^\n]*webhook|webhook[^\n]*(@\w+\.(post|route)|router\.post|app\.post)")
WEBHOOK_VERIFY_RE = _compile(r"(?i)(signature|hmac|verify|compare_digest|constructEvent|x-hub-signature)")
EMAIL_RE = _compile(r"\b([\w.+-]+)@((?:[\w-]+\.)+[A-Za-z]{2,})\b")


def _mask_value(value: str) -> str:
    return value[:4] + "*" * min(max(len(value) - 4, 3), 12)


def mask_text(text: str) -> str:
    """秘密情報とメールアドレスを伏せる。モデル（外部の場合もある）やログに生の値を渡さないため。"""
    out_lines = []
    for line in text.splitlines():
        for rule in CODE_RULES:
            if not rule.is_secret:
                continue

            def repl(m: re.Match, g: int = rule.value_group) -> str:
                ms, _ = m.span(0)
                s, e = m.span(g)
                whole = m.group(0)
                return whole[: s - ms] + _mask_value(m.group(g)) + whole[e - ms:]

            line = rule.regex.sub(repl, line)
        line = EMAIL_RE.sub(lambda m: "***@" + m.group(2), line)
        out_lines.append(line)
    return "\n".join(out_lines)


def looks_placeholder(value: str) -> bool:
    return bool(PLACEHOLDER_RE.search(value)) or len(set(value)) <= 2


def is_test_or_example_path(path: str | None) -> bool:
    return bool(path) and bool(TEST_PATH_RE.search(path.replace("\\", "/")))


def scan_code(content: str, path: str | None = None) -> list[Finding]:
    path_hint = is_test_or_example_path(path)
    per_line: dict[int, Finding] = {}
    for lineno, raw in enumerate(content.splitlines(), 1):
        line = raw[:2000]
        for rule in CODE_RULES:
            m = rule.regex.search(line)
            if not m:
                continue
            value = m.group(rule.value_group)
            hint = path_hint or (rule.is_secret and looks_placeholder(value))
            f = Finding(rule.rule_id, rule.category, rule.severity, rule.message,
                        lineno, mask_text(line.strip())[:200], hint)
            prev = per_line.get(lineno)
            if prev is None or SEVERITY_ORDER[f.severity] > SEVERITY_ORDER[prev.severity]:
                per_line[lineno] = f
    findings = sorted(per_line.values(), key=lambda f: f.line or 0)

    # ファイル単位のルール：署名検証のないWebhook受け口
    if WEBHOOK_ROUTE_RE.search(content) and not WEBHOOK_VERIFY_RE.search(content):
        lineno = next((i for i, l in enumerate(content.splitlines(), 1) if "webhook" in l.lower()), None)
        findings.append(Finding("webhook_unverified", "external_integration", "medium",
                                "Webhookの送信元（署名）を検証していません", lineno,
                                "", path_hint))
    return findings


# ---------------------------------------------------------------- 操作時

PUBLIC_RE = _compile(
    r"(?i)(anyone with the link|リンクを知っている(全員|すべての人|人全員)|一般公開|全員に公開|インターネット上の誰でも|"
    r"\bpublic\b|公開リンク|allUsers|allAuthenticatedUsers|public-read|\"type\"\s*:\s*\"anyone\"|\banyone\b)"
)
BCC_HINT_RE = _compile(r"(?i)\bbcc\b|配信ツール|配信システム|mail ?merge|差し込み|1通ずつ|一通ずつ")
BULK_HINT_RE = _compile(r"(?i)(一斉|まとめて|全員|全顧客|全会員)")
VISIBLE_RCPT_RE = _compile(r"(?i)(\bto\b|\bcc\b|宛先)")
HEADCOUNT_RE = _compile(r"(\d{2,})\s*(名|人|件|社|アドレス)")
PII_RE = _compile(
    r"(?i)(氏名|名前|メール|e-?mail|電話|phone|住所|address|生年月日|birth|顧客|会員|customer|member|個人情報|クレジット|card)"
)
EXTERNAL_RE = _compile(r"(?i)(外部|社外|業者|ベンダー|vendor|partner|取引先|https?://|アップロード|upload)")
# 人を場所（チャンネル・フォルダ・リポジトリ）に招く操作。持ち出し（データを外へ送る）とは別に扱う
INVITE_RE = _compile(r"(?i)(招待|invite|メンバーに追加|ゲストとして追加|collaborator|add_?member|権限を付与|権限を与え)")
# 招待の文でも、データを送る・書き出す言葉が一緒にあれば持ち出しとして扱う
EXPORT_VERB_RE = _compile(r"(?i)(送って|送信|送付|転送|添付|アップロード|upload|書き出|エクスポート|export|持ち出|貼って|貼り付け|渡して)")
JSON_KEY_RE = _compile(r'"[A-Za-z_][\w-]*"\s*:')
INTERNAL_ONLY_RE = _compile(
    r"(?i)(社内のみ|社内限定|組織内のみ|匿名化|anonymi[sz]ed|集計|aggregate|マスキング|仮名化|個人情報なし|個人情報を含まない)"
)

COMMAND_RULES: list[Rule] = [
    Rule("cmd_public_storage", "public_share", "high",
         r"(gsutil\s+(iam|acl)\s+ch\b.*(allUsers|AllUsers|allAuthenticatedUsers))|"
         r"(gcloud\s+storage\s+.*(allUsers|allAuthenticatedUsers))|"
         r"(aws\s+s3(api)?\s+.*public-read)|(--acl[= ]public-read)|"
         r"(az\s+storage\s+container\s+set-permission.*--public-access\s+(blob|container))",
         "ストレージを一般公開するコマンドです"),
    Rule("cmd_repo_public", "permission_change", "low",
         r"gh\s+repo\s+(edit\b.*--visibility[= ]public|create\b.*--public)|gh\s+gist\s+create\b.*--public",
         "リポジトリやGistを公開するコマンドです"),
    Rule("cmd_export_upload", "data_export_external", "medium",
         r"(?i)\b(curl|wget|scp|rsync|rclone|aws\s+s3\s+cp|gsutil\s+cp)\b.*\b[\w./@=-]*(customer|user|member|顧客|会員|personal|pii|export|dump)[\w./-]*\.(csv|xlsx|json|sql|tsv|zip)\b",
         "顧客データらしきファイルを外部へ送るコマンドです"),
]


def scan_command(command: str) -> list[Finding]:
    findings = []
    for rule in COMMAND_RULES:
        if rule.regex.search(command):
            findings.append(Finding(rule.rule_id, rule.category, rule.severity, rule.message,
                                    None, mask_text(command.strip())[:200], False))
    return findings


def _visible_recipient_count(recipients: Iterable[str] | None, description: str) -> int | None:
    if recipients:
        return len([r for r in recipients if r])
    emails = EMAIL_RE.findall(description)
    if emails:
        return len(emails)
    m = HEADCOUNT_RE.search(description)
    return int(m.group(1)) if m else None


def scan_operation(operation_type: str, description: str, target: str = "", audience: str = "",
                   recipients: list[str] | None = None, data_fields: list[str] | None = None,
                   destination: str = "") -> list[Finding]:
    op = (operation_type or "other").lower()
    text = " ".join([description or "", target or "", audience or "", destination or ""])
    excerpt = mask_text(description or "")[:200]
    findings: list[Finding] = []

    if PUBLIC_RE.search(text) and op in {"share_link", "permission_change", "other", "data_export"}:
        cat = "permission_change" if op == "permission_change" else "public_share"
        findings.append(Finding("op_public", cat, "high", "誰でもアクセスできる状態にする操作です", None, excerpt))

    if op == "bulk_email" or BULK_HINT_RE.search(text) and "メール" in text:
        count = _visible_recipient_count(recipients, text)
        if recipients and count is not None and count >= 10:
            findings.append(Finding("op_bulk_visible", "bulk_email_exposure", "high",
                                    f"To/CCに{count}件のアドレスが並ぶ一斉送信です", None, excerpt))
        elif not recipients and not BCC_HINT_RE.search(text):
            if count is not None and count >= 10:
                findings.append(Finding("op_bulk_visible", "bulk_email_exposure", "high",
                                        "宛先を伏せずに多数へ送る一斉送信です", None, excerpt))
            elif BULK_HINT_RE.search(text) and VISIBLE_RCPT_RE.search(text):
                findings.append(Finding("op_bulk_visible", "bulk_email_exposure", "medium",
                                        "宛先が見える形の一斉送信の可能性があります", None, excerpt))

    fields_text = " ".join(data_fields or [])
    # 招待・権限の付与は「誰が入れるか」の問題で、データの持ち出しではない（宛先のメールアドレスや「取引先」「顧客」の語で誤って反応させない）
    invite_only = (op == "permission_change" or INVITE_RE.search(text)) and not EXPORT_VERB_RE.search(text)
    # MCPツールの引数（JSON）のキー名（"email": など）は個人情報の語として数えない。値だけを見る
    values_text = JSON_KEY_RE.sub(" ", text)
    if not invite_only and (PII_RE.search(fields_text) or PII_RE.search(values_text)) and EXTERNAL_RE.search(text) \
            and not INTERNAL_ONLY_RE.search(text + " " + fields_text):
        findings.append(Finding("op_pii_external", "data_export_external", "high",
                                "個人情報を外部へ持ち出す操作です", None, excerpt))
    return findings


def recipients_from_tool_input(tool_input: dict) -> list[str]:
    """MCPツール（メール送信など）の引数から、To/CCに見える宛先だけを取り出す。"""
    found: list[str] = []
    for key, value in (tool_input or {}).items():
        if key.lower() not in {"to", "cc", "recipients", "recipient"}:
            continue
        blob = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
        found += [f"{u}@{d}" for u, d in EMAIL_RE.findall(blob)]
    return found


# 中身を読まなくても、置いた時点で危ないファイル名（ブラウザ拡張のコミット・Gist の確認で使う）
SENSITIVE_FILE_RE = _compile(
    r"(?i)(^|/)(\.env(\.[\w-]+)?|[\w.-]+\.pem|[\w.-]+\.p12|[\w.-]+\.pfx|[\w.-]+\.key|id_rsa|id_ecdsa|id_ed25519|"
    r"\.npmrc|\.pypirc|\.netrc|credentials(\.json)?|service[-_]?account[\w.-]*\.json|[\w.-]*\.tfstate)$"
)
SENSITIVE_FILE_OK_RE = _compile(r"(?i)\.(example|sample|template|dist)$|(^|/)\.env\.(example|sample|template|dist)$")


def scan_filename(path: str) -> list[Finding]:
    """ファイル名だけで危ないもの（.env・秘密鍵・認証情報のファイル）。見本（.env.example など）は除く。"""
    if not path or SENSITIVE_FILE_OK_RE.search(path) or not SENSITIVE_FILE_RE.search(path):
        return []
    return [Finding("sensitive_file", "secret_hardcoded", "high",
                    "秘密情報を入れるためのファイルです（.env・秘密鍵・認証情報）", None, path.rsplit("/", 1)[-1])]


# 個人の連絡先の一覧（公開 Gist・画面からのコミットで使う）。メールアドレスと電話番号が合わせて3件以上並んでいたら、名簿とみなす
PHONE_RE = _compile(r"(?<![\d-])(0\d{1,4}-\d{1,4}-\d{3,4}|0[789]0\d{8}|\+81[- ]?\d{1,4}[- ]?\d{1,4}[- ]?\d{3,4})(?![\d-])")
_EMAIL_ANY_RE = _compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PII_LIST_MIN = 3


def scan_pii_list(content: str) -> list[Finding]:
    """メールアドレス・電話番号の数を数える（mask_text の前の中身で数える。モデルには伏せたものが届く）。"""
    emails = {m.group(0).lower() for m in _EMAIL_ANY_RE.finditer(content or "")}
    emails = {e for e in emails if not re.search(r"@(users\.noreply\.github\.com|localhost)$", e)}
    phones = {re.sub(r"\D", "", m.group(0)) for m in PHONE_RE.finditer(content or "")}
    n = len(emails) + len(phones)
    if n < 2:
        return []
    severity = "high" if n >= PII_LIST_MIN else "medium"
    return [Finding("pii_list", "data_export_external", severity,
                    f"個人の連絡先が並んでいます（メールアドレス{len(emails)}件・電話番号{len(phones)}件）", None,
                    f"メールアドレス{len(emails)}件・電話番号{len(phones)}件")]


def _looks_random(value: str) -> bool:
    """ランダムに作った秘密の値らしいか（16文字以上で英大小・数字・記号のうち3種類以上、または24文字以上で2種類以上（16進など））。"""
    if len(value) < 16 or looks_placeholder(value):
        return False
    kinds = sum(bool(re.search(p, value)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    return (kinds >= 3 and len(set(value)) >= 10) or (len(value) >= 24 and kinds >= 2 and len(set(value)) >= 12)


def scan_random_secret(content: str) -> list[Finding]:
    """画面から公開する（公開 Gist・コミット）ときだけ使う：秘密らしき名前に、ランダムな値が直書きされていたら high。
    generic_secret（medium）は「secret = 'xxxxxx'」程度でも当たるので、値がランダムに見えるものだけを上げる。"""
    rule = next(r for r in CODE_RULES if r.rule_id == "generic_secret")
    for m in rule.regex.finditer(content or ""):
        value = m.group(rule.value_group)
        if _looks_random(value):
            line = content.count("\n", 0, m.start()) + 1
            return [Finding("random_secret", "secret_hardcoded", "high",
                            "ランダムな秘密の値が直書きされています（公開すると誰でも使えます）", line,
                            mask_text(m.group(0)))]
    return []
