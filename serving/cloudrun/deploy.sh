#!/bin/bash
# status2026 を Cloud Run（L4 GPU、vLLM）にデプロイする。
#
#   PROJECT=<プロジェクトID> serving/cloudrun/deploy.sh build            # イメージを Cloud Build で作る
#   PROJECT=<プロジェクトID> serving/cloudrun/deploy.sh deploy           # サービスを作る・更新する
#   PROJECT=<プロジェクトID> serving/cloudrun/deploy.sh min 0|1          # 最小インスタンス数だけを切り替える
#   PROJECT=<プロジェクトID> serving/cloudrun/deploy.sh url | key        # URL / APIキーを表示する
#
# 環境変数（PROJECT 以外は省略可）
#   PROJECT        デプロイ先。gcloud の既定プロジェクトは使わない（取り違え防止）
#   REGION         asia-southeast1
#   SERVICE        status2026（ベースだけを比較用に出すなら status2026-base など）
#   BASE_MODEL     Qwen/Qwen3.5-4B（学習時のベースモデルと同じにする）
#   ADAPTER        統合するアダプタ。serving/adapter のようなフォルダか Hugging Face のID。空ならベースだけ
#   TAG            イメージのタグ（既定はサービス名とベースモデルとアダプタから作る）
#   MIN_INSTANCES  0（使うときだけ起動。最初の1件は起動待ちになる）か 1（常時起動。待機中も GPU 料金がかかる）
#   VLLM_IMAGE     vllm/vllm-openai:nightly
#
# 料金の注意：min 1 の間は L4 1枚・4CPU・16GiB の料金がずっとかかる。使い終わったら `min 0` に戻す。
set -euo pipefail

: "${PROJECT:?PROJECT=<プロジェクトID> を指定してください}"
REGION=${REGION:-asia-southeast1}
SERVICE=${SERVICE:-status2026}
BASE_MODEL=${BASE_MODEL:-Qwen/Qwen3.5-4B}
ADAPTER=${ADAPTER:-}
MIN_INSTANCES=${MIN_INSTANCES:-0}
VLLM_IMAGE=${VLLM_IMAGE:-vllm/vllm-openai:nightly}
REPO=${REPO:-status2026}
SECRET=${SECRET:-status2026-api-key}
SA=${SA:-status2026-run}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)

slug() { echo "$1" | tr 'A-Z' 'a-z' | sed 's#[^a-z0-9.-]#-#g'; }
TAG=${TAG:-$(slug "$(basename "$BASE_MODEL")")-$( [ -n "$ADAPTER" ] && slug "$(basename "$ADAPTER")" || echo base )}
IMAGE="$REGION-docker.pkg.dev/$PROJECT/$REPO/$SERVICE:$TAG"
G=(gcloud --project "$PROJECT" --quiet)

ensure_setup() {
  "${G[@]}" services enable run.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com \
    secretmanager.googleapis.com >/dev/null
  "${G[@]}" artifacts repositories describe "$REPO" --location "$REGION" >/dev/null 2>&1 ||
    "${G[@]}" artifacts repositories create "$REPO" --location "$REGION" --repository-format docker
  if ! "${G[@]}" secrets describe "$SECRET" >/dev/null 2>&1; then
    # 鍵はこの場で作って Secret Manager に入れるだけ。画面やファイルには出さない
    python3 -c 'import secrets; print("s2026-" + secrets.token_urlsafe(32), end="")' |
      "${G[@]}" secrets create "$SECRET" --replication-policy automatic --data-file -
  fi
  local email="$SA@$PROJECT.iam.gserviceaccount.com"
  "${G[@]}" iam service-accounts describe "$email" >/dev/null 2>&1 ||
    "${G[@]}" iam service-accounts create "$SA" --display-name "status2026 Cloud Run"
  for i in 1 2 3 4 5 6; do  # 作った直後のサービスアカウントは反映まで少しかかる
    "${G[@]}" secrets add-iam-policy-binding "$SECRET" --member "serviceAccount:$email" \
      --role roles/secretmanager.secretAccessor >/dev/null 2>&1 && return 0
    sleep 10
  done
  echo "シークレットへの権限付与に失敗しました（$email）" >&2
  return 1
}

case "${1:-}" in
  build)
    ensure_setup
    if [ -n "$ADAPTER" ] && [ -e "$ROOT/$ADAPTER" ] && [[ "$ADAPTER" != serving/* ]]; then
      echo "アダプタのフォルダは serving/ の下に置いてください（Cloud Build には serving/ だけを送るため）" >&2; exit 1
    fi
    start=$(date +%s)
    (cd "$ROOT" && "${G[@]}" builds submit --region "$REGION" --config serving/cloudrun/cloudbuild.yaml \
      --substitutions "_IMAGE=$IMAGE,_BASE_MODEL=$BASE_MODEL,_ADAPTER=$ADAPTER,_VLLM_IMAGE=$VLLM_IMAGE" .)
    echo "build: $(( $(date +%s) - start ))秒  image: $IMAGE"
    "${G[@]}" artifacts docker images describe "$IMAGE" --format 'value(image_summary.fully_qualified_digest)'
    ;;
  deploy)
    ensure_setup
    start=$(date +%s)
    "${G[@]}" run deploy "$SERVICE" --image "$IMAGE" --region "$REGION" \
      --service-account "$SA@$PROJECT.iam.gserviceaccount.com" \
      --gpu 1 --gpu-type nvidia-l4 --no-gpu-zonal-redundancy \
      --cpu 4 --memory 16Gi --no-cpu-throttling \
      --min-instances "$MIN_INSTANCES" --max-instances 1 --concurrency 8 --timeout 600 \
      --port 8080 --set-secrets "VLLM_API_KEY=$SECRET:latest" \
      --startup-probe "httpGet.path=/health,httpGet.port=8080,periodSeconds=10,timeoutSeconds=5,failureThreshold=90" \
      --allow-unauthenticated \
      --labels "app=status2026,base=$(slug "$(basename "$BASE_MODEL")" | tr . _)"
    echo "deploy: $(( $(date +%s) - start ))秒"
    ;;
  min)
    n=${2:?0 か 1 を指定してください}
    [[ "$n" == 0 || "$n" == 1 ]] || { echo "0 か 1 を指定してください" >&2; exit 1; }
    "${G[@]}" run services update "$SERVICE" --region "$REGION" --min-instances "$n"
    ;;
  url)
    "${G[@]}" run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)'
    ;;
  key)
    "${G[@]}" secrets versions access latest --secret "$SECRET"
    ;;
  *)
    sed -n '2,20p' "$0"; exit 1
    ;;
esac
