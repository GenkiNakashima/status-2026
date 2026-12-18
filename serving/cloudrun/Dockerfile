# status2026 を vLLM（OpenAI互換API）で配信するコンテナ。Cloud Run の L4 で動かす前提。
# ビルドの文脈はリポジトリの最上位（serving/cloudrun/deploy.sh が Cloud Build で組み立てる）。
#
#   BASE_MODEL : 学習時のベースモデル（Qwen/Qwen3.5-2B か Qwen/Qwen3.5-4B）
#   ADAPTER    : 文脈内のアダプタのフォルダ（例 serving/adapter）か Hugging Face のID。空ならベースだけ
#   VLLM_IMAGE : Qwen3.5 は vLLM の main 版が必要なため nightly を使う（deploy.sh が実際のダイジェストを記録する）
ARG VLLM_IMAGE=vllm/vllm-openai:nightly

# 1) 重みを用意する：アダプタをベースの重みに統合し、元のチェックポイントの形で /model に書き出す
FROM python:3.12-slim AS weights
ARG BASE_MODEL=Qwen/Qwen3.5-4B
ARG ADAPTER=
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch \
 && pip install --no-cache-dir numpy safetensors huggingface_hub
WORKDIR /src
COPY serving/ serving/
RUN python -m serving.merge_adapter --base "$BASE_MODEL" --adapter "$ADAPTER" --out /model \
 && rm -rf /root/.cache/huggingface

# 2) 配信：統合済みの重みを vLLM で読む
FROM ${VLLM_IMAGE}
COPY --from=weights /model /model
COPY serving/cloudrun/entrypoint.sh /entrypoint.sh
ENV HF_HUB_OFFLINE=1
ENTRYPOINT ["/bin/bash", "/entrypoint.sh"]
