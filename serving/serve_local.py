"""Adaption（AutoScientist）で学習したLoRAアダプタを、OpenAI互換APIとしてローカル配信する最小サーバー。

  uv sync --extra serve
  BASE_MODEL=Qwen/Qwen3.5-4B ADAPTER_DIR=serving/adapter \
      uv run uvicorn serving.serve_local:app --host 127.0.0.1 --port 8765

  ADAPTER_DIR      : ダウンロードした .tgz を展開したフォルダ、または Hugging Face のリポジトリID
                     空文字にするとベースモデルだけを配信（比較評価用）
  BASE_MODEL       : 学習時に選んだベースモデル（AutoScientistの設定と必ず同じにする）。
                     Qwen/Qwen3.5-4B（既定・採用中の v2）か Qwen/Qwen3.5-2B
                     （16ビットで 2B は約4GB、4B は約9GB のメモリが必要）
  SERVED_MODEL_NAME: APIで名乗るモデル名（既定 status2026。プラグイン側の STATUS2026_MODEL_NAME と合わせる）

Qwen3.5 の 2B / 4B は画像も扱える形式（Qwen3_5ForConditionalGeneration）で配布されているが、
AutoModelForCausalLM で読むと文章部分（Qwen3_5ForCausalLM）だけが読み込まれる（画像部分はこの用途では不要）。
アダプタが画像対応形式のキー名（...language_model...）で保存されていても、文章側の名前に合わせて載せる。
LoRA の重みが1つでも載らなければ起動を止める（載らないまま動くと、ベースモデルと同じ出力になって気づけないため）。
"""
from __future__ import annotations

import os
import threading
import time
import uuid

import torch
from fastapi import FastAPI
from pydantic import BaseModel
from transformers import AutoModelForCausalLM, AutoTokenizer

from serving.adapter_keys import is_vision_key, text_key

BASE_MODEL = os.environ.get("BASE_MODEL", "Qwen/Qwen3.5-4B")  # 採用中の v2 は 4B
ADAPTER_DIR = os.environ.get("ADAPTER_DIR", os.path.join(os.path.dirname(__file__), "adapter"))
SERVED_NAME = os.environ.get("SERVED_MODEL_NAME", "status2026")
TOKENIZER_SRC = os.environ.get("TOKENIZER_DIR", BASE_MODEL)  # チャットテンプレートはベース側のものを使う


def _device() -> str:
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


DEVICE = _device()
DTYPE = {"cuda": torch.bfloat16, "mps": torch.float16}.get(DEVICE, torch.float32)


def attach_adapter(base, adapter_dir: str):
    """LoRA を載せて統合したモデルを返す。載らない重みがあれば例外にする。"""
    from peft import PeftConfig, get_peft_model, set_peft_model_state_dict
    from peft.utils import load_peft_weights

    config = PeftConfig.from_pretrained(adapter_dir)
    if isinstance(config.target_modules, str):  # 正規表現で指定されている場合もキー名をそろえる
        config.target_modules = config.target_modules.replace("language_model.", "")
    weights = load_peft_weights(adapter_dir)
    vision = [k for k in weights if is_vision_key(k)]
    weights = {text_key(k): v for k, v in weights.items() if k not in vision}  # 画像部分のLoRAは文章の推論に使わない
    peft_model = get_peft_model(base, config)
    result = set_peft_model_state_dict(peft_model, weights)
    unexpected = list(result.unexpected_keys)
    missing = [k for k in result.missing_keys if "lora_" in k]
    if unexpected or missing:
        raise RuntimeError(f"LoRA の重みがモデルに載りません（余り {len(unexpected)} 件: {unexpected[:3]}、"
                           f"不足 {len(missing)} 件: {missing[:3]}）。BASE_MODEL が学習時と同じか確認してください")
    if vision:
        print(f"[serve_local] 画像部分の LoRA {len(vision)} 件は使いません")
    return peft_model.merge_and_unload()  # 推論を速くするためにLoRAをベースに統合


tokenizer = AutoTokenizer.from_pretrained(TOKENIZER_SRC)
model = AutoModelForCausalLM.from_pretrained(BASE_MODEL, dtype=DTYPE)
if ADAPTER_DIR:
    model = attach_adapter(model, ADAPTER_DIR)
model.to(DEVICE).eval()
_lock = threading.Lock()

app = FastAPI(title="status2026 local model")


class Message(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    model: str | None = None
    messages: list[Message]
    temperature: float = 0.2
    max_tokens: int = 512


@app.get("/v1/models")
def list_models() -> dict:
    return {"object": "list", "data": [{"id": SERVED_NAME, "object": "model", "owned_by": "local"}]}


@app.post("/v1/chat/completions")
def chat(req: ChatRequest) -> dict:
    messages = [m.model_dump() for m in req.messages]
    try:  # Qwen系は思考モードを切る（学習データに思考過程が無いため）
        text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True,
                                             enable_thinking=False)
    except TypeError:
        text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = tokenizer(text, return_tensors="pt").to(DEVICE)
    kwargs = {"max_new_tokens": req.max_tokens,
              "pad_token_id": tokenizer.pad_token_id or tokenizer.eos_token_id,
              "do_sample": req.temperature > 0}
    if req.temperature > 0:
        kwargs["temperature"] = req.temperature
    with _lock, torch.inference_mode():
        out = model.generate(**inputs, **kwargs)
    new_tokens = out[0][inputs["input_ids"].shape[1]:]
    content = tokenizer.decode(new_tokens, skip_special_tokens=True)
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": SERVED_NAME,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": int(inputs["input_ids"].shape[1]),
                  "completion_tokens": int(new_tokens.shape[0])},
    }
