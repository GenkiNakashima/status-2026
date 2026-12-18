"""ブラウザ拡張用のローカルAPI（status2026.local_api）。"""
import http.client
import json
import os
import tempfile
import threading
import time
import unittest

from status2026 import local_api as server

ORIGIN = f"chrome-extension://{server.EXTENSION_ID}"
DANGER = {"status": 2026, "category": "secret_hardcoded", "incident_ids": [], "warning_quote": "鍵を門柱に貼るとは何事か！{{CASE}}",
          "solution_sage_id": "seimei", "solution_quote": "鍵は封印の箱に納めよ。", "fix_actions": "鍵を環境変数に移す"}
SAFE = {"status": 200, "category": None, "incident_ids": [], "warning_quote": "", "solution_sage_id": None,
        "solution_quote": "", "fix_actions": ""}


def fake_model(out, delay_after_status=0.0, total=0.0):
    """status を先に出し、少し待ってから残りを出すモデルの代わり。"""
    def fn(prompt, deadline, on_update=None, schema=None):
        if on_update:
            on_update({"status": out["status"]})
        time.sleep(delay_after_status)
        if time.time() > deadline:
            return None, "deadline"
        if on_update:
            on_update({k: v for k, v in out.items()})
        time.sleep(total)
        return out, ""
    return fn


def run(req, **kw):
    events = []
    server.audit_stream(req, events.append, **kw)
    return events


def types(events):
    return [e["type"] for e in events]


class AuditStreamTests(unittest.TestCase):
    def setUp(self):
        self.env = dict(os.environ)
        os.environ["STATUS2026_STATE_DIR"] = tempfile.mkdtemp()
        os.environ["STATUS2026_HOOK_MODEL"] = "risky"

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env)

    def test_repo_public_is_decided_by_rules_immediately(self):
        ev = run({"action": "repo_visibility", "repo": "me/status2026-sandbox", "to": "public"},
                 model_fn=fake_model(SAFE, delay_after_status=0.2))
        dec = next(e for e in ev if e["type"] == "decision")
        self.assertEqual((dec["status"], dec["source"]), (2026, "rules"))
        self.assertEqual(types(ev).index("decision"), 1)
        self.assertIn("世界中の誰でも", dec["plain"])
        self.assertEqual(types(ev)[-2:], ["card", "done"])

    def test_private_change_is_not_applicable(self):
        ev = run({"action": "repo_visibility", "repo": "me/x", "to": "private"}, model_fn=fake_model(DANGER))
        self.assertEqual(next(e for e in ev if e["type"] == "decision")["status"], 200)

    def test_model_status_decides_before_quotes_arrive(self):
        ev = run({"action": "gist", "public": True, "files": [{"name": "notes.md", "content": "# メモ\n今日の作業"}]},
                 model_fn=fake_model(DANGER, delay_after_status=0.3))
        dec = next(e for e in ev if e["type"] == "decision")
        self.assertEqual((dec["status"], dec["source"]), (2026, "model"))
        self.assertLess(dec["ms"], 250)  # 先頭の status だけで決まる
        partial = [e for e in ev if e["type"] == "partial"]
        self.assertEqual([p["field"] for p in partial], ["warning", "solution", "fix_actions"])
        self.assertNotIn("{{CASE}}", partial[0]["quote"])
        # 拡張が賢人のアイコンを出せるように、だれのセリフかを ID で渡す
        self.assertEqual([p.get("sage_id") for p in partial[:2]], ["michinaga", "seimei"])
        self.assertLess(types(ev).index("decision"), types(ev).index("partial"))

    def test_safe_gist_passes(self):
        ev = run({"action": "gist", "public": True, "files": [{"name": "hello.py", "content": "print('hi')\n"}]},
                 model_fn=fake_model(SAFE))
        self.assertEqual(next(e for e in ev if e["type"] == "decision")["status"], 200)
        self.assertNotIn("card", types(ev))

    def test_secret_gist_is_not_checked(self):
        ev = run({"action": "gist", "public": False, "files": [{"name": ".env", "content": "X=1"}]}, model_fn=fake_model(DANGER))
        self.assertEqual(next(e for e in ev if e["type"] == "decision")["status"], 200)

    def test_env_file_commit_is_blocked_by_filename(self):
        ev = run({"action": "commit", "repo": "me/s", "files": [{"path": "config/.env", "content": "DEBUG=1\n"}]},
                 model_fn=fake_model(SAFE))
        dec = next(e for e in ev if e["type"] == "decision")
        self.assertEqual((dec["status"], dec["source"]), (2026, "rules"))
        self.assertIn(".env", dec["plain"])

    def test_model_unavailable_falls_back_to_rules(self):
        def down(prompt, deadline, on_update=None, schema=None):
            return None, "URLError: refused"
        ev = run({"action": "gist", "public": True, "files": [{"name": "app.py", "content": 'api_key = "sk-live-99999"\n'}]},
                 model_fn=down)
        card = next(e for e in ev if e["type"] == "card")
        self.assertEqual(card["result"]["engine"], "fallback-rules")
        ev = run({"action": "gist", "public": True, "files": [{"name": "a.md", "content": "hello"}]}, model_fn=down)
        dec = next(e for e in ev if e["type"] == "decision")
        self.assertEqual((dec["status"], dec["source"]), (200, "rules"))

    def test_deadline_settles_with_rules(self):
        def slow(prompt, deadline, on_update=None, schema=None):
            time.sleep(max(0, deadline - time.time()) + 0.2)
            return None, "deadline"
        t = time.time()
        ev = run({"action": "gist", "public": True, "files": [{"name": "a.md", "content": "hello"}]},
                 model_fn=slow, deadline_seconds=0.5)
        self.assertLess(time.time() - t, 1.5)
        dec = next(e for e in ev if e["type"] == "decision")
        self.assertEqual((dec["status"], dec["source"]), (200, "timeout"))

    def test_model_exception_does_not_wait_for_the_deadline(self):
        def boom(prompt, deadline, on_update=None, schema=None):
            raise RuntimeError("IncompleteRead")
        t = time.time()
        ev = run({"action": "gist", "public": True, "files": [{"name": "a.md", "content": "hello"}]},
                 model_fn=boom, deadline_seconds=5)
        self.assertLess(time.time() - t, 1.0)
        self.assertEqual(next(e for e in ev if e["type"] == "decision")["source"], "rules")

    def test_contact_list_in_public_gist_is_2026(self):
        csv = "name,email,phone\n山田,a@example.com,090-0000-1111\n佐藤,b@example.com,080-0000-2222\n"
        ev = run({"action": "gist", "public": True, "files": [{"name": "customers.csv", "content": csv}]},
                 model_fn=fake_model(SAFE))
        dec = next(e for e in ev if e["type"] == "decision")
        self.assertEqual((dec["status"], dec["source"]), (2026, "rules"))
        self.assertIn("個人情報", dec["plain"])

    def test_any_dangerous_file_blocks_the_commit(self):
        def by_file(prompt, deadline, on_update=None, schema=None):
            out = DANGER if "secrets.py" in prompt else SAFE
            return fake_model(out)(prompt, deadline, on_update, schema)
        ev = run({"action": "commit", "repo": "me/s", "files": [{"path": "README.md", "content": "# x"},
                                                                {"path": "src/secrets.py", "content": "x = 1"}]},
                 model_fn=by_file)
        self.assertEqual(next(e for e in ev if e["type"] == "decision")["status"], 2026)
        self.assertEqual(next(e for e in ev if e["type"] == "card")["label"], "src/secrets.py")


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = dict(os.environ)
        os.environ["STATUS2026_STATE_DIR"] = tempfile.mkdtemp()
        os.environ["STATUS2026_MODEL_DISABLED"] = "1"
        cls.srv = server.serve(0)
        cls.port = cls.srv.server_address[1]
        server.Handler.port = cls.port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.token = server.load_or_create_token()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        os.environ.clear()
        os.environ.update(cls.env)

    def req(self, method, path, body=None, origin=ORIGIN, token=True, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Content-Type": "application/json", "Host": host or f"127.0.0.1:{self.port}"}
        if origin:
            h["Origin"] = origin
        if token:
            h["Authorization"] = f"Bearer {self.token}"
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        r = c.getresponse()
        data = r.read().decode()
        c.close()
        return r.status, data

    def test_token_file_is_private(self):
        self.assertEqual(oct(server.token_path().stat().st_mode & 0o777), "0o600")

    def test_rejects_other_origins_hosts_and_missing_token(self):
        self.assertEqual(self.req("POST", "/v1/health", {}, origin="https://evil.example")[0], 403)
        self.assertEqual(self.req("POST", "/v1/health", {}, origin=None)[0], 403)
        self.assertEqual(self.req("POST", "/v1/health", {}, host="evil.example")[0], 403)
        self.assertEqual(self.req("POST", "/v1/health", {}, token=False)[0], 401)
        self.assertEqual(self.req("POST", "/v1/health", {})[0], 200)
        self.assertEqual(self.req("GET", "/v1/health")[0], 405)  # Chrome は拡張からの GET に Origin を付けない

    def test_audit_streams_ndjson(self):
        st, data = self.req("POST", "/v1/audit", {"action": "repo_visibility", "repo": "me/s", "to": "public"})
        self.assertEqual(st, 200)
        ev = [json.loads(l) for l in data.splitlines()]
        self.assertEqual(types(ev), ["rules", "decision", "card", "done"])
        self.assertEqual(ev[2]["result"]["engine"], "fallback-rules")

    def test_bad_request(self):
        self.assertEqual(self.req("POST", "/v1/audit", {"action": "nope"})[0], 400)


if __name__ == "__main__":
    unittest.main()


class _SSE(__import__("http.server").server.BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _SSE.seen.append(body)
        text = json.dumps(DANGER, ensure_ascii=False)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for i in range(0, len(text), 7):  # vLLM のように少しずつ
            chunk = {"choices": [{"delta": {"content": text[i:i + 7]}}]}
            self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *a):
        pass


class StreamClientTests(unittest.TestCase):
    def test_stream_parses_sse_and_reports_status_first(self):
        from http.server import HTTPServer
        from status2026 import model_client
        srv = HTTPServer(("127.0.0.1", 0), _SSE)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        env = dict(os.environ)
        try:
            os.environ["STATUS2026_STATE_DIR"] = tempfile.mkdtemp()
            os.environ.pop("STATUS2026_MODEL_DISABLED", None)
            updates = []
            out, err = model_client.stream("p", time.time() + 5, updates.append, schema={"type": "object"},
                                           base_url=f"http://127.0.0.1:{srv.server_port}/v1")
        finally:
            srv.shutdown()
            srv.server_close()
            os.environ.clear()
            os.environ.update(env)
        self.assertEqual(err, "")
        self.assertEqual(out, DANGER)
        self.assertEqual(updates[0], {"status": 2026})
        self.assertEqual(updates[-1]["fix_actions"], DANGER["fix_actions"])
        self.assertTrue(_SSE.seen[-1]["stream"])
        self.assertIn("response_format", _SSE.seen[-1])


class BrowserRulesTest(unittest.TestCase):
    """画面から公開するファイルだけに足したルール（個人の連絡先の一覧・ランダムな秘密の値）。"""

    def kinds(self, content, name="settings.py"):
        from status2026 import core
        return {(f.rule_id, f.severity) for f in core.prepare_file(name, content).findings}

    def test_random_secret_is_high(self):
        b1 = "DEBUG = True\nALLOWED_HOSTS = ['*']\nSECRET_KEY = 'q8w$7x!k2m@z9v#r4t6y1u3i5o0p-a&s'\n"
        self.assertIn(("random_secret", "high"), self.kinds(b1))
        hex32 = "0123456789abcdef"[::-1] + "0123456789abcdef"  # 32文字の16進（鍵の形の値を直書きしない：gitleaks 対策）
        self.assertIn(("random_secret", "high"), self.kinds(f"api_key = '{hex32}'\n"))

    def test_placeholder_or_env_is_not_high(self):
        for c in ("SECRET_KEY = 'your-secret-key-here-change-me'\n", "SECRET_KEY = os.environ['SECRET_KEY']\n",
                  "token = 'abc123'\n"):
            self.assertNotIn("random_secret", {k for k, _ in self.kinds(c)}, c)

    def test_contact_list(self):
        csv = "name,email,phone\n山田,a@example.com,090-0000-1111\n佐藤,b@example.com,080-0000-2222\n"
        self.assertIn(("pii_list", "high"), self.kinds(csv, "customers.csv"))
        self.assertNotIn("pii_list", {k for k, _ in self.kinds("連絡先: support@acme.example\n", "README.md")})
        self.assertNotIn("pii_list", {k for k, _ in self.kinds("released 2026-12-17, build 1-2-3\n", "NOTES.md")})
