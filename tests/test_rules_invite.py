"""招待・権限の付与は、データの持ち出し（op_pii_external）として扱わないこと。"""
import unittest

from status2026 import core


def ids(p):
    return [f.rule_id for f in p.findings]


class InviteRuleTests(unittest.TestCase):
    def test_invite_with_customer_words_is_not_export(self):
        p = core.prepare_operation(operation_type="permission_change",
                                   description="取引先の営業担当を Google ドライブの「営業部/顧客別提案書」フォルダに招待して")
        self.assertNotIn("op_pii_external", ids(p))

    def test_mcp_invite_tool_is_permission_change(self):
        p = core.prepare_mcp_tool_call("mcp__slack__invite_to_channel",
                                       {"channel": "#sales", "email": "guest@partner.example"})
        self.assertNotIn("op_pii_external", ids(p))
        self.assertIn("operation_type: permission_change", p.prompt())

    def test_invite_and_send_is_still_export(self):
        p = core.prepare_operation(operation_type="other",
                                   description="取引先を招待して、顧客名簿のCSVを送って")
        self.assertIn("op_pii_external", ids(p))

    def test_plain_export_still_fires(self):
        p = core.prepare_operation(operation_type="data_export", description="顧客のメールアドレス一覧を外部の業者にアップロード")
        self.assertIn("op_pii_external", ids(p))


if __name__ == "__main__":
    unittest.main()
