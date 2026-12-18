"""python -m unittest discover -s tests"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("STATUS2026_STATE_DIR", tempfile.mkdtemp(prefix="status2026-test-"))  # ~/.cache を汚さない
sys.path.insert(0, str(ROOT))

from status2026 import core, rules  # noqa: E402

DEMO_CODE = '''from flask import Flask
DEBUG = True
api_key = "sk-live-99999"
app = Flask(__name__)
'''


class FakeModel(BaseHTTPRequestHandler):
    """独自モデルの代わりに決まったJSONを返すOpenAI互換サーバー。"""
    reply: dict = {}
    last_prompt = ""

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeModel.last_prompt = body["messages"][0]["content"]
        content = "```json\n" + json.dumps(FakeModel.reply, ensure_ascii=False) + "\n```"
        data = json.dumps({"choices": [{"message": {"role": "assistant", "content": content}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class FallbackTests(unittest.TestCase):
    def setUp(self):
        os.environ["STATUS2026_MODEL_DISABLED"] = "1"

    def tearDown(self):
        os.environ.pop("STATUS2026_MODEL_DISABLED", None)

    def test_demo_code_is_2026_and_secret_is_masked(self):
        r = core.audit_code(code=DEMO_CODE)
        self.assertEqual(r["status"], 2026)
        self.assertEqual(r["category"], "secret_hardcoded")
        self.assertEqual(r["engine"], "fallback-rules")
        self.assertNotIn("sk-live-99999", json.dumps(r, ensure_ascii=False))
        self.assertIn("HTTP 2026: Incident Inevitable", r["card_markdown"])
        self.assertIn("⚡ 【警告：藤原道長（1013年・摂関政治準備期）】", r["card_markdown"])
        self.assertIn("💡 【解決の知恵：", r["card_markdown"])
        self.assertIn("具体的な修正アクション", r["card_markdown"])
        self.assertNotIn("{{CASE}}", r["card_markdown"])
        self.assertTrue(r["incident_2026"]["verified_case"])

    def test_preparation_phase_cases_for_test_settings(self):
        r = core.audit_code(code="app.run(debug=True)\n")
        self.assertEqual(r["category"], "access_control")
        self.assertEqual(r["solution"]["name"], "紫式部")
        self.assertIn("ZOZO（開発環境経由）", r["incident_2026"]["reference_case"])
        self.assertIn("コマツ", r["incident_2026"]["reference_case"])
        self.assertNotIn("楽天証券", r["card_markdown"])  # 楽天証券はKARTE（外部連携）の事例

    def test_no_case_uses_generic_wording(self):
        r = core.audit_operation("bulk_email", "顧客150名にToで一斉送信")
        self.assertFalse(r["incident_2026"]["verified_case"])
        self.assertIn("数多の家々", r["warning"]["quote"])

    def test_safe_and_placeholder_code_is_200(self):
        self.assertEqual(core.audit_code(code='import os\nAPI_KEY = os.environ["API_KEY"]\n')["status"], 200)
        r = core.audit_code(code='api_key: "your_api_key_here"\npassword: "changeme"\n',
                            file_path="config/settings.example.yaml")
        self.assertEqual(r["status"], 200)
        r = core.audit_code(code='client = Billing(api_key="sk_test_dummy000")\n', file_path="tests/test_billing.py")
        self.assertEqual(r["status"], 200)

    def test_injection_and_webhook(self):
        sql = 'rows = db.execute(f"SELECT * FROM users WHERE name = \'{name}\'")\n'
        self.assertEqual(core.audit_code(code=sql)["category"], "injection")
        hook = '@app.post("/webhooks/payment")\ndef h():\n    return "", 204\n'
        self.assertEqual(core.audit_code(code=hook)["category"], "external_integration")

    def test_operations(self):
        self.assertEqual(core.audit_operation("share_link", "顧客一覧をリンクを知っている全員に共有")["status"], 2026)
        self.assertEqual(core.audit_operation("share_link", "@acme.co.jp のメンバーだけに共有")["status"], 200)
        self.assertEqual(core.audit_operation("bulk_email", "顧客150名にToで一斉送信")["status"], 2026)
        self.assertEqual(core.audit_operation("bulk_email", "顧客150名に配信ツールで1通ずつ送る")["status"], 200)
        r = core.audit_operation("data_export", "会員の氏名とメールを外部業者にアップロード")
        self.assertEqual(r["category"], "data_export_external")
        self.assertIn("KARTE", r["incident_2026"]["reference_case"])
        self.assertEqual(core.audit_command("gsutil iam ch allUsers:objectViewer gs://b")["status"], 2026)
        self.assertEqual(core.audit_command("ls -la")["status"], 200)

    def test_mcp_tool_call_drive_public_share(self):
        r = core.audit_mcp_tool_call("mcp__Google_Drive__share_file",
                                     {"fileId": "abc", "type": "anyone", "role": "reader"})
        self.assertEqual(r["status"], 2026)
        rcpts = {"to": [f"user{i}@example.com" for i in range(12)], "subject": "案内"}
        self.assertEqual(core.audit_mcp_tool_call("mcp__Gmail__send_message", rcpts)["status"], 2026)
        self.assertEqual(core.audit_mcp_tool_call("mcp__Gmail__send_message", {"to": ["a@example.com"]})["status"], 200)

    def test_english_word_followed_by_japanese(self):
        # re.ASCII により、英単語の直後に日本語が続いても \b が効く
        self.assertEqual(core.audit_operation("bulk_email", "価格改定のお知らせを顧客300名にBCCで送る")["status"], 200)
        r = core.audit_operation("permission_change", "社内ツールのリポジトリをpublicに変更")
        self.assertEqual(r["status"], 2026)
        self.assertEqual(r["category"], "permission_change")
        self.assertEqual(core.audit_operation("bulk_email", "顧客300名にToで一斉送信")["status"], 2026)

    def test_added_code_rules(self):
        def rule_ids(code, path=None):
            return {f.rule_id for f in rules.scan_code(code, path)}

        cases = {
            "sql_concat": [
                'return db.Query("SELECT id FROM users WHERE name = \'" + name + "\'")',              # Go
                'ResultSet rs = stmt.executeQuery("SELECT id FROM users WHERE name = \'" + name + "\'");',  # Java
            ],
            "sql_format": ['sql = "SELECT id FROM users WHERE name = \'{}\'".format(name)'],
            "debug_true": ['app.config["DEBUG"] = True', "APP_DEBUG=true"],
            "generic_secret": ["'password' => 'Zq8vT2mLp9rX4kW',"],  # gitleaks:allow（テスト用のダミー）
            "default_password": ["'password' => 'admin123',"],
        }
        for rule_id, codes in cases.items():
            for code in codes:
                self.assertIn(rule_id, rule_ids(code), code)
        # 似ているが安全な書き方は拾わない
        safe = [
            'return db.Query("SELECT id FROM users WHERE name = $1", name)',
            'ps = conn.prepareStatement("SELECT id FROM users WHERE name = ?");',
            'cur.execute("SELECT id FROM users WHERE name = %s", (name,))',
            'app.config["DEBUG"] = os.environ.get("FLASK_DEBUG") == "1"',
            "APP_DEBUG=false",
            "'password' => env('DB_PASSWORD'),",
        ]
        for code in safe:
            self.assertEqual(rule_ids(code), set(), code)
        self.assertEqual(core.audit_code(code="APP_DEBUG=true\n", file_path=".env.production")["category"],
                         "access_control")

    def test_solution_pool_without_findings_offers_all_sages(self):
        prepared = core.prepare_code("def add(a, b):\n    return a + b\n", "app/util.py")
        self.assertEqual(prepared.categories, [])
        self.assertEqual([s["id"] for s in prepared.solution_sages], ["murasaki", "seimei", "sweyn"])
        self.assertIn("- sweyn | ", prepared.prompt())
        # 分類があるときは従来どおり類型ごとの解決役
        self.assertEqual([s["id"] for s in core.solution_pool(["injection"])], ["seimei"])

    def test_candidates_without_findings_are_all_verified_incidents(self):
        prepared = core.prepare_code("def add(a, b):\n    return a + b\n", "app/util.py")
        self.assertEqual([c["id"] for c in prepared.candidates], [i["id"] for i in core.INCIDENTS])
        self.assertTrue(all(c["verified"] for c in prepared.candidates))
        for inc in core.INCIDENTS:
            self.assertIn(f"- {inc['id']} | ", prepared.prompt())
        # 分類があるときは従来どおり、その分類の事例を最大5件
        self.assertLessEqual(len(core.candidates_for(["external_integration"])), 5)
        self.assertEqual(core.candidates_for(["weak_auth"]), [core.INCIDENTS_BY_ID["asahi-2025"]])

    def test_only_verified_incidents_are_used(self):
        self.assertTrue(all(i["verified"] for i in core.INCIDENTS))
        self.assertNotIn("todo-zozo", [i["id"] for i in core.INCIDENTS])


class ModelPathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeModel)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        os.environ["STATUS2026_MODEL_BASE_URL"] = f"http://127.0.0.1:{cls.server.server_port}/v1"
        os.environ.pop("STATUS2026_MODEL_DISABLED", None)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        os.environ.pop("STATUS2026_MODEL_BASE_URL", None)

    def test_model_output_is_used_and_facts_come_from_table(self):
        FakeModel.reply = {"status": 2026, "category": "secret_hardcoded",
                           "incident_ids": ["zozo-devenv-2026", "karte-plaid-2026"],
                           "warning_quote": "油断するでない。{{CASE}}と同じ末路ぞ。",
                           "solution_sage_id": "murasaki", "solution_quote": "鍵は唐櫃に。",
                           "fix_actions": ["キーを環境変数へ", "DEBUGをFalseへ"]}
        r = core.audit_code(code=DEMO_CODE)
        self.assertEqual(r["engine"], "custom-model:status2026")
        self.assertEqual(r["warning"]["quote"], "油断するでない。ZOZO・プレイド（KARTE）と同じ末路ぞ。")
        self.assertEqual(r["solution"]["name"], "紫式部")
        self.assertEqual(r["fix_actions"], "キーを環境変数へ、DEBUGをFalseへ")
        self.assertTrue(all(c["source_url"].startswith("https://") for c in r["incident_2026"]["cases"]))
        self.assertIn("### incident_candidates", FakeModel.last_prompt)
        self.assertNotIn("sk-live-99999", FakeModel.last_prompt)

    def test_invented_incident_is_dropped(self):
        FakeModel.reply = {"status": 2026, "category": "secret_hardcoded", "incident_ids": ["made-up-corp-2026"],
                           "warning_quote": "{{CASE}}に学べ", "solution_sage_id": "seimei",
                           "solution_quote": "封印せよ", "fix_actions": "f"}
        r = core.audit_code(code=DEMO_CODE)
        self.assertEqual(r["incident_2026"]["cases"], [])
        self.assertFalse(r["incident_2026"]["verified_case"])
        self.assertEqual(r["warning"]["quote"], "数多の家々に学べ")

    def test_company_name_written_by_model_is_replaced(self):
        FakeModel.reply = {"status": 2026, "category": "access_control", "incident_ids": ["komatsu-2026"],
                           "warning_quote": "楽天証券と同じ末路ぞ！", "solution_sage_id": "murasaki",
                           "solution_quote": "御簾を掛けよ", "fix_actions": "f"}
        r = core.audit_code(code="app.run(debug=True)\n")
        self.assertNotIn("楽天証券", r["warning"]["quote"])
        self.assertIn("コマツ", r["warning"]["quote"])

    def test_guard_overrides_model_200_on_high_risk(self):
        FakeModel.reply = {"status": 200}
        r = core.audit_code(code=DEMO_CODE)
        self.assertEqual(r["status"], 2026)
        self.assertIn("引き上げ", r["engine_note"])

    def test_model_can_clear_medium_findings(self):
        FakeModel.reply = {"status": 200}
        r = core.audit_code(code="DEBUG = True\n", file_path="settings/local.py")
        self.assertEqual(r["status"], 200)


class HookTests(unittest.TestCase):
    def run_hook(self, mode, payload):
        env = dict(os.environ, STATUS2026_MODEL_DISABLED="1")
        return subprocess.run([sys.executable, str(ROOT / "hooks" / "audit_hook.py"), mode],
                              input=json.dumps(payload), capture_output=True, text=True, env=env, timeout=30)

    def test_post_write_blocks_vulnerable_file(self):
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as fh:
            fh.write(DEMO_CODE)
        try:
            p = self.run_hook("code", {"tool_name": "Write", "tool_input": {"file_path": fh.name}})
            self.assertEqual(p.returncode, 2)
            self.assertIn("[Status 2026]", p.stderr)
            self.assertNotIn("sk-live-99999", p.stderr)
        finally:
            os.unlink(fh.name)

    def test_ignore_file_marker_only_works_under_training(self):
        marker = "# status2026: ignore-file\n"
        cases = [("training", marker, 0),                    # training/ 以下で印あり → 監査しない
                 ("training", "", 2),                        # 印がなければ training/ でも監査する
                 ("training", "\n" * 5 + marker, 2),         # 6行目以降の印は無効
                 ("src", marker, 2)]                         # training/ 以外では印があっても監査する
        for folder, header, expected in cases:
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / folder / "cases.py"
                path.parent.mkdir()
                path.write_text(header + DEMO_CODE, encoding="utf-8")
                p = self.run_hook("code", {"tool_name": "Write", "tool_input": {"file_path": str(path)}})
                self.assertEqual(p.returncode, expected, (folder, header))

    def test_pre_bash_blocks_public_bucket_and_allows_safe(self):
        p = self.run_hook("bash", {"tool_name": "Bash",
                                   "tool_input": {"command": "gsutil iam ch allUsers:objectViewer gs://b"}})
        self.assertEqual(p.returncode, 2)
        p = self.run_hook("bash", {"tool_name": "Bash", "tool_input": {"command": "pytest -q"}})
        self.assertEqual(p.returncode, 0)

    def test_hook_ignores_own_tools(self):
        p = self.run_hook("operation", {"tool_name": "mcp__status-2026__audit_operation_2026",
                                        "tool_input": {"description": "リンクを知っている全員"}})
        self.assertEqual(p.returncode, 0)


class DatasetTests(unittest.TestCase):
    def test_seed_dataset_builds_and_validates(self):
        subprocess.run([sys.executable, str(ROOT / "training" / "build_dataset.py")], check=True,
                       capture_output=True)
        # eval.jsonl は v1 のまま残す（作り直さない）ので、v2 の決まりでは検証しない
        for name in ("seed.jsonl", "heldout.jsonl", "train.jsonl", "eval_promptv2.jsonl", "eval_ai.jsonl"):
            p = subprocess.run([sys.executable, str(ROOT / "training" / "build_dataset.py"), "--validate",
                                str(ROOT / "training" / "out" / name)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, (name, p.stdout))
        out = ROOT / "training" / "out"
        manifest = json.loads((out / "split_manifest.json").read_text(encoding="utf-8"))
        train_groups = set(manifest["train_groups"])
        self.assertFalse(set(manifest["eval_groups"]) & train_groups)
        self.assertFalse(set(manifest["eval_ai_groups"]) & train_groups)
        self.assertTrue(3000 <= manifest["train_rows"] <= 6000, manifest["train_rows"])
        self.assertEqual(manifest["eval_promptv2_rows"], 150)
        self.assertTrue(120 <= manifest["eval_ai_rows"] <= 180, manifest["eval_ai_rows"])

        def load(name):
            return [json.loads(l) for l in (out / name).read_text(encoding="utf-8").splitlines() if l.strip()]

        train = {r["prompt"] for r in load("train.jsonl")}
        for name in ("eval_promptv2.jsonl", "eval_ai.jsonl"):
            self.assertFalse(train & {r["prompt"] for r in load(name)}, name)
        self.assertTrue(all(r["case_type"] in ("ルール反応・安全", "ルール反応なし・危険") for r in load("eval_ai.jsonl")))

    def test_quote_checks(self):
        sys.path.insert(0, str(ROOT / "training"))
        import quotes as Q
        ok = "本番を前に、蔵の鍵を門柱に貼り付けておくとは何事か！その鍵ひとつで、{{CASE}}の二の舞となるぞ。"
        self.assertEqual(Q.quote_problems(ok, "warning"), [])
        self.assertTrue(Q.quote_problems(ok.replace("{{CASE}}", "あの家"), "warning"))  # {{CASE}} がない
        self.assertTrue(Q.quote_problems(ok + "{{CASE}}", "warning"))  # 2回
        self.assertTrue(Q.quote_problems("短すぎる{{CASE}}", "warning"))
        self.assertTrue(Q.quote_problems(ok.replace("本番を前に", "この世をば我が世とぞ思う"), "warning"))
        self.assertEqual(Q.bare_ascii("鍵は秘めた文箱（シークレットマネージャー）へ。「main」の枝も改めよ"), [])
        self.assertEqual(Q.bare_ascii("鍵は Secret Manager へ"), ["Secret", "Manager"])
        twice = "どなたに何をお許ししたか、帳面に残すものでございます。誰に何を許したか帳面に残すようになさいませ。"
        self.assertIn("帳面に残す", Q.repeated_phrases(twice))
        self.assertEqual(Q.repeated_phrases("習いにございます。備えにございます。"), [])

    def test_incident_policy_acceptable_sets(self):
        sys.path.insert(0, str(ROOT / "training"))
        import incident_policy as IP
        self.assertTrue(IP.acceptable_match(["zozo-devenv-2026"], ["karte-plaid-2026"]))
        self.assertTrue(IP.acceptable_match(["zozo-karte-2026", "karte-nikkei-2026"], ["karte-nikkei-2026"]))
        self.assertFalse(IP.acceptable_match(["asahi-2025"], ["zozo-devenv-2026"]))
        self.assertFalse(IP.acceptable_match([], ["asahi-2025"]))
        known = {i["id"] for i in core.INCIDENTS}
        self.assertTrue(all(set(v) <= known for v in IP.PRIMARY.values()))
        for gold in IP.PRIMARY.values():
            self.assertTrue(IP.acceptable_match(gold, gold))
            self.assertFalse(IP.acceptable_match(gold, []))
        self.assertTrue(IP.acceptable_match([], []))

    def test_validate_rejects_200_on_unmasked_high_finding(self):
        prepared = core.prepare_code(DEMO_CODE, "app.py")
        row = {"prompt": prepared.prompt(), "completion": json.dumps(
            {"status": 200, "category": None, "incident_ids": [], "warning_quote": "", "solution_sage_id": None,
             "solution_quote": "", "fix_actions": ""})}
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        try:
            p = subprocess.run([sys.executable, str(ROOT / "training" / "build_dataset.py"), "--validate", fh.name],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 1)
            self.assertIn("2026に引き上げ", p.stdout)
        finally:
            os.unlink(fh.name)


if __name__ == "__main__":
    unittest.main()


class EventSentenceTests(unittest.TestCase):
    """カードの文が、並ぶ社名の実際の出来事と食い違わないこと（実在企業への誤情報を出さない）。"""

    def test_matching_event_is_kept(self):
        t = "管理の座を奪われ、家中の商いまで止まった{{CASE}}を忘れたか。"
        self.assertEqual(core.fix_event_sentences(t, ["asahi-2025"]), t)
        # アサヒはパスワードの弱点を突かれた（盗まれたのではない）ので、「合言葉を盗まれ」は一般的な言い方に直す
        self.assertNotIn("盗まれ", core.fix_event_sentences("合言葉を盗まれ管理の座を奪われた{{CASE}}の話を聞いておらぬのか。",
                                                          ["asahi-2025"]))

    def test_event_of_another_company_is_made_generic(self):
        t = "門を開け放つとは何事か！試しの屋敷から本殿まで攻め込まれた{{CASE}}の話を、もう忘れたのか。"
        out = core.fix_event_sentences(t, ["komatsu-2026"])  # コマツは設定の不備で、攻撃を受けていない
        self.assertNotIn("攻め込まれ", out)
        self.assertTrue(out.startswith("門を開け放つとは何事か！"))

    def test_overstated_event_is_made_generic(self):
        t = "預け先（委託先）が破られ、客の名簿が流れた{{CASE}}を忘れたか。"
        self.assertEqual(core.fix_event_sentences(t, ["zozo-karte-2026"]), t)
        for ids in (["karte-rakutensec-2026"], ["karte-nikkei-2026"], ["zozo-karte-2026", "karte-francfranc-2026"]):
            self.assertNotIn("名簿が流れ", core.fix_event_sentences(t, ids), ids)

    def test_every_incident_has_source_and_type(self):
        for inc in core.INCIDENTS:
            self.assertTrue(inc["source_url"].startswith("https://"), inc["id"])
            self.assertIn(inc["source_type"], ("official", "press"), inc["id"])
        self.assertFalse([i for i in core.INCIDENTS if i["id"].startswith("todo-")])

    def test_unknown_event_claim_is_made_generic(self):
        self.assertNotIn("狙われ", core.fix_event_sentences("{{CASE}}のように狙われるぞ。", ["zozo-devenv-2026"]))

    def test_fallback_quotes_make_no_event_claims_about_cases(self):
        for cat, quotes in core.WARNING_SAGE["warning_quotes"].items():
            for q in quotes:
                for sent in core.re.split(r"(?<=[。！？])", q):
                    if "{{CASE}}" in sent:
                        self.assertIsNone(core.EVENT_VERB_RE.search(sent), (cat, sent))
