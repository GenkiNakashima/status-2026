#!/bin/bash
# VLLM_API_KEY は Cloud Run が Secret Manager から渡す。無ければ起動しない（鍵なしで公開しないため）。
set -euo pipefail
if [ -z "${VLLM_API_KEY:-}" ]; then
  echo "VLLM_API_KEY が設定されていません" >&2
  exit 1
fi
exec vllm serve /model \
  --served-model-name status2026 \
  --api-key "$VLLM_API_KEY" \
  --host 0.0.0.0 --port "${PORT:-8080}" \
  --max-model-len 4096 \
  --language-model-only \
  --reasoning-parser qwen3 \
  --default-chat-template-kwargs '{"enable_thinking": false}' \
  ${VLLM_EXTRA_ARGS:-}
