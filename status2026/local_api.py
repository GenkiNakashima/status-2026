"""ブラウザ拡張（extension/）から呼ぶローカルAPI。

  python -m status2026.local_api            # 127.0.0.1:8790 で待ち受ける
  python -m status2026.local_api --port 8791

- 127.0.0.1 だけで待ち受ける。Host が 127.0.0.1/localhost でないもの、Origin が拡張でないもの、トークンのないものは断る
- トークンは初回に作って <state_dir>/extension_token に置く（拡張の設定画面に貼る）
- 判定は Claude Code のフックと同じ core（ルール＋独自モデル）。秘密情報は core の中で mask_text を通してからモデルへ送る
- 結果は NDJSON で少しずつ返す：rules → decision（止めるか通すか）→ partial（セリフなど、届きしだい）→ card → done
  モデルの出力の先頭は status なので、decision は応答の最初の数トークンで出る。全体の上限（既定12秒）を過ぎたらルールだけで確定する
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import secrets
import sys
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import core, model_client, plain

# extension/manifest.json の "key" から決まる拡張のID（読み込む場所が変わっても同じ）
EXTENSION_ID = "lnfdldcbijgdabagigeioncdddcnpaoa"
DEFAULT_PORT = 8790
DEADLINE_SECONDS = 12.0
MAX_FILES = 20
MAX_FILE_CHARS = 200_000
MAX_BODY_BYTES = 8_000_000


def allowed_origins() -> set[str]:
    ids = os.environ.get("STATUS2026_EXTENSION_ID", EXTENSION_ID)
    return {f"chrome-extension://{i.strip()}" for i in ids.split(",") if i.strip()}


def token_path() -> Path:
    return model_client.state_dir() / "extension_token"


def load_or_create_token() -> str:
    p = token_path()
    if p.exists() and p.read_text().strip():
        return p.read_text().strip()
    p.parent.mkdir(parents=True, exist_ok=True)
    tok = secrets.token_urlsafe(32)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(tok)
    return tok


# ---------------------------------------------------------------- 画面の操作 → core の入力
@dataclass
class Item:
    label: str
    prepared: core.Prepared
    call_model: bool


class BadRequest(ValueError):
    pass


def _files(req: dict) -> list[dict]:
    files = req.get("files") or []
    if not isinstance(files, list) or not files:
        raise BadRequest("files がありません")
    out = []
    for f in files[:MAX_FILES]:
        path = str(f.get("path") or f.get("name") or "").strip() or "(名前なし)"
        content = f.get("content")
        if f.get("binary") or not isinstance(content, str):
            content = None
        elif len(content) > MAX_FILE_CHARS:
            content = content[:MAX_FILE_CHARS]
        out.append({"path": path, "content": content})
    return out


def build_items(req: dict) -> tuple[str, list[Item]]:
    action = req.get("action")
    mode = core.hook_call_mode()
    if action == "repo_visibility":
        repo = str(req.get("repo") or "(不明なリポジトリ)")
        if req.get("to", "public") != "public":
            return action, []
        p = core.prepare_operation("permission_change", f"GitHub のリポジトリ {repo} を public（誰でも見られる）にする",
                                   target=repo)
        return action, [Item(repo, p, mode != "never")]
    if action == "gist":
        if not req.get("public", True):
            return action, []
        # 公開の Gist は誰でも読めるので、ルールが何も拾わなくてもモデルに見せる（never のときだけ呼ばない）
        return action, [Item(f["path"], core.prepare_file(f["path"], f["content"]), mode != "never")
                        for f in _files(req)]
    if action == "commit":
        items = []
        for f in _files(req):
            p = core.prepare_file(f["path"], f["content"])
            # 画面からのコミットはまれで、まさに確かめたい中身なので、risky / always ではテキストのファイルはすべてモデルに見せる
            call = (mode in ("risky", "always") and f["content"] is not None) or \
                core.should_call_model(mode, p.findings, "code", path=f["path"], code=f.get("content"))
            items.append(Item(f["path"], p, call))
        return action, items
    raise BadRequest(f"知らない action です: {action!r}")


# ---------------------------------------------------------------- 判定（ストリーミング）
def _case_text(prepared: core.Prepared, ids) -> str:
    cand = {c["id"] for c in prepared.candidates}
    names = [core.INCIDENTS_BY_ID[i]["company"] for i in (ids or []) if i in cand]
    return "・".join(dict.fromkeys(names)) or core.NO_CASE_TEXT


def _partial_events(prepared: core.Prepared, fields: dict, sent: set) -> list[dict]:
    """閉じ終わったセリフ・修正アクションを、カードに差し込める形にする（社名の直書きは出さない。最後の card で置き換わる）。"""
    ev = []
    ids = fields.get("incident_ids") or []
    case = _case_text(prepared, ids)
    cand = {c["id"] for c in prepared.candidates}
    valid = [i for i in ids if i in cand]  # core.finish と同じく、候補にない事例は使わない
    w = fields.get("warning_quote")
    if w and "warning" not in sent and not core.foreign_company_mentioned(w, ids):
        sent.add("warning")
        ev.append({"type": "partial", "field": "warning", "sage_id": core.WARNING_SAGE["id"], "name": core.WARNING_SAGE["name"],
                   "title": core.WARNING_SAGE["card_title"], "quote": core.fix_event_sentences(w, valid).replace(core.prompting.CASE_TOKEN, case)})
    sid, q = fields.get("solution_sage_id"), fields.get("solution_quote")
    pool = {s["id"] for s in prepared.solution_sages}
    if q and sid in pool and "solution" not in sent and not core.foreign_company_mentioned(q, ids):
        sent.add("solution")
        sage = core.SAGES[sid]
        ev.append({"type": "partial", "field": "solution", "sage_id": sage["id"], "name": sage["name"], "title": sage["card_title"],
                   "quote": core.fix_event_sentences(q, valid).replace(core.prompting.CASE_TOKEN, case)})
    fx = fields.get("fix_actions")
    if fx and "fix" not in sent:
        sent.add("fix")
        ev.append({"type": "partial", "field": "fix_actions", "text": fx})
    return ev


def audit_stream(req: dict, emit, deadline_seconds: float = DEADLINE_SECONDS, model_fn=None) -> None:
    """判定して、出来た順に emit(dict) を呼ぶ。model_fn はテスト用（既定は model_client.stream）。"""
    model_fn = model_fn or model_client.stream
    start = time.time()
    deadline = start + deadline_seconds
    action, items = build_items(req)
    emit({"type": "rules", "action": action, "items": [
        {"label": it.label, "findings": [f.to_dict() for f in it.prepared.findings],
         "must_block": core._must_block(it.prepared.findings), "model": it.call_model} for it in items]})
    if not items:
        emit({"type": "decision", "status": 200, "source": "not_applicable", "plain": plain.OK, "ms": 0})
        emit({"type": "done"})
        return

    rule_status = [core.finish(it.prepared, None)["status"] for it in items]
    must_block = [core._must_block(it.prepared.findings) for it in items]
    model_status: dict[int, int] = {}
    from_model: set[int] = set()  # モデルの応答で status が決まった項目（使えずルールで埋めたものは含まない）
    decided: int | None = None
    lead: int | None = None

    decision_source, decision_ms = [""], [0]

    def decide(status: int, source: str, idx: int | None = None):
        nonlocal decided, lead
        if decided is not None:
            return
        decided = status
        decision_source[0], decision_ms[0] = source, int((time.time() - start) * 1000)
        if status == 2026 and lead is None:
            lead = idx
        it = items[lead] if lead is not None else items[0]
        cat = (it.prepared.categories or [None])[0]
        emit({"type": "decision", "status": status, "source": source, "ms": int((time.time() - start) * 1000),
              "plain": plain.explain(action, status, cat, it.prepared.findings)})

    for i, mb in enumerate(must_block):
        if mb:
            decide(2026, "rules", i)
            break

    q: queue.Queue = queue.Queue()
    called = [i for i, it in enumerate(items) if it.call_model]

    first_status_ms: dict[int, int] = {}

    def worker(i: int):
        p = items[i].prepared
        try:
            raw, err = model_fn(p.prompt(), deadline, on_update=lambda fields: q.put(("update", i, fields)),
                                schema=core.output_schema(p))
        except Exception as e:  # noqa: BLE001  ここで落ちると、上限まで待ってからルールになる（そうならないよう必ず done を返す）
            raw, err = None, f"{type(e).__name__}: {e}"
        q.put(("done", i, raw, err))

    for i in called:
        threading.Thread(target=worker, args=(i,), daemon=True).start()

    def settle_if_possible():
        if decided is not None:
            return
        statuses = [model_status[i] if i in model_status else (None if items[i].call_model else rule_status[i])
                    for i in range(len(items))]
        for i, st in enumerate(statuses):
            if st == 2026 or (st == 200 and must_block[i]):
                decide(2026, "model" if i in from_model and not must_block[i] else "rules", i)
                return
        if all(st == 200 for st in statuses):
            decide(200, "model" if from_model else "rules")

    settle_if_possible()
    raws: dict[int, dict | None] = {}
    errors: dict[int, str] = {}
    sent: set = set()
    pending = set(called)
    while pending:
        remaining = deadline - time.time()
        if remaining <= 0:
            break
        try:
            msg = q.get(timeout=remaining)
        except queue.Empty:
            break
        if msg[0] == "update":
            _, i, fields = msg
            if "status" in fields and i not in model_status:
                model_status[i] = fields["status"]
                from_model.add(i)
                first_status_ms[i] = int((time.time() - start) * 1000)
                if fields["status"] == 2026 and lead is None:
                    lead = i
                settle_if_possible()
            if i == lead and decided == 2026:
                for ev in _partial_events(items[i].prepared, fields, sent):
                    emit(ev)
        else:
            _, i, raw, err = msg
            pending.discard(i)
            raws[i], errors[i] = raw, err
            if raw is None and i not in model_status:
                model_status[i] = rule_status[i]  # モデルが使えなかった項目はルールで
            settle_if_possible()

    if decided is None:  # 上限を過ぎた：分かっている分はモデル、残りはルールで確定する
        final = [model_status.get(i, rule_status[i]) for i in range(len(items))]
        hit = next((i for i, st in enumerate(final) if st == 2026 or must_block[i]), None)
        decide(2026 if hit is not None else 200, "timeout", hit)
    for i in pending:
        errors[i] = f"判定の上限（{deadline_seconds:.0f}秒）を過ぎました"

    results = [core.finish(it.prepared, raws.get(i), errors.get(i) if it.call_model else None)
               for i, it in enumerate(items)]
    if decided == 2026:
        idx = lead if lead is not None and results[lead]["status"] == 2026 else \
            next((i for i, r in enumerate(results) if r["status"] == 2026), lead or 0)
        card = results[idx]
        if card["status"] != 2026:  # モデルが途中で切れて、ルールだけでは 200 になる項目：2026 の形に組み直す
            card = core.finish(items[idx].prepared, {"status": 2026}, "")
        cat = card.get("category")
        emit({"type": "card", "label": items[idx].label, "result": card,
              "plain": plain.explain(action, 2026, cat, card.get("findings")),
              "others": [{"label": items[i].label, "status": r["status"], "category": r.get("category")}
                         for i, r in enumerate(results) if i != idx and r["status"] == 2026]})
    total_ms = int((time.time() - start) * 1000)
    emit({"type": "done", "ms": total_ms})
    # 診断用の記録（中身は書かない）：判定の出どころ・時間、モデルの先頭の status までの時間・エラー
    parts = []
    for i, it in enumerate(items):
        if not it.call_model:
            parts.append(f"#{i} モデルなし")
        elif i in first_status_ms:
            parts.append(f"#{i} status {first_status_ms[i]}ms" + (f" エラー:{errors[i][:120]}" if errors.get(i) else ""))
        else:
            parts.append(f"#{i} status なし エラー:{(errors.get(i) or '不明')[:120]}")
    log(f"audit {action} 項目{len(items)} 判定 {decided}/{decision_source[0]} {decision_ms[0]}ms 全体 {total_ms}ms | " + " / ".join(parts))


def log(msg: str) -> None:
    sys.stderr.write(f"[status2026] {time.strftime('%H:%M:%S')} {msg}\n")
    sys.stderr.flush()


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "status2026"
    token = ""
    port = DEFAULT_PORT

    def _deny(self, code: int, msg: str):
        body = json.dumps({"error": msg}, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _check(self, need_token: bool = True) -> bool:
        host = (self.headers.get("Host") or "").lower()
        if host not in {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}:
            self._deny(403, "Host が違います")
            return False
        origin = self.headers.get("Origin")
        if origin not in allowed_origins():
            self._deny(403, "拡張以外からの呼び出しは受け付けません")
            return False
        if need_token and not secrets.compare_digest(self.headers.get("Authorization", ""), f"Bearer {self.token}"):
            self._deny(401, "トークンが違います")
            return False
        return True

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin", ""))
        self.send_header("Vary", "Origin")

    def do_OPTIONS(self):
        if not self._check(need_token=False):
            return
        self.send_response(204)
        self._cors()
        self.send_header("Access-Control-Allow-Methods", "POST")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.end_headers()

    def do_GET(self):
        # Chrome は拡張からの GET に Origin を付けないので、GET は受け付けない（接続テストも POST /v1/health）
        return self._deny(405, "POST で呼んでください")

    def _health(self):
        cfg = model_client.settings()
        body = json.dumps({"ok": True, "mode": core.hook_call_mode(), "model_disabled": cfg["disabled"],
                           "schema": cfg["schema"], "deadline_seconds": DEADLINE_SECONDS}).encode()
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path not in ("/v1/audit", "/v1/health"):
            return self._deny(404, "not found")
        if not self._check():
            return
        if self.path == "/v1/health":
            return self._health()
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BODY_BYTES:
            return self._deny(413, "大きすぎます")
        try:
            req = json.loads(self.rfile.read(n))
            build_items(req)  # 形の確認（中身はあとで使う）
        except (json.JSONDecodeError, BadRequest, AttributeError, TypeError) as e:
            return self._deny(400, str(e))
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        lock = threading.Lock()

        def emit(ev: dict):
            with lock:
                try:
                    self.wfile.write((json.dumps(ev, ensure_ascii=False) + "\n").encode())
                    self.wfile.flush()
                except OSError:
                    pass

        audit_stream(req, emit)
        self.close_connection = True

    def log_message(self, fmt, *args):  # 中身（コードなど）は記録しない
        log(f"{self.command} {self.path} {args[1] if len(args) > 1 else ''}")


def serve(port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    Handler.token = load_or_create_token()
    Handler.port = port
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Status 2026 ブラウザ拡張用のローカルAPI")
    ap.add_argument("--port", type=int, default=int(os.environ.get("STATUS2026_SERVER_PORT", DEFAULT_PORT)))
    args = ap.parse_args(argv)
    srv = serve(args.port)
    cfg = model_client.settings()
    print(f"Status 2026 ローカルAPI: http://127.0.0.1:{args.port}  （拡張ID {', '.join(sorted(allowed_origins()))}）")
    print(f"トークン: {token_path()}  （拡張の設定画面に貼ってください。例: pbcopy < {token_path()}）")
    print(f"モデル: {'使わない（ルールだけ）' if cfg['disabled'] else cfg['base_url']}  呼ぶ条件: {core.hook_call_mode()}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
