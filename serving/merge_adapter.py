"""LoRA アダプタをベースモデルの重みに統合し、vLLM がそのまま読める形で書き出す。

  python -m serving.merge_adapter --base Qwen/Qwen3.5-4B --adapter serving/adapter --out /model
  python -m serving.merge_adapter --base Qwen/Qwen3.5-4B --out /model   # アダプタなし（ベースだけを書き出す）

元のチェックポイント（画像も扱える形式、`model.language_model...`）の形はそのまま残し、
名前の合う重みに W += scale * B @ A を足すだけにする。名前合わせは serve_local.py と同じ adapter_keys を使う。
モデルのクラスを読み込まず、safetensors のファイルを1つずつ処理するので、メモリはファイル1つ分で足りる。
アダプタの重みが1つでも統合先を見つけられなければ、何も書き出さずに止める。
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
from pathlib import Path

import torch
from huggingface_hub import snapshot_download
from safetensors import safe_open
from safetensors.torch import save_file

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from serving.adapter_keys import lora_pairs, text_key  # noqa: E402


def _local(src: str, patterns: list[str] | None = None) -> Path:
    path = Path(src)
    return path if path.exists() else Path(snapshot_download(src, allow_patterns=patterns))


def load_adapter(adapter: str) -> tuple[dict[str, tuple], float, bool]:
    """{文章側のモジュール名: (A, B)}、scale、rslora かどうかを返す。"""
    src = _local(adapter, ["adapter_config.json", "adapter_model.safetensors"])
    cfg = json.loads((src / "adapter_config.json").read_text())
    for key in ("use_dora", "fan_in_fan_out"):
        if cfg.get(key):
            raise ValueError(f"{key}=true のアダプタには対応していません")
    if cfg.get("rank_pattern") or cfg.get("alpha_pattern"):
        raise ValueError("rank_pattern / alpha_pattern を使うアダプタには対応していません")
    weights = {}
    with safe_open(str(src / "adapter_model.safetensors"), "pt") as f:
        for k in f.keys():
            weights[k] = f.get_tensor(k)
    r, alpha = int(cfg["r"]), float(cfg["lora_alpha"])
    rslora = bool(cfg.get("use_rslora"))
    return lora_pairs(weights), alpha / (math.sqrt(r) if rslora else r), rslora


def merge(base: str, adapter: str | None, out: Path) -> dict:
    src = _local(base)
    shards = sorted(src.glob("*.safetensors"))
    if not shards:
        raise FileNotFoundError(f"{src} に safetensors がありません")
    pairs, scale, _ = load_adapter(adapter) if adapter else ({}, 0.0, False)
    tmp = out.with_name(out.name + ".partial")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    used: set[str] = set()
    for shard in shards:
        tensors, meta = {}, None
        with safe_open(str(shard), "pt") as f:
            meta = f.metadata()
            for key in f.keys():
                w = f.get_tensor(key)
                module = text_key(key)[: -len(".weight")] if key.endswith(".weight") else None
                if module in pairs:
                    a, b = pairs[module]
                    if (b.shape[0], a.shape[1]) != tuple(w.shape):
                        raise ValueError(f"{key}: 形が合いません（重み {tuple(w.shape)}、LoRA {(b.shape[0], a.shape[1])}）")
                    w = (w.float() + scale * (b.float() @ a.float())).to(w.dtype)
                    used.add(module)
                tensors[key] = w.contiguous()
        save_file(tensors, str(tmp / shard.name), metadata=meta or {"format": "pt"})
    unused = sorted(set(pairs) - used)
    if unused:
        shutil.rmtree(tmp)
        raise RuntimeError(f"LoRA の重み {len(unused)} 組の統合先が見つかりません: {unused[:3]}。"
                           "--base が学習時のベースモデルと同じか確認してください")
    for f in src.iterdir():  # 設定・トークナイザ・index などはそのまま写す
        if f.is_file() and f.suffix != ".safetensors":
            shutil.copy(f, tmp / f.name)
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    return {"merged_modules": len(used), "scale": scale, "shards": len(shards)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="Hugging Face のID かローカルのフォルダ")
    ap.add_argument("--adapter", default="", help="アダプタのフォルダか Hugging Face のID（空ならベースだけを書き出す）")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    print(json.dumps(merge(args.base, args.adapter or None, args.out), ensure_ascii=False))


if __name__ == "__main__":
    main()
