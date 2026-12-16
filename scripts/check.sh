#!/usr/bin/env bash
# 커밋·PR 전 기계 검사 한 줄. 마지막 줄은 CHECK_PASS 또는 CHECK_FAIL <단계>.
# 사용: scripts/check.sh
set -uo pipefail

cd "$(dirname "$0")/.."

# venv 가 있으면 그 안의 도구를 먼저 쓴다.
if [ -d .venv/bin ]; then
  PATH="$PWD/.venv/bin:$PATH"
fi

fail() {
  echo "CHECK_FAIL $1"
  exit 1
}

echo "== ruff check"
ruff check . || fail ruff-check

echo "== ruff format --check"
ruff format --check . || fail ruff-format

echo "== pytest"
pytest -q || fail pytest

echo "== gitleaks"
if command -v gitleaks >/dev/null 2>&1; then
  # 1) git 기록 전체
  gitleaks git --no-banner --redact . || fail gitleaks-history

  # 2) 작업 폴더: git 이 무시하지 않는 파일만(.env · .venv 등 .gitignore 대상은 제외)
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  while IFS= read -r -d '' f; do
    [ -f "$f" ] || continue # 지웠지만 아직 커밋 안 한 파일
    mkdir -p "$tmp/$(dirname "$f")"
    cp "$f" "$tmp/$f"
  done < <(git ls-files -z --cached --others --exclude-standard)
  gitleaks dir --no-banner --redact "$tmp" || fail gitleaks-worktree
else
  echo "SKIP gitleaks — 설치 필요"
fi

echo "== names"
# 맥 전용 이름 검사(목록이 없거나 CI 면 SKIP). 출력은 파일:줄 · 건수만.
scripts/check_names.sh || fail names

echo "CHECK_PASS"
