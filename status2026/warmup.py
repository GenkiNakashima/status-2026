"""独自モデルの起動を先回りして始める（Cloud Run が0台のときの約4分の起動待ちを、作業の裏で済ませる）。

  python3 -m status2026.warmup          # 1回リクエストを送り、応答まで待つ（make warmup）
  python3 -m status2026.warmup --spawn  # 裏で起動して、すぐ戻る（SessionStart フック用）

起動中（最大5分）は、フックからのモデル呼び出しの待ち時間が 3 秒に縮まり、間に合わなければルールだけで判定する。
費用：Cloud Run は最後のリクエストから約15分は止まらないので、1回の先回りで GPU を約20分使う。
既定ではフックから呼ばない（STATUS2026_WARMUP=1 のときだけ）。
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

from . import model_client

WARMUP_TIMEOUT = 300  # 0台からの起動（約4分）を待つ


def skip_reason() -> str:
    if model_client.settings()["disabled"]:
        return "STATUS2026_MODEL_DISABLED=1"
    if model_client.is_warming():
        return "起動中（ほかの先回りが動いています）"
    if model_client.recently_ok():
        return f"直近{model_client.RECENT_OK_SECONDS // 60}分以内に応答があり、起動済みとみなします"
    return ""


def warm() -> tuple[bool, float, str]:
    model_client.mark_warming()
    start = time.time()
    _, err, transport = model_client.call('{"ping": true} を返してください', timeout=WARMUP_TIMEOUT, max_tokens=1)
    if transport:
        return False, time.time() - start, err
    model_client.mark_ok()  # 応答した（中身は問わない）
    return True, time.time() - start, ""


def spawn() -> None:
    """切り離したプロセスで warm() を走らせて、すぐ戻る。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.Popen([sys.executable, "-m", "status2026.warmup"], cwd=root, start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spawn", action="store_true")
    args = ap.parse_args()
    reason = skip_reason()
    if reason:
        print(f"送りません: {reason}")
        return 0
    if args.spawn:
        spawn()
        return 0
    ok, sec, err = warm()
    print(f"{'応答あり' if ok else '応答なし'}（{sec:.0f}秒）{err}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
