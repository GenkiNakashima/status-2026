"""Status 2026 MCPサーバー（FastMCP / stdio）。

起動: uv run python -m status2026.server
"""
from pathlib import Path
from typing import Optional

from mcp.server.fastmcp import FastMCP

from . import core

INSTRUCTIONS = (Path(__file__).parent / "instructions.md").read_text(encoding="utf-8")

mcp = FastMCP("status-2026", instructions=INSTRUCTIONS)


@mcp.tool()
def audit_code_2026(code: str = "", file_path: str = "") -> dict:
    """開発時（BUILD_TIME）の監査。コードや設定ファイルを新規作成・修正したら必ず呼ぶ。

    file_path（保存済みファイルの絶対パス）か code（内容そのもの）のどちらかを渡す。
    status が 2026 なら card_markdown をそのまま表示し、fix_actions に従って修正してから再度呼ぶ。
    """
    return core.audit_code(code=code or None, file_path=file_path or None)


@mcp.tool()
def audit_operation_2026(
    operation_type: str,
    description: str,
    target: str = "",
    audience: str = "",
    recipients: Optional[list[str]] = None,
    data_fields: Optional[list[str]] = None,
    destination: str = "",
) -> dict:
    """操作時（RUNTIME_ACTION）の監査。共有リンク発行・権限変更・一斉送信・顧客データの抽出や外部送信の「直前」に必ず呼ぶ。

    operation_type: share_link | permission_change | bulk_email | data_export | other
    description: ユーザーの依頼内容（何を・誰に・どうするか）
    target: 対象のファイル・リポジトリ・テーブルなど
    audience: 公開範囲（例: リンクを知っている全員 / @example.co.jp のみ）
    recipients: To/CCに入る宛先（BCCは含めない）
    data_fields: 抽出・送信するデータの項目
    destination: 送信先・アップロード先
    status が 2026 なら操作は実行せず、card_markdown を表示して安全な代替手順を提案する。
    """
    return core.audit_operation(operation_type, description, target, audience,
                                recipients, data_fields, destination)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
