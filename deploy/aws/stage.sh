#!/usr/bin/env bash
# Lambda 패키지 원본을 .aws-build/src 에 모은다: git 이 추적하는 app/ · sample_data/ 파일과 requirements.txt 만.
# 저장소 루트를 통째로 올리거나 폴더를 그대로 복사하면 추적하지 않는 · 무시된 파일(비밀 파일 · local.db · 캐시)이
# 패키지에 들어갈 수 있어서, git ls-files 목록에 있는 파일만 복사한다(로컬 배포에서도 같다).
# 새로 만든 파일은 git add 해야 들어간다. 사용: deploy/aws/stage.sh  (그다음 sam build -t deploy/aws/template.yaml)
set -euo pipefail
cd "$(dirname "$0")/../.."

out=".aws-build/src"
rm -rf .aws-build
mkdir -p "$out"
count=0
while IFS= read -r -d '' f; do
  [ -f "$f" ] || continue # 지웠지만 아직 커밋 안 한 파일
  mkdir -p "$out/$(dirname "$f")"
  cp "$f" "$out/$f"
  count=$((count + 1))
done < <(git ls-files -z --cached -- app sample_data)
cp deploy/aws/requirements.txt "$out/requirements.txt"
echo "staged: $out ($count files)"
