#!/usr/bin/env bash
# 개발 환경 한 번에 준비. 마지막 줄은 SETUP_OK.
# 사용: scripts/setup-dev.sh
set -euo pipefail

cd "$(dirname "$0")/.."

# 1) Python 3.12 이상 찾기: 3.13 → 3.12 → python3
PY=""
for cand in python3.13 python3.12 python3; do
  if command -v "$cand" >/dev/null 2>&1 &&
    "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'; then
    PY="$cand"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.12 이상이 필요합니다." >&2
  exit 1
fi
echo "== python: $("$PY" --version)"

# 2) venv · 의존성
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q ".[dev]"

# 3) git 훅
git config core.hooksPath .githooks
chmod +x .githooks/* scripts/*.sh
echo "== git hooksPath: $(git config core.hooksPath)"

# 4) .env 틀: 없을 때만, 키와 주석만 남기고 값은 비운다(이 스크립트는 .env 를 읽거나 출력하지 않는다).
if [ ! -e .env ]; then
  sed -E 's/^([A-Za-z_][A-Za-z0-9_]*)=.*/\1=/' .env.example >.env
  echo "== .env 틀 생성(값 비움)"
else
  echo "== .env 있음 — 건드리지 않음"
fi

# 5) gitleaks
if command -v gitleaks >/dev/null 2>&1; then
  echo "== gitleaks: $(gitleaks version)"
else
  echo "== gitleaks 없음 — 설치 권장(brew install gitleaks). check.sh 는 SKIP 으로 진행"
fi

# 6) 검사 한 번
scripts/check.sh

echo "SETUP_OK"
