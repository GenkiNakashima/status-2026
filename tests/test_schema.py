"""構造化出力の JSON Schema（prompting.output_schema）が、プロンプトの候補から作られること。"""
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from status2026 import core, model_client, prompting

ROOT = Path(__file__).resolve().parents[1]


class OutputSchemaTests(unittest.TestCase):
    def test_candidates_from_prompt(self):
        p = core.prepare_code("DEBUG = True\nALLOWED_HOSTS = ['*']\n", "settings/production.py")
        sc = prompting.output_schema(p.prompt(), list(core.CATEGORIES))["properties"]
        self.assertEqual(sc["category"]["enum"], p.categories + [None])
        self.assertEqual(sc["incident_ids"]["items"]["enum"], [c["id"] for c in p.candidates])
        self.assertEqual(sc["solution_sage_id"]["enum"], [s["id"] for s in p.solution_sages] + [None])
        self.assertEqual(list(sc), prompting.OUTPUT_KEYS)

    def test_no_findings_allows_every_category(self):
        p = core.prepare_operation(operation_type="other", description="名簿を私用のメールに送って")
        sc = prompting.output_schema(p.prompt(), list(core.CATEGORIES))["properties"]
        self.assertEqual(sc["category"]["enum"], list(core.CATEGORIES) + [None])

    def test_gold_answers_fit_the_schema(self):
        for f in (ROOT / "training" / "holdout" / "holdout.jsonl",):
            for line in f.read_text(encoding="utf-8").splitlines():
                r = json.loads(line)
                sc = prompting.output_schema(r["prompt"], list(core.CATEGORIES))["properties"]
                o = json.loads(r["completion"])
                self.assertIn(o["category"], sc["category"]["enum"])
                self.assertIn(o["solution_sage_id"], sc["solution_sage_id"]["enum"])
                for i in o["incident_ids"]:
                    self.assertIn(i, sc["incident_ids"]["items"]["enum"])


class _Stub(BaseHTTPRequestHandler):
    reject_schema = False
    bodies: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Stub.bodies.append(body)
        if _Stub.reject_schema and "response_format" in body:
            self.send_response(400)
            self.end_headers()
            return
        out = {"status": 200, "category": None, "incident_ids": [], "warning_quote": "", "solution_sage_id": None,
               "solution_quote": "", "fix_actions": ""}
        data = json.dumps({"choices": [{"message": {"content": json.dumps(out)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class GenerateSchemaTests(unittest.TestCase):
    def setUp(self):
        self.srv = HTTPServer(("127.0.0.1", 0), _Stub)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}/v1"
        _Stub.bodies.clear()
        self.env = dict(os.environ)

    def tearDown(self):
        self.srv.shutdown()
        os.environ.clear()
        os.environ.update(self.env)
        _Stub.reject_schema = False

    def test_schema_sent_by_default(self):
        os.environ.pop("STATUS2026_MODEL_SCHEMA", None)
        self.assertIsNotNone(model_client.generate("p", base_url=self.url, timeout=5, schema={"type": "object"}))
        self.assertIn("response_format", _Stub.bodies[-1])

    def test_schema_off(self):
        os.environ["STATUS2026_MODEL_SCHEMA"] = "0"
        model_client.generate("p", base_url=self.url, timeout=5, schema={"type": "object"})
        self.assertNotIn("response_format", _Stub.bodies[-1])

    def test_retry_without_schema_when_unsupported(self):
        _Stub.reject_schema = True
        out = model_client.generate("p", base_url=self.url, timeout=5, schema={"type": "object"})
        self.assertEqual(out["status"], 200)
        self.assertEqual(len(_Stub.bodies), 2)
        self.assertNotIn("response_format", _Stub.bodies[-1])


if __name__ == "__main__":
    unittest.main()
