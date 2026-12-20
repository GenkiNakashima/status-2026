"""Adaptionで学習した独自モデルの呼び出し（OpenAI互換の /chat/completions）。

配信先は環境変数で切り替えます。
  - ローカル（serving/serve_local.py や vLLM）: 既定の http://127.0.0.1:8765/v1
  - Together AI の専用エンドポイント: https://api-inference.together.ai/v1
標準ライブラリだけで動くので、hooks からも依存なしで呼べます。
"""
from __future__ import annotations

import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path

LAST_ERROR = ""


def settings() -> dict:
    return {
        "base_url": os.environ.get("STATUS2026_MODEL_BASE_URL", "http://127.0.0.1:8765/v1").rstrip("/"),
        "model": os.environ.get("STATUS2026_MODEL_NAME", "status2026"),
        "api_key": os.environ.get("STATUS2026_MODEL_API_KEY", ""),
        "timeout": float(os.environ.get("STATUS2026_MODEL_TIMEOUT", "30")),
        "disabled": os.environ.get("STATUS2026_MODEL_DISABLED", "") == "1",
        # 構造化出力（JSON Schema）で category・incident_ids・solution_sage_id を候補の中に限る。0 で切る
        "schema": os.environ.get("STATUS2026_MODEL_SCHEMA", "1") != "0",
    }


# ---- 起動中（コールドスタート）の扱い
# 0台から起動中のあいだ（最大 WARM_WINDOW 秒）は、フックの待ち時間を増やさないよう待ち時間を WARMING_TIMEOUT 秒に縮め、
# 間に合わなければすぐルールだけの判定にする。起動中かどうかは state_dir()/warming の時刻で決める。
#   warming : 起動を始めた時刻（warmup を送ったとき、または通常の呼び出しがタイムアウトしたときに書く）
#   last_ok : 最後に応答を得た時刻（成功したら warming を消す）
WARM_WINDOW = 300


def state_dir() -> Path:
    return Path(os.environ.get("STATUS2026_STATE_DIR") or Path.home() / ".cache" / "status2026")


def _stamp_age(name: str) -> float | None:
    try:
        return time.time() - float((state_dir() / name).read_text().strip())
    except (OSError, ValueError):
        return None


def _write_stamp(name: str) -> None:
    try:
        state_dir().mkdir(parents=True, exist_ok=True)
        (state_dir() / name).write_text(str(time.time()))
    except OSError:
        pass


def mark_warming() -> None:
    if not is_warming():
        _write_stamp("warming")


def mark_ok() -> None:
    _write_stamp("last_ok")
    try:
        (state_dir() / "warming").unlink()
    except OSError:
        pass


def is_warming() -> bool:
    age = _stamp_age("warming")
    return age is not None and age < float(os.environ.get("STATUS2026_WARM_WINDOW", WARM_WINDOW))


# Cloud Run は最後のリクエストから約5分で0台に戻る（2026年12月21日の実測。以前は8〜10分だった）。
# それより短くして、止まったあとに warmup が「起動済み」とみなして送らない、ということが起きないようにする
RECENT_OK_SECONDS = 240


def recently_ok(seconds: float = RECENT_OK_SECONDS) -> bool:
    age = _stamp_age("last_ok")
    return age is not None and age < seconds


def effective_timeout() -> float:
    cfg = settings()
    if is_warming():
        return min(cfg["timeout"], float(os.environ.get("STATUS2026_MODEL_WARMING_TIMEOUT", "3")))
    return cfg["timeout"]


def _is_timeout(e: Exception) -> bool:
    reason = getattr(e, "reason", e)
    return isinstance(e, (TimeoutError, socket.timeout)) or isinstance(reason, (TimeoutError, socket.timeout)) \
        or "timed out" in str(e)


def extract_json(text: str) -> dict | None:
    text = re.sub(r"```(?:json)?", "", text or "")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


# 正解の completion は最長約260トークン。ベースモデルが同じ言葉を繰り返して上限まで出し続けると遅くなるので抑える
MAX_TOKENS = 512


def call(prompt: str, base_url: str | None = None, model: str | None = None,
         api_key: str | None = None, timeout: float | None = None,
         max_tokens: int = MAX_TOKENS, schema: dict | None = None) -> tuple[dict | None, str, bool]:
    """(出力JSON, エラー文, 通信エラーかどうか) を返す。スレッドから呼んでよい。
    timeout を省くと effective_timeout()（起動中は短く）を使い、起動中の印（state_dir）を更新する。
    schema を渡すと、vLLM の構造化出力（response_format: json_schema）でその形の出力しか出せなくする。"""
    track = timeout is None
    cfg = settings()
    url = (base_url or cfg["base_url"]).rstrip("/") + "/chat/completions"
    body = {
        "model": model or cfg["model"],
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }
    if schema is not None:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "status2026", "schema": schema}}
    headers = {"Content-Type": "application/json"}
    key = api_key if api_key is not None else cfg["api_key"]
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout or effective_timeout()) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        if track and _is_timeout(e):
            mark_warming()  # 0台から起動中とみなし、この先しばらくは短い待ち時間で諦める
        return None, f"{type(e).__name__}: {e}", True
    if track:
        mark_ok()
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        return None, f"{type(e).__name__}: {e}", False
    parsed = extract_json(content)
    return parsed, "" if parsed is not None else "model output was not valid JSON", False


def generate(prompt: str, base_url: str | None = None, model: str | None = None,
             api_key: str | None = None, timeout: float | None = None, schema: dict | None = None) -> dict | None:
    """モデルの出力JSONを返す。接続失敗や形式不正のときは None（呼び出し側がフォールバック）。
    schema は STATUS2026_MODEL_SCHEMA=0 なら使わない。サーバーが構造化出力に対応していない（400/422）ときは、schema なしで1回だけ送り直す。"""
    global LAST_ERROR
    cfg = settings()
    if cfg["disabled"] and base_url is None:
        LAST_ERROR = "STATUS2026_MODEL_DISABLED=1"
        return None
    if not cfg["schema"]:
        schema = None
    parsed, LAST_ERROR, _ = call(prompt, base_url, model, api_key, timeout, schema=schema)
    if schema is not None and parsed is None and ("HTTP Error 400" in LAST_ERROR or "HTTP Error 422" in LAST_ERROR):
        parsed, LAST_ERROR, _ = call(prompt, base_url, model, api_key, timeout)
    return parsed


# ---- ストリーミング（ブラウザ拡張用）
# 出力の先頭は {"status": ...} なので、最初の数トークンで止めるか通すかが決まる。セリフや修正アクションは届きしだい渡す。
_STATUS_RE = re.compile(r'"status"\s*:\s*(200|2026)\b')
_FIELD_RE = {k: re.compile(r'"' + k + r'"\s*:\s*"((?:[^"\\]|\\.)*)"') for k in
             ("category", "warning_quote", "solution_sage_id", "solution_quote", "fix_actions")}
_IDS_RE = re.compile(r'"incident_ids"\s*:\s*\[([^\]]*)\]')


def partial_fields(text: str) -> dict:
    """途中までの出力から、閉じ終わった項目だけを取り出す（status・incident_ids・文字列の項目）。"""
    out: dict = {}
    m = _STATUS_RE.search(text)
    if m:
        out["status"] = int(m.group(1))
    m = _IDS_RE.search(text)
    if m:
        try:
            out["incident_ids"] = json.loads("[" + m.group(1) + "]")
        except json.JSONDecodeError:
            pass
    for k, rx in _FIELD_RE.items():
        m = rx.search(text)
        if m:
            try:
                out[k] = json.loads('"' + m.group(1) + '"')
            except json.JSONDecodeError:
                pass
    return out


def stream(prompt: str, deadline: float, on_update=None, schema: dict | None = None,
           base_url: str | None = None, model: str | None = None, api_key: str | None = None,
           max_tokens: int = MAX_TOKENS) -> tuple[dict | None, str]:
    """ストリーミングで呼ぶ。届くたびに on_update(partial_fields) を呼ぶ。deadline（time.time() の値）を過ぎたら打ち切る。
    (出力JSON, エラー文) を返す。"""
    cfg = settings()
    if cfg["disabled"] and base_url is None:
        return None, "STATUS2026_MODEL_DISABLED=1"
    if not cfg["schema"]:
        schema = None
    url = (base_url or cfg["base_url"]).rstrip("/") + "/chat/completions"
    body = {"model": model or cfg["model"], "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2, "max_tokens": max_tokens, "stream": True}
    if schema is not None:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "status2026", "schema": schema}}
    headers = {"Content-Type": "application/json"}
    key = api_key if api_key is not None else cfg["api_key"]
    if key:
        headers["Authorization"] = f"Bearer {key}"
    remaining = deadline - time.time()
    if remaining <= 0:
        return None, "deadline"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers)
    text = ""
    last: dict = {}
    try:
        with urllib.request.urlopen(req, timeout=remaining) as resp:
            for raw in resp:
                if time.time() > deadline:
                    return None, "deadline"
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    delta = json.loads(data)["choices"][0].get("delta", {}).get("content") or ""
                except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                    continue
                if not delta:
                    continue
                text += delta
                cur = partial_fields(text)
                if on_update and cur != last:
                    last = cur
                    on_update(cur)
    except urllib.error.HTTPError as e:
        if schema is not None and e.code in (400, 422):
            return stream(prompt, deadline, on_update, None, base_url, model, api_key, max_tokens)  # 構造化出力に未対応なら Schema なしで
        return None, f"HTTPError: {e}"
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        if _is_timeout(e):
            mark_warming()
        return None, f"{type(e).__name__}: {e}"
    mark_ok()
    parsed = extract_json(text)
    return parsed, "" if parsed is not None else "model output was not valid JSON"
