#!/usr/bin/env python3
"""Claude Code hooks から呼ばれる監査スクリプト（標準ライブラリのみ）。

  code      : PostToolUse(Write|Edit|MultiEdit) — 書き込まれたファイルを監査
  bash      : PreToolUse(Bash)                   — 実行前のコマンドを監査し、危険なら止める
  bash-post : PostToolUse(Bash)                  — Bash で書き換わったファイル（git の差分）を監査する
  operation : PreToolUse(他のMCPツール)          — 共有・送信などの実行前に監査し、危険なら止める
  warmup    : SessionStart                       — STATUS2026_WARMUP=1 のときだけ、裏でモデルの起動を始める

モデルを呼ぶ条件は STATUS2026_HOOK_MODEL（on_findings / risky / always / never。未設定なら core.DEFAULT_HOOK_MODEL）で決まる。
判定は core.should_call_model に1つにまとめてある。

status 2026 のときは終了コード 2 で終わり、stderr の内容が Claude に渡ります
（PreToolUse ではツールの実行そのものがブロックされます）。
"""
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from status2026 import core  # noqa: E402

BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".zip", ".gz", ".tgz", ".ico",
              ".woff", ".woff2", ".ttf", ".mp4", ".mov", ".mp3", ".safetensors", ".bin", ".pt"}

# 先頭 IGNORE_SCAN_LINES 行以内にこの印があるファイルは監査しない（学習データなど、わざと危険な例を含むファイル用）。
# 印さえ書けば何でも素通りにならないよう、パスに IGNORE_ALLOWED_DIR を含むファイルでだけ有効にする。
IGNORE_MARKER = "status2026: ignore-file"
IGNORE_SCAN_LINES = 5
IGNORE_ALLOWED_DIR = "/training/"

HINT = {
    "BUILD_TIME": "このファイルで 2026 パターンを検出しました。card_markdown の警告カードを表示し、"
                  "fix_actions に従って修正したあと audit_code_2026 で再検査してください（最大2回）。",
    "RUNTIME_ACTION": "この操作は実行前にブロックしました。実行せずに card_markdown の警告カードを表示し、"
                      "安全な代替手順（組織内限定共有、BCC配信、項目の最小化など）を提案してください。",
}


def _compact(result: dict) -> dict:
    keep = ("status", "phase", "category", "warning", "solution", "incident_2026", "fix_actions", "engine",
            "engine_note", "card_markdown")
    out = {k: result[k] for k in keep if k in result}
    out["findings"] = [
        {k: f[k] for k in ("rule_id", "line", "message", "excerpt")} for f in result.get("findings", [])
    ]
    return out


def has_ignore_marker(path: str) -> bool:
    if IGNORE_ALLOWED_DIR not in os.path.abspath(path).replace("\\", "/"):
        return False
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for _ in range(IGNORE_SCAN_LINES):
                line = fh.readline()
                if not line:
                    break
                if IGNORE_MARKER in line:
                    return True
    except OSError:
        return False
    return False


def auditable(path: str) -> bool:
    try:
        return (os.path.isfile(path) and os.path.splitext(path)[1].lower() not in BINARY_EXT
                and os.path.getsize(path) <= core.MAX_FILE_BYTES and not has_ignore_marker(path))
    except OSError:
        return False


# ---- Bash で書き換わったファイル（PostToolUse(Bash)）
# 実行前（PreToolUse）に時刻を記録し、実行後に git の差分（変更・追加・未追跡）のうち、その時刻より後に
# 更新されたファイルだけを監査する。記録がないときは直近 BASH_FALLBACK_SECONDS 秒の更新を見る。
BASH_FALLBACK_SECONDS = 120
BASH_MAX_FILES = 20
BASH_MODEL_BUDGET = 30


def _bash_stamp(payload: dict) -> str:
    key = "".join(c for c in str(payload.get("session_id") or "default") if c.isalnum() or c in "-_")[:64]
    return str(core.model_client.state_dir() / f"bash-start-{key}")


def record_bash_start(payload: dict) -> None:
    path = _bash_stamp(payload)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(str(time.time()))
    except OSError:
        pass


def changed_files_since(cwd: str, since: float) -> list[str]:
    try:
        top = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                             timeout=5).stdout.strip()
        if not top:
            return []
        out = subprocess.run(["git", "-C", top, "status", "--porcelain", "-z", "-uall"], capture_output=True,
                             text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    files = []
    entries = out.split("\0")
    i = 0
    while i < len(entries):
        e = entries[i]
        i += 1
        if len(e) < 4:
            continue
        status, rel = e[:2], e[3:]
        if "R" in status or "C" in status:
            i += 1  # 名前の変更は、次の項目が元の名前
        if "D" in status:
            continue
        path = os.path.join(top, rel)
        try:
            if os.path.getmtime(path) >= since - 1 and auditable(path):
                files.append(path)
        except OSError:
            continue
    return sorted(files, key=os.path.getmtime, reverse=True)[:BASH_MAX_FILES]


def audit_bash_changes(payload: dict) -> tuple[list[dict], list[str]]:
    try:
        with open(_bash_stamp(payload)) as fh:
            since = float(fh.read().strip())
    except (OSError, ValueError):
        since = time.time() - BASH_FALLBACK_SECONDS
    files = changed_files_since(payload.get("cwd") or os.getcwd(), since)
    results, start = [], time.time()
    for f in files:
        # フックの制限（60秒）を超えないよう、30秒を過ぎたら残りはルールだけで見る
        mode = core.hook_call_mode() if time.time() - start < BASH_MODEL_BUDGET else "never"
        results.append(core.audit_code(file_path=f, call_model=mode))
    hits = [(f, r) for f, r in zip(files, results) if r.get("status") == 2026]
    return [r for _, r in hits], [f for f, _ in hits]


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "code"
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    tool_input = payload.get("tool_input") or {}
    call_mode = core.hook_call_mode()

    if mode == "warmup":
        if os.environ.get("STATUS2026_WARMUP") == "1":
            from status2026 import warmup
            if not warmup.skip_reason():
                warmup.spawn()
        return 0
    if mode == "code":
        path = tool_input.get("file_path") or tool_input.get("path") or ""
        if not path or not auditable(path):
            return 0
        result = core.audit_code(file_path=path, call_model=call_mode)
        label = f"[Status 2026] {path}: "
    elif mode == "bash":
        record_bash_start(payload)
        result = core.audit_command(tool_input.get("command", ""), call_model=call_mode)
        label = "[Status 2026] "
    elif mode == "bash-post":
        results, files = audit_bash_changes(payload)
        if not results:
            return 0
        for f, r in zip(files, results):
            sys.stderr.write(f"[Status 2026] Bash で書き換わった {f}: " + HINT["BUILD_TIME"] + "\n")
            sys.stderr.write(json.dumps(_compact(r), ensure_ascii=False, indent=2) + "\n")
        return 2
    elif mode == "operation":
        tool_name = payload.get("tool_name", "")
        if "status-2026" in tool_name or "status_2026" in tool_name:
            return 0
        result = core.audit_mcp_tool_call(tool_name, tool_input, call_model=call_mode)
        label = f"[Status 2026] {tool_name}: "
    else:
        return 0

    if result.get("status") != 2026:
        return 0
    sys.stderr.write(label + HINT[result["phase"]] + "\n")
    sys.stderr.write(json.dumps(_compact(result), ensure_ascii=False, indent=2) + "\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
