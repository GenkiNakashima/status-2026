"""serving/merge_adapter.py の統合が W + (alpha/r)·B@A になり、名前合わせを serve_local と共有していることを確かめる。

torch / safetensors / huggingface_hub が無い環境（uv sync --extra serve をしていない）では飛ばす。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

try:
    import torch
    from safetensors.torch import load_file, save_file

    from serving.merge_adapter import merge
except ImportError:  # pragma: no cover
    torch = None

P = "base_model.model."


@unittest.skipIf(torch is None, "serve の追加パッケージが無い")
class MergeAdapterTest(unittest.TestCase):
    def setUp(self):
        torch.manual_seed(0)
        self.dir = Path(tempfile.mkdtemp())
        self.base = self.dir / "base"
        self.base.mkdir()
        self.w = {  # 画像も扱える形式の名前（Qwen3.5 の配布形式）
            "model.language_model.layers.0.mlp.up_proj.weight": torch.randn(6, 4, dtype=torch.bfloat16),
            "model.language_model.layers.0.input_layernorm.weight": torch.ones(4, dtype=torch.bfloat16),
            "model.visual.blocks.0.attn.qkv.weight": torch.randn(3, 2, dtype=torch.bfloat16),
        }
        save_file(self.w, str(self.base / "model.safetensors"), metadata={"format": "pt"})
        (self.base / "config.json").write_text("{}")
        self.a, self.b = torch.randn(2, 4), torch.randn(6, 2)

    def adapter(self, name: str, weights: dict, alpha: float = 4, rslora: bool = False) -> Path:
        d = self.dir / name
        d.mkdir()
        save_file(weights, str(d / "adapter_model.safetensors"))
        (d / "adapter_config.json").write_text(json.dumps({"r": 2, "lora_alpha": alpha, "use_rslora": rslora}))
        return d

    def merged(self, adapter: Path | None) -> dict:
        out = self.dir / f"out_{adapter.name if adapter else 'none'}"
        merge(str(self.base), str(adapter) if adapter else None, out)
        self.assertTrue((out / "config.json").exists())
        return load_file(str(out / "model.safetensors"))

    def expected_up(self, scale: float):
        w = self.w["model.language_model.layers.0.mlp.up_proj.weight"]
        return (w.float() + scale * (self.b @ self.a)).to(w.dtype)

    def test_text_names_and_vision_names_both_merge(self):
        for name, prefix in (("text", f"{P}model.layers.0.mlp.up_proj"),
                             ("vlm", f"{P}model.language_model.layers.0.mlp.up_proj")):
            ad = self.adapter(name, {f"{prefix}.lora_A.weight": self.a, f"{prefix}.lora_B.weight": self.b})
            m = self.merged(ad)
            self.assertEqual(set(m), set(self.w))  # 名前は元の形式のまま
            self.assertTrue(torch.equal(m["model.language_model.layers.0.mlp.up_proj.weight"], self.expected_up(2.0)))
            self.assertTrue(torch.equal(m["model.visual.blocks.0.attn.qkv.weight"],
                                        self.w["model.visual.blocks.0.attn.qkv.weight"]))

    def test_vision_lora_merges_into_vision_weight(self):
        va, vb = torch.randn(2, 2), torch.randn(3, 2)
        ad = self.adapter("vis", {f"{P}model.visual.blocks.0.attn.qkv.lora_A.weight": va,
                                  f"{P}model.visual.blocks.0.attn.qkv.lora_B.weight": vb})
        m = self.merged(ad)
        w = self.w["model.visual.blocks.0.attn.qkv.weight"]
        self.assertTrue(torch.equal(m["model.visual.blocks.0.attn.qkv.weight"], (w.float() + 2.0 * (vb @ va)).to(w.dtype)))

    def test_rslora_scale(self):
        prefix = f"{P}model.layers.0.mlp.up_proj"
        ad = self.adapter("rs", {f"{prefix}.lora_A.weight": self.a, f"{prefix}.lora_B.weight": self.b}, rslora=True)
        m = self.merged(ad)
        self.assertTrue(torch.equal(m["model.language_model.layers.0.mlp.up_proj.weight"], self.expected_up(4 / 2 ** 0.5)))

    def test_no_adapter_copies_base(self):
        m = self.merged(None)
        for k, v in self.w.items():
            self.assertTrue(torch.equal(m[k], v))

    def test_unmatched_or_incomplete_adapter_stops_without_output(self):
        bad = self.adapter("bad", {f"{P}model.blocks.0.mlp.up_proj.lora_A.weight": self.a,
                                   f"{P}model.blocks.0.mlp.up_proj.lora_B.weight": self.b})
        with self.assertRaises(RuntimeError):
            merge(str(self.base), str(bad), self.dir / "out_bad")
        self.assertFalse((self.dir / "out_bad").exists())
        self.assertFalse((self.dir / "out_bad.partial").exists())
        half = self.adapter("half", {f"{P}model.layers.0.mlp.up_proj.lora_A.weight": self.a})
        with self.assertRaises(ValueError):
            merge(str(self.base), str(half), self.dir / "out_half")

    def test_shape_mismatch_stops(self):
        prefix = f"{P}model.layers.0.mlp.up_proj"
        ad = self.adapter("shape", {f"{prefix}.lora_A.weight": torch.randn(2, 5), f"{prefix}.lora_B.weight": self.b})
        with self.assertRaises(ValueError):
            merge(str(self.base), str(ad), self.dir / "out_shape")


if __name__ == "__main__":
    unittest.main()
