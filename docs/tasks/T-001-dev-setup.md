# T-001 AI 개발 셋팅 — 훅 · 기계 검사 · 비밀값 검사 · PR 검토 흐름

- 받는 곳: Claude Code
- 상태: 대기
- 가지: feature/T-001-dev-setup → PR(사람이 리뷰한 뒤 병합)
- 만든 곳: Claude 앱(기획) · 2026-12-14 — 계획 docs/plan.md "순서" 1번
- 관련: 다음 T-002(LLM 공급자 인터페이스 + 가짜 응답기)

## 먼저 찾은 것(앱)
- 있음: CLAUDE.md · 스킬 2개 · CI(ruff · pytest · MySQL 마이그레이션) · .gitignore(.env* · .mcp.json) · .mcp.json.example(값 없음)
- 없음: .claude/settings.json(훅) · 기계 검사 한 줄 · gitleaks · PR 템플릿 · 작업 기록 틀 · 셋팅 스크립트
- 저장소는 비공개. 공개 전 조건 = gitleaks 전체 이력 0건

## 지시(앱) — 계획 먼저 보고 → 사람 승인 뒤 구현
1. `scripts/check.sh`: `ruff check .` · `ruff format --check .` · `pytest -q` · `gitleaks`(있으면 git 기록 + 작업 폴더, 없으면 "SKIP gitleaks — 설치 필요" 한 줄) → 마지막 줄 `CHECK_PASS` / `CHECK_FAIL <단계>`
2. `.githooks/pre-push`: gitleaks로 push할 커밋 검사(있을 때). `scripts/setup-dev.sh`가 `git config core.hooksPath .githooks` 설정
3. CI에 gitleaks 단계 하나 — 공식 문서 확인 뒤 방법 고름(개인 저장소 무료 조건 · 바이너리 직접 실행 중), 이유 한 줄
4. `.claude/settings.json` + `.claude/hooks/`(파이썬, 의존성 없이):
   - PreToolUse(Bash · Read · Grep): `.env`, `.env.*`(단 `.env.example` 허용), `.mcp.json`을 화면에 내는 명령 · 읽기를 막음. 같은지 확인이 필요하면 해시 비교만
   - Stop: 마지막 응답에 `검증:` 줄(돌린 명령 + 마지막 줄)이 없으면 한 번 막고 이유를 보여 줌(같은 세션 두 번째는 통과 — 무한 반복 방지)
   - permissions: 허용 = pytest · ruff · alembic · git status/diff/log · scripts/check.sh / 막음 = `git push --force*` · `cat .env*`
   - 훅마다 시험(tests/test_claude_hooks.py): 막는 경우 · 통과하는 경우
5. `scripts/setup-dev.sh`: venv · `pip install ".[dev]"` · hooksPath · .env.example → .env(없을 때만, 값 비움) · gitleaks 있는지 · check.sh 한 번 → 마지막 줄 `SETUP_OK`
6. `.github/pull_request_template.md`: 무엇을 · AI가 만든 범위 · **사람이 확인한 것**(파일 · 경계값 · 시험) · **사람이 고친 것** · check 마지막 줄
7. `docs/tasks/_TEMPLATE.md`(받는 곳 · 상태 · 가지 · 먼저 찾은 것 · 지시 · 완료 기준 · AI 보고 · 사람 검토 · AI가 정한 것) + `docs/tasks/README.md` 세 줄(지시는 앱 · 구현은 Claude Code · 검토 · 병합은 사람)
8. `.claude/skills/review-ai-diff/SKILL.md`: 사람이 AI PR을 볼 때 체크리스트 — 멱등(같은 입력 두 번) · 시간대(KST naive, now 주입) · 덮어쓰기 금지 · 경계값 시험이 같이 바뀌었나 · 시험을 지우거나 skip하지 않았나 · 비밀값 · 실제 데이터 · 읽기 전용 도구가 쓰기를 하지 않나 · 🔴는 재현된 것만
9. CLAUDE.md에 아래 문장을 **그대로** 더함(문구 다듬지 않음):
   - "작업 방식" 절 새로: `- 요청 범위 밖은 상관없는 코드 · 주석 · 모양도 건드리지 않는다.` / `- "됐다 · 통과"는 이번에 새로 돌린 명령의 마지막 줄이 있을 때만 쓴다. 보고 끝에 \`검증: <명령> → <마지막 줄>\`.` / `- 작업은 docs/tasks/T-NNN 파일로 받고, feature/T-NNN 가지에서 PR로 올린다. main에 바로 커밋하지 않는다.` / `- 사람이 PR에서 고친 커밋은 \`review:\` 접두어, Co-Authored-By 없이.`
   - "반드시 지킬 것"에 7번: `7. **비밀 파일을 화면에 내지 않기**: .env* · .mcp.json 을 cat · grep · head 로 출력하지 않는다(훅이 막는다). 같은지 확인은 해시 비교.`
10. README "AI 작업 방식" 절에 settings.json · check.sh · PR 템플릿 · docs/tasks 한 줄씩 추가
11. 공개 전 점검(보고만, 고치지 않음): gitleaks **전체 이력** 검사 결과 건수 · 실제처럼 보이는 전화 · 이메일 · 주소가 샘플 밖에 있는지 건수

## 완료 기준(앱)
- `scripts/setup-dev.sh` 마지막 줄 SETUP_OK · `scripts/check.sh` 마지막 줄 CHECK_PASS · 훅 시험 통과 · CI 초록
- PR 하나(feature/T-001-dev-setup → main), 병합은 사람이 리뷰한 뒤
- 11번 결과 한 줄(건수만)

## 결정(사람, 2026-12-14)
- plan.md · T-001 은 main에 직접 넣지 않고 feature/T-001-dev-setup 의 첫 커밋으로 넣는다.
- CI gitleaks 는 바이너리 직접 실행(버전 고정 + SHA256 체크섬 확인). gitleaks-action 은 쓰지 않는다.
- Stop 훅의 `검증:` 요구는 그 세션에서 파일을 바꾼 경우에만 적용한다. 질문·답변만 한 세션은 막지 않는다.

## 지시 변경
- 0번 새로: feature/T-001-dev-setup 가지를 만들고, 첫 커밋 `docs: 진행 계획과 T-001 작업 파일` 에 docs/plan.md · docs/tasks/T-001-dev-setup.md 만 넣는다.
- 3번 바꿈: CI에 gitleaks 단계 하나 — 공식 릴리스의 리눅스 바이너리를 버전 고정으로 받고, 같은 릴리스의 checksums 파일로 SHA256을 확인한 뒤 `gitleaks git` 으로 전체 이력을 검사한다. 이유 한 줄: 외부 액션·라이선스 조건에 기대지 않고 로컬 check.sh 와 같은 명령을 쓰기 위해. (gitleaks-action 라이선스 조건은 공식 문서로 확인해 "AI가 정한 것"에 한 줄 남긴다.)
- 4번 Stop 훅 바꿈: 이번 세션 기록(transcript)에 파일을 바꾼 도구 호출(Edit · Write · NotebookEdit, 또는 파일을 쓰는 Bash)이 있을 때만, 마지막 응답에 `검증:` 줄이 없으면 한 번 막는다. 이미 한 번 막힌 뒤(stop_hook_active)는 통과.
  - 시험 추가: ① 파일 변경 + 검증 없음 → 막음 ② 파일 변경 + 검증 있음 → 통과 ③ 파일 변경 없음 → 통과 ④ 두 번째 Stop → 통과

## AI 보고


## 사람 검토
<!-- PR에서 본 것 · 고친 것(있으면 review: 커밋) -->


## AI가 정한 것

