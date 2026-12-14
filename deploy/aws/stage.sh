#!/usr/bin/env bash
# Lambda 패키지 원본을 .aws-build/src 에 모은다: app/ · sample_data/ · requirements.txt 만.
# 저장소 루트를 통째로 올리면 .env · local.db 같은 파일이 패키지에 들어갈 수 있어서 따로 모은다.
# 사용: deploy/aws/stage.sh  (그다음 sam build -t deploy/aws/template.yaml)
set -euo pipefail
cd "$(dirname "$0")/../.."

out=".aws-build/src"
rm -rf .aws-build
mkdir -p "$out"
cp -R app sample_data "$out/"
cp deploy/aws/requirements.txt "$out/requirements.txt"
find "$out" -name "__pycache__" -type d -prune -exec rm -rf {} +
echo "staged: $out"
