"""非エンジニア向けの、ひとことの説明（ブラウザ拡張のカードで、平安のセリフの下に添える）。

モデルには書かせず、操作の種類とカテゴリ・検出から決める（学習し直さなくてよく、内容がぶれない）。
"""
from __future__ import annotations

ACTION = {
    "repo_visibility": "このリポジトリの中身（コード・履歴・設定ファイル）が、世界中の誰でも見られるようになります。一度公開すると、コピーされたものは取り消せません。",
    "gist": "公開の Gist は、URL を知らない人でも検索などで見つけて読めます。秘密の鍵や個人情報を載せると、取り消せません。",
}

CATEGORY = {
    "secret_hardcoded": "パスワードや API キーなどの「鍵」が、ほかの人にも見える場所に置かれようとしています。",
    "access_control": "本来は限られた人だけが見られるものが、ほかの人からも見られる設定になっています。",
    "injection": "外から入力された文字で、プログラムやデータベースを乗っ取られるおそれがあります。",
    "weak_auth": "ログインやパスワードの守りが弱く、他人になりすまされるおそれがあります。",
    "external_integration": "外部のサービスに、渡しすぎの情報を送ったり、確かめずに受け取ったりしています。",
    "public_share": "誰でも見られる状態で共有しようとしています。",
    "permission_change": "見られる人・変えられる人の範囲を広げようとしています。",
    "bulk_email_exposure": "大勢の宛先が、受け取った全員に見える形で送られようとしています。",
    "data_export_external": "お客様などの個人情報を、社外に持ち出そうとしています。",
    "other": "情報が漏れるおそれのある操作です。",
}

SENSITIVE_FILE = "「{name}」は、パスワードや鍵を入れておくためのファイルです。リポジトリに置くと、見られる人全員に鍵を渡すことになります。"
PII_LIST = "お客様などのメールアドレスや電話番号の一覧が含まれています。載せると、見られる人全員に個人情報を渡すことになります。"
OK = "危ないところは見つかりませんでした。"
UNKNOWN = "安全かどうかを確かめられませんでした。内容をよく確かめてから続けてください。"


def explain(action: str, status: int, category: str | None = None, findings: list | None = None) -> str:
    if status == 200:
        return OK
    for f in findings or []:
        if (f.get("rule_id") if isinstance(f, dict) else f.rule_id) == "pii_list":
            return PII_LIST
        if (f.get("rule_id") if isinstance(f, dict) else f.rule_id) == "sensitive_file":
            name = f.get("excerpt") if isinstance(f, dict) else f.excerpt
            return SENSITIVE_FILE.format(name=name)
    if action in ACTION and (action == "repo_visibility" or category in (None, "public_share", "permission_change")):
        return ACTION[action]
    return CATEGORY.get(category or "other", CATEGORY["other"])
