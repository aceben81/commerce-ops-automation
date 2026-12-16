# T-013 relay 같은 작업은 같은 창에서, 끝나면 창 닫기

- 받는 곳: Claude Code
- 상태: 보류 — 계획 승인 필요(아래 AI 보고 · 결정 2건) <!-- 대기 · 진행 · 검토 · 완료 · 보류. Code가 시작하면 진행, PR을 Ready로 올릴 준비가 되면 검토, 병합 뒤 사람이 완료.
  보류는 "보류 — 이유". relay(scripts/relay.py)는 정확히 "대기"(뒤에 설명 없음)인 작업만 집는다 -->
- 가지: feature/T-013-relay-same-window → Draft PR → reviewer 에이전트 → Ready → 사람 병합(T-009 흐름)
- 만든 곳: Claude 앱 · 2026-12-16 — 사람 요청 "동일 아이디는 같은 창에서 진행하고, 완료되면 창 종료"
- 관련: T-010(relay), T-012

## 먼저 찾은 것(앱, 2026-12-16 맥에서 확인)
- 있음: 2026-12-16 22:44 T-012 이어 받기 때 이미 T-012 Code 창이 열려 있었는데 relay 가 새 창을 띄웠다(로그 "이어 받기 T-012: 창 띄움"). 같은 worktree 에 Code 가 둘 돌게 됨.
- 원인: `code_running_in()` 이 `lsof +c 0 -d cwd` 의 명령 이름(`c` 줄)이 `claude` 로 시작하거나 `node` 인지로 Code 를 찾는다. 이 맥의 Code 는 네이티브 설치라 `~/.local/bin/claude` → `~/.local/share/claude/versions/2.1.348` 심볼릭 링크이고, lsof 명령 이름은 `2.1.348` 로 나온다. 그래서 창이 있어도 "없음"으로 판단. (`ps -o comm` 은 `claude` 로 나옴)
- 있음: 새 창은 `osascript ... tell application "Terminal" to do script "<cd && claude ...>"` 로만 연다. 창에 이름표가 없어 어느 창이 어느 작업인지 relay 가 모른다.
- 없음: 작업이 끝난 뒤 창을 닫는 기능.

## 지시(앱) — 계획 먼저 보고 → 사람 승인 뒤 구현
1. 첫 커밋으로 이 작업 파일을 넣는다(T-010 과 같은 방식).
2. **창 찾기 고치기**: 명령 이름이 아니라 실제 실행 파일 경로 · 인자로 Code 를 알아본다(예: `ps -axo pid=,comm=,args=` 로 `claude` 실행 파일(심볼릭 링크 대상 `.../claude/versions/*` 포함) 또는 npm 설치 `node .../claude` 를 고른 뒤 그 pid 들의 cwd 만 `lsof -a -p <pids> -d cwd` 로 확인). 네이티브 · npm 두 설치 모두 시험.
3. **같은 창에 이어 받기**: 창을 띄울 때 Terminal 탭에 작업 번호 이름표를 단다(예: custom title `commerce-ops T-NNN`). 이어 받기 때 그 이름표의 탭이 있고 그 안에서 Code 가 돌고 있으면 새 창을 띄우지 않고 그 탭에 "T-NNN 다음 지시 해" 를 넘긴다(방법은 계획에서 제안: 예 `do script ... in` 그 탭, 또는 지금처럼 알림만 + 사람이 그 창에 입력). 이름표 탭은 있는데 Code 가 끝나 셸만 남았으면 그 탭에서 `claude "T-NNN 다음 지시 해"` 를 다시 실행(새 창 아님).
4. **끝난 창 닫기**: 작업 파일 상태가 `완료`(병합 뒤)이거나, `검토` 이면서 그 탭의 Code 가 N분(기본 30, 설정 가능) 입력 없이 멈춰 있으면, relay 가 그 탭을 닫는다. **relay 가 이름표를 단 탭만** 닫는다(다른 프로젝트 창, 이름표 없는 창은 절대 건드리지 않음). 진행 중인 Code 를 강제로 죽이지 않는다(Code 를 정상 종료하거나, 이미 셸만 남은 탭만 닫기 — 방법은 계획에서 제안). 닫은 것은 로그 한 줄.
5. 같은 작업 번호로 Code 창이 둘 이상이면 새로 띄우지 않고 로그 + 맥 알림만.
6. 시험(`tests/test_relay.py`): 네이티브 설치 이름(버전 숫자) · npm(node) 모두 창 찾기 / 이름표 탭 있음 → 새 창 없이 같은 탭에 넘김 / 이름표 탭 없음 → 새 창 / 완료 → 이름표 탭만 닫음 / 이름표 없는 창 · 다른 프로젝트 창은 안 닫음 / 검토 + N분 미만이면 안 닫음.

## 할 일
<!-- 앱이 쓴다. Code는 끝난 항목에 체크([x])만 한다 -->
- [x] 작업 파일 첫 커밋
- [ ] 창 찾기 고치기(네이티브 설치)
- [ ] 이름표 탭 · 같은 창 이어 받기
- [ ] 끝난 창 닫기(이름표 탭만)
- [ ] 중복 창 방지
- [ ] 시험
- [ ] README relay 안내 갱신
- [ ] Draft PR → reviewer 에이전트 리뷰

## 완료 기준(앱)
- `scripts/check.sh` 마지막 줄 CHECK_PASS · CI 초록
- PR 하나(feature/T-013-relay-same-window → main), 병합은 사람이 리뷰한 뒤
- push 전 `gh auth status` 활성 계정 = aceben81 확인(AI 보고에 한 줄)
- PR 본문은 `.github/pull_request_template.md` 칸 그대로, reviewer가 빠진 칸을 🟡로 지적

## 결정(사람, YYYY-MM-DD)
<!-- 지시보다 우선한다 -->

## 지시 변경
<!-- 지시보다 우선한다 -->

## AI 보고
<!-- 한 일 · 커밋 · 남은 것. 결과 · 판단 근거만 — 로그 원문 · 화면 붙여넣기 · 토큰 수치 금지.
     비어 있으면(주석 · 빈 줄만) Stop 훅이 막는다. 마지막 줄: 검증: <명령> → <마지막 줄> -->
- 1번 끝: 작업 파일 첫 커밋 `3147646`.
- 계획(구현 전, 사람 승인 기다림). 맥에서 확인한 것: Terminal 탭에서 `custom title` · `busy`(셸 말고 다른 프로세스가 돎) · `processes` · `tty` 를 AppleScript 로 읽을 수 있다. `ps` 의 Code 는 `claude`(네이티브, 링크 대상 `.../claude/versions/<버전>`), Claude 데스크톱 앱은 `/Applications/Claude.app/...` 로 나와 이름만으로 고르면 섞인다.
  1. 창 찾기(`find_code_processes`): `ps -axo pid=,tty=,args=` 의 첫 인자가 ① 파일 이름이 정확히 `claude` ② `.../claude/versions/<버전>` ③ `node` 이고 뒤 인자가 `.../claude` 또는 `@anthropic-ai/claude-code/cli.js` 인 것만 Code. `.app/` 안의 실행 파일은 뺀다. 그 pid 들만 `lsof -a -p <pids> -d cwd -Fpn` 로 cwd 확인. ps · lsof 출력 파싱은 순수 함수로 두고 출력 문자열을 넣어 시험.
  2. 이름표: 창을 띄울 때 `set t to do script "<cd && claude ...>"` 뒤 `set custom title of t to "commerce-ops T-NNN"`. 탭 찾기는 모든 창 · 탭에서 custom title 이 정확히 그 이름표인 것만, (창 id, 탭 번호, tty, busy) 로 읽는다. 탭 안 Code 여부 = 1번 Code 중 tty 가 그 탭 tty 이고 cwd 가 그 worktree 아래인 것.
  3. 이어 받기: 이름표 탭 + Code 돎 → 새 창 없이 그 탭을 앞으로 가져오고(선택 · 창 앞으로) 맥 알림 "열린 창에 T-NNN 다음 지시 해 입력"(결정 A). 이름표 탭 + 셸만(busy 아님) → `do script "claude 'T-NNN 다음 지시 해'" in` 그 탭. 이름표 탭 없음 → 지금처럼 새 창(이름표 붙임).
  4. 닫기: 매 주기(relay.off 면 안 함, 대기 작업이 없어도) 이름표 탭이 있는 작업만 본다. 메인 폴더 작업 파일이 `완료`, 또는 `검토` 이면서 그 탭 tty 장치의 마지막 입출력 시각(`os.stat(/dev/ttysNNN)` atime · mtime 중 늦은 것)이 N분(환경변수 `RELAY_IDLE_CLOSE_MIN`, 기본 30) 넘게 지났을 때. 셸만 남은 탭(busy 아님 · Code 없음)은 그 창이 탭 하나뿐일 때만 `close` 창. Code 가 아직 돌면 죽이지 않고 결정 B 대로. 닫음은 로그 한 줄. 이름표가 정확히 `commerce-ops T-NNN` 이 아닌 창 · 탭은 읽기만 하고 아무것도 하지 않는다.
  5. 중복: 그 worktree 의 Code 가 둘 이상이거나 같은 이름표 탭이 둘 이상이면 띄우지 않고 로그 + 맥 알림. 넘긴 것으로 적지 않고 지금의 failed 횟수(MAX_RESUME_TRIES)에 태워 5분마다 되풀이되지 않게 한다.
  6. 시험: Terminal 조작은 `TerminalPort`(탭 목록 · 띄우기 · 탭에 실행 · 앞으로 · 닫기 · 알림)로 묶고 시험은 가짜로 바꾼다. 지시 6번 항목 모두 + Claude.app 은 Code 로 안 셈 + relay.off 면 닫지 않음.
  7. README relay 안내에 이름표 · 같은 창 · 닫기 조건 · `RELAY_IDLE_CLOSE_MIN` 몇 줄.
- 결정 A(이어 받기, Code 가 돌고 있는 탭): 추천 = 탭을 앞으로 + 알림만(사람이 입력). 대안 = `do script "T-NNN 다음 지시 해" in` 탭으로 글자를 넣고 Enter. 대안은 Code 가 권한 확인 창을 띄워 둔 상태면 Enter 가 "허용"으로 들어갈 수 있어(글자 중 숫자 0 · 1 · 3 도 선택지 키) 추천하지 않음.
- 결정 B(닫기, 그 탭에 Code 가 아직 돎): 추천 = 죽이지 않고 알림 한 번("T-NNN 끝남 — 창에서 /exit 하면 relay 가 닫음"), 사람이 /exit 한 뒤 다음 주기에 셸만 남은 탭을 닫는다. 대안 = relay 가 `/exit` 를 입력해 정상 종료. 대안은 A 와 같은 Enter 위험이 있음.
- 상태를 `보류 — 계획 승인 필요` 로 둔 이유: 승인을 앱이 "## 결정(사람)" · "## 다음 지시" 로 쓰려면 상태가 진행이 아니어야 하고, relay 는 worktree 상태가 진행이면 넘기지 않는다.
- 검증: 아직 코드 변경 없음(작업 파일만). 구현 뒤 `scripts/check.sh` 로 확인.

## 사람 검토
<!-- PR에서 본 것 · 고친 것(있으면 review: 커밋) -->

## AI가 정한 것
<!-- 지시에 없던 선택을 한 줄씩, 이유와 함께 -->
- 지시 4번의 다른 프로젝트 이름 두 개를 "다른 프로젝트 창" 으로 바꿔 커밋함: pre-commit 이름 검사가 그 줄을 막았고, 훅 안내가 일반 표현으로 바꾸라고 함. 뜻은 같음.
