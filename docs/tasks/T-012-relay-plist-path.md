# T-012 relay plist 예시에 PATH 넣기

- 받는 곳: Claude Code
- 상태: 완료 <!-- 대기 · 진행 · 검토 · 완료 · 보류. Code가 시작하면 진행, PR을 Ready로 올릴 준비가 되면 검토, 병합 뒤 사람이 완료.
  보류는 "보류 — 이유". relay(scripts/relay.py)는 정확히 "대기"(뒤에 설명 없음)인 작업만 집는다 -->
- 가지: feature/T-012-relay-plist-path → Draft PR → reviewer 에이전트 → Ready → 사람 병합(T-009 흐름)
- 만든 곳: Claude 앱 · 2026-12-16 — 저장소 경로 이전 뒤 relay 설치에서 찾은 문제
- 관련: T-010(relay)

## 먼저 찾은 것(앱, 2026-12-16 맥에서 확인)
- 있음: launchd 실행 환경의 PATH 는 `/usr/bin:/bin:/usr/sbin:/sbin` 뿐이다. git 자격 증명이 `gh auth git-credential` 이라 gh(`/opt/homebrew/bin/gh`)를 못 찾아 relay 의 `git fetch` 가 실패했다("실패 T-NNN: git fetch 실패").
- 있음: 맥에 설치된 `~/Library/LaunchAgents/com.commerce-ops.relay.plist` 에만 `EnvironmentVariables` PATH 를 넣어 고쳤다(`/opt/homebrew/bin:__HOME__/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin`, `claude` 는 `~/.local/bin`). 그 뒤 launchd 가 창을 스스로 띄우는 것까지 확인.
- 없음: 저장소의 `deploy/mac/com.commerce-ops.relay.plist.example` 에는 PATH 가 없다. 다시 설치하면 같은 실패가 난다.
- 참고: 저장소는 `~/Documents` 밖(`~/commerce-ops-work/commerce-ops-automation`)으로 옮겼다. macOS 가 `~/Documents` 를 막아 launchd 의 python3 가 relay.py 를 못 읽었기 때문.

## 지시(앱) — 계획 먼저 보고 → 사람 승인 뒤 구현
1. 첫 커밋으로 이 작업 파일(`docs/tasks/T-012-relay-plist-path.md`)을 넣는다(T-010 과 같은 방식).
2. `deploy/mac/com.commerce-ops.relay.plist.example` 에 `EnvironmentVariables` → `PATH` 를 넣는다. 값은 `/opt/homebrew/bin:__HOME__/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin`(gh · claude 위치 포함). 머리 주석에 왜 필요한지 한 줄.
3. `docs/tasks/README.md` "자동 실행(relay, 맥 전용)" 설치 안내에 적는다: 저장소를 `~/Documents` · `~/Desktop` 등 보호 폴더 밖에 둘 것, PATH 에 gh 가 있어야 git fetch 가 된다는 것, 첫 실행 때 뜨는 macOS 자동화(Terminal 제어) 권한 창을 허용해야 한다는 것.
4. 시험 추가(기존 `tests/test_relay.py` 또는 `tests/test_deploy_config.py`): 예시 plist 를 `plistlib` 로 읽어 `EnvironmentVariables.PATH` 가 있고 `/opt/homebrew/bin` 과 `/usr/bin` 을 포함하는지.

## 할 일
<!-- 앱이 쓴다. Code는 끝난 항목에 체크([x])만 한다 -->
- [x] 작업 파일 첫 커밋
- [x] 예시 plist 에 PATH 추가
- [x] README 설치 안내 보강(보호 폴더 · PATH · 자동화 권한)
- [x] 예시 plist PATH 시험
- [x] Draft PR → reviewer 에이전트 리뷰

## 완료 기준(앱)
- `scripts/check.sh` 마지막 줄 CHECK_PASS · CI 초록
- PR 하나(feature/T-012-relay-plist-path → main), 병합은 사람이 리뷰한 뒤
- push 전 `gh auth status` 활성 계정 = aceben81 확인(AI 보고에 한 줄)

## 결정(사람, 2026-12-16)
<!-- 지시보다 우선한다 -->
- 계획 승인 (Akro, 2026-12-16 Code 창에서 '진행해')

## 지시 변경
<!-- 지시보다 우선한다 -->

## 다음 지시
- [x] 결정 칸 반영 확인 후 reviewer 재리뷰, 문제 없으면 상태 검토
- [x] PR 9 본문을 `.github/pull_request_template.md` 칸 그대로 다시 쓰기(`gh pr edit 9 --body-file`, PR 8 수준): 무엇을(작업 파일 링크 + 왜: launchd fetch 실패 · 저장소 이전) / AI가 만든 범위(커밋 목록, 앱이 쓴 칸은 따로 커밋한 것 표시) / AI 리뷰 1~3차 차수별 판정 · 지적 · 반영 커밋 / 검토 때 볼 것(Intel 맥 PATH, 시험은 PATH 존재만 봄 · 실제 launchd 실행은 사람이 맥에서 확인, .venv 는 앱이 다시 만듦) / 사람이 확인한 것 · 사람이 고친 것은 칸만 두고 비움 / 마지막 `검증: scripts/check.sh → <마지막 줄>`. 그 뒤 reviewer 재리뷰, 문제 없으면 상태 검토 유지

## AI 보고
<!-- 한 일 · 커밋 · 남은 것. 결과 · 판단 근거만 — 로그 원문 · 화면 붙여넣기 · 토큰 수치 금지.
     비어 있으면(주석 · 빈 줄만) Stop 훅이 막는다. 마지막 줄: 검증: <명령> → <마지막 줄> -->
- 1번 끝: 작업 파일 첫 커밋 `9dd7591`.
- 계획은 사람이 승인(2026-12-16) → 구현.
- 2번 `17fe6e8`: 예시 plist 에 `EnvironmentVariables.PATH` 추가, 머리 주석에 이유 한 줄. `plutil -lint` OK.
- 3번 `5aa98f1`: README 설치 항목에 보호 폴더 밖 · PATH(gh · claude, Intel 맥은 `/usr/local/bin`) · 자동화 권한 허용(거부했으면 다시 켜는 곳) 세 줄.
- 4번 `64290f2`: `tests/test_deploy_config.py` 에 plist PATH 시험. PATH 에서 `/opt/homebrew/bin` 을 빼면 실패하는 것 확인 후 되돌림.
- push 전 `gh auth status` 활성 계정 = aceben81.
- 남은 것: 메인 폴더 `.venv` 가 저장소 이전 전 경로를 가리켜 `pytest` · `ruff` 실행 파일이 "bad interpreter" 로 실패한다(범위 밖이라 손대지 않음, venv 다시 만들기 필요).
  이번 검사는 저장소 밖 임시 폴더에 `python -m pytest/ruff/alembic` 를 부르는 짧은 실행 파일을 두고 PATH 앞에 붙여 돌림.
- Draft PR #9 → AI 리뷰 1차: 🔴 0 · 🟡 2, 판정 "수정 필요"(코드 지적 없음).
  - 🟡1 리뷰어 환경에 pytest · ruff 가 없어 CHECK_PASS 를 다시 확인하지 못함, CI 진행 중 → 그 뒤 CI `secrets` · `test (3.12)` · `test (3.13)` 모두 pass 확인. 해소.
  - 🟡2 승인이 AI 보고 한 줄에만 있고 "## 결정(사람)" 칸이 비어 있음 → 사람 칸이라 Code 가 대신 쓰지 않음. 사람이 적은 뒤 다시 리뷰(새 코멘트)하고 "문제 없음"이면 Ready.
- 다음 지시: 앱이 쓴 결정(사람) · 다음 지시 칸을 고치지 않고 `70f5eca` 로 커밋(T-010 `25b4fdd` 와 같은 방식), 상태 진행 `7e8517d`.
  - AI 리뷰 2차(head `7e8517d`): 🔴 0 · 🟡 1, "수정 필요". 결정 칸 🟡 는 해소, 남은 🟡 는 head CI 가 아직 진행 중이던 것(1차 뒤 "pass 확인"은 이전 커밋의 CI 였음).
  - head CI `secrets` · `test (3.12)` · `test (3.13)` 모두 pass 확인 뒤 AI 리뷰 3차: 🔴 0 · 🟡 0, 판정 "문제 없음" → 상태 검토, PR Ready.
  - push 전 `gh auth status` 활성 계정 = aceben81.
  - 남은 것(그대로): 메인 폴더 `.venv` 경로 깨짐. 이번 검사도 임시 폴더의 `python -m` 실행 파일을 PATH 앞에 붙여 돌림.
- 다음 지시 2(PR 본문): 앱이 쓴 다음 지시를 고치지 않고 `afe22ac` 로 커밋, 상태 진행 `0b6280a`.
  - 앱이 다시 만든 메인 폴더 `.venv` 로 우회 없이 `scripts/check.sh` → CHECK_PASS(`.venv/bin` 을 PATH 앞에 붙임). 위 "남은 것"은 해소.
  - PR 9 본문을 템플릿 칸대로 `gh pr edit 9 --body-file` 로 다시 씀(무엇을 · 왜 / AI가 만든 범위, 앱 칸 커밋 `70f5eca` · `afe22ac` 따로 / AI 리뷰 차수별 / 검토 때 볼 것 / 사람 칸 비움 / 검증 줄).
  - AI 리뷰 4차(head `0b6280a`): 🔴 0 · 🟡 2, "수정 필요". 🟡1 head CI 진행 중 · 새 check 실행이 AI 보고에 없음 → head CI `secrets` · `test (3.12)` · `test (3.13)` 모두 pass 확인, 이 줄들로 기록. 🟡2 본문 1차 🟡2 반영 줄의 주체 표기가 `70f5eca` 커밋 메시지와 다름 → "사람 승인을 앱이 결정 칸에 적었고 Code 가 그대로 커밋"으로 본문 수정.
  - push 전 `gh auth status` 활성 계정 = aceben81.
  - head `74c8cd5`(4차 반영 기록) CI 모두 pass 확인 뒤 AI 리뷰 5차: 🔴 0 · 🟡 0, 판정 "문제 없음" → 상태 검토 유지(PR 은 이미 Ready).
- 검증: `scripts/check.sh` → CHECK_PASS

## 사람 검토
<!-- PR에서 본 것 · 고친 것(있으면 review: 커밋) -->


## AI가 정한 것
<!-- 지시에 없던 선택을 한 줄씩, 이유와 함께 -->
- 작업 파일에 "## AI 보고" 이하 칸이 없어 `_TEMPLATE.md` 의 칸을 그대로 붙임(Stop 훅이 보고 칸을 찾으므로).
