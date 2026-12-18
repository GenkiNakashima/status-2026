"""プラグインの MCP サーバー（.mcp.json が起動するモジュール）が、監査ツールを持つ MCP サーバーであること。
（ブラウザ拡張のローカルAPIで上書きしてしまい、MCP ツールが起動しなくなったことがあるため）"""
import asyncio
import importlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class McpEntryTests(unittest.TestCase):
    def test_mcp_json_module_is_the_mcp_server(self):
        args = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["status-2026"]["args"]
        module = args[args.index("-m") + 1]
        mod = importlib.import_module(module)
        self.assertTrue(hasattr(mod, "mcp"), f"{module} に MCP サーバー（mcp）がありません")
        names = {t.name for t in asyncio.run(mod.mcp.list_tools())}
        self.assertTrue({"audit_code_2026", "audit_operation_2026"} <= names, names)

    def test_local_api_is_separate(self):
        mod = importlib.import_module("status2026.local_api")
        self.assertFalse(hasattr(mod, "mcp"))


if __name__ == "__main__":
    unittest.main()
