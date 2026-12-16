# T-012 relay plist 예시에 PATH 넣기

- 받는 곳: Claude Code
- 상태: 진행 <!-- 대기 · 진행 · 검토 · 완료 · 보류. Code가 시작하면 진행, PR을 Ready로 올릴 준비가 되면 검토, 병합 뒤 사람이 완료.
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
- [ ] 예시 plist 에 PATH 추가
- [ ] README 설치 안내 보강(보호 폴더 · PATH · 자동화 권한)
- [ ] 예시 plist PATH 시험
- [ ] Draft PR → reviewer 에이전트 리뷰

## 완료 기준(앱)
- `scripts/check.sh` 마지막 줄 CHECK_PASS · CI 초록
- PR 하나(feature/T-012-relay-plist-path → main), 병합은 사람이 리뷰한 뒤
- push 전 `gh auth status` 활성 계정 = aceben81 확인(AI 보고에 한 줄)

## 결정(사람, YYYY-MM-DD)
<!-- 지시보다 우선한다 -->

## 지시 변경
<!-- 지시보다 우선한다 -->

## AI 보고
<!-- 한 일 · 커밋 · 남은 것. 결과 · 판단 근거만 — 로그 원문 · 화면 붙여넣기 · 토큰 수치 금지.
     비어 있으면(주석 · 빈 줄만) Stop 훅이 막는다. 마지막 줄: 검증: <명령> → <마지막 줄> -->
- 1번 끝: 작업 파일 첫 커밋 `9dd7591`.
- 계획(사람 승인 대기, 승인 뒤 구현):
  - 2번 `deploy/mac/com.commerce-ops.relay.plist.example`: `EnvironmentVariables` → `PATH` = `/opt/homebrew/bin:__HOME__/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin`.
    머리 주석에 한 줄 "launchd PATH 는 /usr/bin:/bin:/usr/sbin:/sbin 뿐 → gh(git 자격 증명) · claude 를 못 찾아 git fetch 가 실패하므로 넣음". `__HOME__` 바꾸기 안내는 기존 주석 그대로 적용됨.
  - 3번 `docs/tasks/README.md` "자동 실행" 설치 항목: 보호 폴더(`~/Documents` · `~/Desktop` · `~/Downloads`) 밖에 저장소를 둘 것(launchd python3 가 relay.py 를 못 읽음) /
    plist PATH 에 gh · claude 위치가 있어야 함(Intel 맥이면 `/usr/local/bin` 으로 바꿈) / 기존 "자동화 창이 뜬다" 줄을 "허용해야 창이 열린다"로 보강.
  - 4번 `tests/test_deploy_config.py` 에 시험 1개: `plistlib.load` → `EnvironmentVariables["PATH"]` 가 있고 `:` 로 나눈 항목에 `/opt/homebrew/bin` · `/usr/bin` 포함.
    (test_relay.py 는 relay.py 동작 시험이라 설정 파일 검사인 test_deploy_config.py 에 둠)
  - 5번 `scripts/check.sh` → push 전 `gh auth status` 확인 → Draft PR → reviewer 에이전트.

## 사람 검토
<!-- PR에서 본 것 · 고친 것(있으면 review: 커밋) -->


## AI가 정한 것
<!-- 지시에 없던 선택을 한 줄씩, 이유와 함께 -->
- 작업 파일에 "## AI 보고" 이하 칸이 없어 `_TEMPLATE.md` 의 칸을 그대로 붙임(Stop 훅이 보고 칸을 찾으므로).
