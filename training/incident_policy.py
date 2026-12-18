# status2026: ignore-file  （学習データ用の表。Status 2026 の自動監査から外す）
"""事例IDの正解の決め方（学習データ）と、評価で「妥当」とみなす範囲を1か所で決める。

  PRIMARY[問題の目印]        : 学習データの正解（1件。委託先の顧客データだけは指定どおり2件）
  ACCEPTABLE[正解の組]        : 評価で一致とみなす事例の集合
  acceptable_match(gold, pred): 「該当なし([])かどうか」が一致し、予測がすべて許容集合に入っていれば一致

正解はプロンプトの候補（incident_candidates）にあるものだけに絞る（augment.choose_incidents）。
"""
from __future__ import annotations

KARTE_FAMILY = ["zozo-karte-2026", "karte-nikkei-2026", "karte-rakutensec-2026", "karte-francfranc-2026"]

PRIMARY: dict[str, list[str]] = {
    # 認証情報・開発環境（開発環境の管理用ページから本番の認証情報を取られた事例）
    "cloud_credentials": ["zozo-devenv-2026"], "db_password": ["zozo-devenv-2026"],
    "private_key": ["zozo-devenv-2026"], "test_fixture_live_key": ["zozo-devenv-2026"],
    "debug_enabled": ["zozo-devenv-2026"], "exposed_admin_service": ["zozo-devenv-2026"],
    # 外部サービス連携用の認証情報
    "hardcoded_api_key": ["karte-plaid-2026"],
    # 弱いパスワード・管理者権限の奪取
    "default_password": ["asahi-2025"], "weak_password_hash": ["asahi-2025"],
    # 委託先・外部サービスに預けた顧客データ（以前の指定どおり2件）
    "pii_to_vendor": ["zozo-karte-2026", "karte-nikkei-2026"],
    "customer_data_export": ["zozo-karte-2026", "karte-nikkei-2026"],
    "external_ai_pii": ["zozo-karte-2026", "karte-nikkei-2026"],
    # 共有リンク・退職者の持ち出し
    "public_link": ["unitedarrows-2026"], "public_acl": ["unitedarrows-2026"],
    "personal_storage": ["unitedarrows-2026"], "personal_email_exfil": ["unitedarrows-2026"],
    # 設定の不備で見える範囲が広がる（他のユーザーの情報が見える）
    "public_bucket": ["komatsu-2026"], "repo_public": ["komatsu-2026"], "visibility_public": ["komatsu-2026"],
    "excessive_grant": ["komatsu-2026"], "idor": ["komatsu-2026"],
}

_GROUPS = [
    ({"zozo-devenv-2026"}, {"zozo-devenv-2026", "karte-plaid-2026"}),
    ({"karte-plaid-2026"}, {"karte-plaid-2026", "zozo-devenv-2026"}),
    ({"asahi-2025"}, {"asahi-2025"}),
    ({"zozo-karte-2026", "karte-nikkei-2026"}, set(KARTE_FAMILY) | {"arara-2026"}),
    ({"unitedarrows-2026"}, {"unitedarrows-2026"}),
    ({"komatsu-2026"}, {"komatsu-2026", "unitedarrows-2026"}),
]


def acceptable_set(gold: list[str]) -> set[str]:
    """正解の組から、評価で妥当とみなす事例の集合を返す。候補で絞られて一部だけになった正解にも対応する。"""
    g = set(gold)
    if not g:
        return set()
    out = set(g)
    for primary, ok in _GROUPS:
        if g & primary:
            out |= ok
    return out


def acceptable_match(gold: list[str], pred) -> bool:
    pred = set(pred if isinstance(pred, list) else ([pred] if pred else []))
    if bool(gold) != bool(pred):
        return False
    return pred <= acceptable_set(gold)
