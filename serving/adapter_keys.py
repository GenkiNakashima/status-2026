"""LoRA アダプタとベースモデルの重みの名前をそろえる（serve_local.py と merge_adapter.py で共通）。

Qwen3.5 の 2B / 4B は画像も扱える形式で配布されていて、文章部分の重みは
`model.language_model.layers...` という名前になっている。一方、文章専用モデル（Qwen3_5ForCausalLM）や
文章部分だけで学習したアダプタでは `model.layers...` になる。どちらで保存されていても、
`language_model.` を外した「文章側の名前」にそろえてから突き合わせる。
"""
from __future__ import annotations

PEFT_PREFIX = "base_model.model."


def text_key(key: str) -> str:
    """画像対応形式のキー名を、文章専用モデル（Qwen3_5ForCausalLM）のキー名に直す。"""
    return key.replace(".model.language_model.", ".model.").replace("model.language_model.", "model.")


def is_vision_key(key: str) -> bool:
    return ".visual." in key or key.startswith("visual.")


def module_name(adapter_key: str) -> str:
    """`base_model.model.model.layers.0.mlp.up_proj.lora_A.weight` → `model.layers.0.mlp.up_proj`"""
    key = adapter_key[len(PEFT_PREFIX):] if adapter_key.startswith(PEFT_PREFIX) else adapter_key
    key = text_key(key)
    for marker in (".lora_A.", ".lora_B."):
        if marker in key:
            return key.split(marker)[0]
    raise ValueError(f"LoRA の重みではありません: {adapter_key}")


def lora_pairs(weights: dict) -> dict[str, tuple]:
    """アダプタの重みを {文章側のモジュール名: (A, B)} にまとめる。A か B が欠けていれば例外にする。"""
    a, b = {}, {}
    for k, v in weights.items():
        if ".lora_A." in k:
            a[module_name(k)] = v
        elif ".lora_B." in k:
            b[module_name(k)] = v
        else:
            raise ValueError(f"LoRA 以外の重みが入っています（統合できません）: {k}")
    if a.keys() != b.keys():
        raise ValueError(f"lora_A と lora_B の組がそろいません: {sorted(a.keys() ^ b.keys())[:3]}")
    return {m: (a[m], b[m]) for m in a}
