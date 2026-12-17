# T-013 relay 같은 작업은 같은 창에서, 끝나면 창 닫기

- 받는 곳: Claude Code
- 상태: 완료 — PR 10 병합 2026-12-17 <!-- 대기 · 진행 · 검토 · 완료 · 보류. Code가 시작하면 진행, PR을 Ready로 올릴 준비가 되면 검토, 병합 뒤 사람이 완료.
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
- [x] 창 찾기 고치기(네이티브 설치)
- [x] 이름표 탭 · 같은 창 이어 받기
- [x] 끝난 창 닫기(이름표 탭만)
- [x] 중복 창 방지
- [x] 시험
- [x] README relay 안내 갱신
- [ ] Draft PR → reviewer 에이전트 리뷰

## 완료 기준(앱)
- `scripts/check.sh` 마지막 줄 CHECK_PASS · CI 초록
- PR 하나(feature/T-013-relay-same-window → main), 병합은 사람이 리뷰한 뒤
- push 전 `gh auth status` 활성 계정 = aceben81 확인(AI 보고에 한 줄)
- PR 본문은 `.github/pull_request_template.md` 칸 그대로, reviewer가 빠진 칸을 🟡로 지적

## 결정(사람, 2026-12-17)
<!-- 지시보다 우선한다 -->
- 계획 승인 (Akro 위임, 2026-12-17 채팅)
- 결정 A: 추천안. Code 가 도는 이름표 탭은 앞으로 가져오고 맥 알림만(글자 입력 안 함)
- 결정 B: 추천안. Code 를 죽이지 않고 알림 한 번, 사람이 /exit 한 뒤 셸만 남은 탭을 닫음
- 리뷰 3차 결정(Akro, 2026-12-17 채팅 "추천대로"):
  1) push · PR 만들기는 allow 에 넣지 않고 지금처럼 ask 에서만 뺀 상태로 둔다(자동 모드면 묻지 않음).
  2) `.claude/settings.json` deny 에 `Bash(git push --no-verify:*)` 를 더한다. 공개 뒤 GitHub main 가지 보호는 사람이 켠다(README 에 한 줄).
  3) 실제 Terminal 창 확인(같은 창 이어 받기 · 닫기)은 병합 뒤 T-006 때 사람이 본다. 이 PR 의 남은 위험으로 적는다.

## 지시 변경
<!-- 지시보다 우선한다 -->

## 다음 지시
- [x] 계획대로 구현(결정 A · B 추천안), Draft PR, reviewer 리뷰
- [x] 같은 PR 에서 `docs/tasks/T-012-relay-plist-path.md` 상태를 `완료` 로(PR 9 병합 2026-12-16)
- [x] PR 본문은 `.github/pull_request_template.md` 칸 그대로(사람 칸은 비워 둠), reviewer 가 빠진 칸을 🟡로 지적하게 reviewer 점검 항목에 추가
- [x] 리뷰 3차 결정 3건 반영(결정 칸) → reviewer 다시 리뷰, 문제 없으면 Ready · 상태 검토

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
- 구현(다음 지시 1, 결정 A · B 추천안): 커밋 `877b200`(relay · 시험) · `dc9ea1a`(docs/tasks/README relay 안내) · `27e2c36`(reviewer 점검 항목) · `9d74452`(T-012 완료).
  - Code 찾기: `ps` 실행 파일 경로 · 인자로 고른 뒤 그 pid 들의 cwd 만 `lsof` 로 확인. 이 맥에서 읽기만 해 보니 이 창(네이티브, ttys004)을 T-013 worktree 의 Code 로 찾았다(예전 방식은 못 찾던 경우). Claude.app 은 빠지고 VS Code 확장의 Code 는 Code 로 센다.
  - 계획과 달라진 점: 이름표를 탭 custom title 대신 잠금 파일 `tab=<창 id>:<tty>` 로 했다. 이유는 아래 "AI가 정한 것".
  - 이어 받기: 이름표 탭에 Code → 앞으로 + 알림(결정 A) / 셸만 → 그 탭에서 다시 실행 / 이름표 탭 없음 + Code 없음 → 새 창 / 이름표 없는 창에 Code → 알림만 / Code 둘 이상 → 알림 + 실패 횟수(3번에서 멈춤).
  - 닫기: 완료, 또는 검토이고 남은 다음 지시가 없으며 tty 가 N분 넘게 입출력 없음(N=`RELAY_IDLE_CLOSE_MIN`, 기본 30). Code 가 돌면 알림 한 번(결정 B). 셸만 남은 탭은 그 창에 탭이 하나이고 셸 작업 폴더가 worktree 일 때만 닫는다. 닫기 직전 AppleScript 안에서 tty · busy · 탭 수를 다시 확인한다.
  - 경계: N분 정확히는 닫지 않는다(29 · 30 안 닫음, 31 닫음). 시험을 먼저 쓰고 돌렸을 때 30분에 닫히는 버그가 나와 코드를 고쳤다.
  - AppleScript 는 `osacompile` 로 문법만 확인했다(실행 안 함). 탭 목록 · Code 찾기 · tty 작업 폴더는 이 맥에서 읽기 전용으로 실제 실행해 확인. 창 띄우기 · 탭에서 실행 · 앞으로 · 닫기는 실제 창으로 돌려 보지 않았다(사람이 relay 설치 뒤 확인 필요).
  - 시험: `tests/test_relay.py` 기존 시험은 가짜 Launcher 대신 가짜 TerminalPort 로 바꿨다(지우거나 skip 한 것 없음, 이름 그대로). `test_code_running_in_reads_lsof_cwd_only` 는 없앤 함수의 시험이라 `test_is_code_args` · `test_find_code_processes_*` 로 바꿨다. 새 시험: 지시 6번 항목 전부 + 이름표 기록 형식 · relay.off 면 안 닫음 · 탭 여럿 · 셸이 다른 폴더 · 사람이 창을 닫음 · 이름표 기록 없으면 Terminal 안 물음.
- 다음 지시 3: reviewer 점검 항목에 PR 본문 템플릿 칸 확인(빠진 칸 · AI 칸 비움 → 🟡, 사람 칸은 비어 있어도 됨) + `tests/test_reviewer_agent.py` 시험 하나.
- push 전 `gh auth status` 활성 계정 = aceben81 확인.
- Draft PR: #10. 그 뒤 `f0276bb`: reviewer 템플릿 점검에서 AI 리뷰 칸(리뷰 뒤에 채움)은 비어도 되게 고침(안 그러면 늘 🟡).
- (해결됨, 아래 settings.json 결정 줄) 그때 남은 것: 사람이 채팅에서 `.claude/settings.json` 변경(ask 에서 `gh pr create` · `gh pr ready` 뺌)도 이 PR 에 넣으라고 함. 그 변경만 넣으면 `tests/test_claude_hooks.py` 의 ask 시험이 실패하고(전체 pytest 1 실패) README "PR 만들기 · Ready 는 사람 승인" 줄과 어긋남. 시험 · README 도 같이 바꿀지(사람 승인 단계를 줄이는 변경) 사람 답을 기다림. settings 가 들어오면 리뷰를 다시 해야 하므로 reviewer 는 그 뒤에 한 번 돌림. settings.json 은 아직 커밋 안 함.
- settings.json 결정(사람, 2026-12-17 채팅 "settings.json 포함하고 시험과 README도 맞춰 고친 뒤 reviewer 리뷰까지"): `5c64927` 에 settings.json · `tests/test_claude_hooks.py` ask 시험 · README 두 곳을 같이 넣음. push · 병합은 그대로 ask, force push 는 deny. (뒤에 `5e14cc0` 에서 push 도 ask 에서 빠짐 — 아래 push 결정 줄)
- AI 리뷰 1차(head `5c64927`): 수정 필요(🔴 0, 🟡 5). 반영:
  - 🟡1 settings 결정 기록 없음 · 보고가 낡음 → 위 settings.json 결정 줄(사람 채팅 인용) · 낡은 줄에 "해결됨" 표시. "결정(사람)" 칸은 사람 · 앱 칸이라 Code 가 쓰지 않음.
  - 🟡2 ask 시험 이름 → `529ef11` 이름을 push · merge 로.
  - 🟡3 PR 본문 범위 · check 줄 → 본문 갱신(커밋 목록 전부, check 는 마지막 커밋 뒤 새로 돌린 줄).
  - 🟡4 같은 주기에 닫고 새 창 → `8f295e1` 고침 + 시험(고치기 전 코드로 실패 확인), docs/ai-review-log.md 기록.
  - 🟡5 실제 창 조작 미실행 · tty 시각으로 본 입출력 없음이 Code 화면 다시 그리기로 끝내 안 닫힐 수 있음 → 코드로 풀 수 없고 사람이 relay 설치 뒤 실제 창으로 확인할 일. 안 닫히는 쪽으로만 틀리므로(닫으면 안 될 창을 닫지는 않음) 안전 쪽.
  - (2차 · 3차 리뷰도 같은 환경 문제로 시험 못 돌림. CI 로 대신 확인 — 아래)
  - reviewer 가 시험을 못 돌림: worktree 에 .venv 가 없고 reviewer 훅이 절대 경로 pytest 를 막음. 환경 문제로 남김(훅 · 권한은 고치지 않음).
- AI 리뷰 2차(head `1fc1069`): 수정 필요(🔴 0, 🟡 3). 🟡1 settings 결정 날짜를 2026-12-18 로 잘못 적음 → 2026-12-17 로 고침(작업 파일 · PR 본문). 🟡2 reviewer 가 시험을 못 돌림(환경) · 🟡3 실제 창 확인 → 둘 다 사람 확인으로 남김(1차 🟡5 와 같은 것).
- push 결정(사람, 2026-12-17 채팅 "settings.json 에서 일반 push 도 묻지 않게 바꿨어. main 직접 push 는 .githooks/pre-push 에서도 막고"): `5e14cc0`. settings 는 사람이 바꾼 그대로 커밋(ask 는 `gh pr merge` 만, deny 에 `git push origin main` · `git push origin HEAD:main` 추가). pre-push 는 원격 ref 가 `refs/heads/main` 이면 삭제 포함 막음(가지 이름을 바꿔 쓴 push 처럼 설정 deny 의 명령 모양으로 못 잡는 경우까지). 시험: main 막기 3개(고치기 전 hook 으로 3개 모두 실패 확인) · 다른 가지 · `main-notes` · 태그 `main` 은 통과 3개. ask 시험은 이름 · 기대값을 새 규칙에 맞춤. README 두 곳 갱신.
- AI 리뷰 3차(head `aa06a28`): 수정 필요(🔴 0, 🟡 5). 반영:
  - 🟡1 README 두 곳이 "push · Draft PR · Ready 는 묻지 않음"이라 썼지만 settings 는 ask 에서 뺐을 뿐 allow 가 아님 → 문구를 실제대로 고침(권한 모드에 따라 물을 수 있음). allow 에 넣을지는 사람 결정(권한 설정은 Code 가 바꾸지 않음).
  - 🟡2 `git push --no-verify origin main` 은 pre-push 를 건너뛰고 deny 명령 모양에도 안 걸림 → README 에 한계를 적음. 막을 방법(deny 에 `--no-verify` 형태 추가 / GitHub main 가지 보호)은 사람 결정.
  - 🟡3 작업 파일 낡은 "push 는 그대로 ask" 줄에 뒤 변경 표시, PR 본문에 `aa06a28` 추가.
  - 🟡4 시험 확인: PR #10 CI secrets · test(3.12) · test(3.13) 모두 pass(head `aa06a28`).
  - 🟡5 실제 Terminal 창 확인: 사람이 relay 설치 뒤.
- 다음 지시 1 은 [ ] 로 둠: reviewer 판정이 "문제 없음"이 아니어서 Ready 로 못 올림. 남은 🟡 는 사람 결정 2건 · 실제 창 확인 1건이라 Code 가 혼자 풀 수 없음 → 상태 보류. 결정이 오면 반영 뒤 reviewer 를 다시 돌린다.
- 리뷰 3차 결정 반영(다음 지시 4, 결정 칸 2026-12-17):
  - 1) push · PR 만들기: settings 를 바꾸지 않음(ask 에서만 뺀 지금 그대로). README 두 곳 문구("allow 도 아니라 실제로 묻는지는 권한 모드에 따름")가 이미 결정과 맞아 그대로 둠.
  - 2) `6cbbe5a`: settings deny 에 `Bash(git push --no-verify:*)` 추가 · settings 시험에 기대값 추가(고치기 전 settings 로 실패 확인) · README 두 곳에 "`--no-verify` 를 뒤에 붙인 모양은 설정 deny 가 못 막으니 공개 뒤 GitHub main 가지 보호는 사람이 켠다" 한 줄.
  - 3) 실제 Terminal 창 확인(같은 창 이어 받기 · 닫기)은 병합 뒤 T-006 때 사람이 봄 → PR 본문에 남은 위험으로 적음.
  - 이 worktree 에 .venv 가 없어 시험 · check 는 메인 폴더의 .venv 도구로 돌림.
- AI 리뷰 4차(head `fe2120b`): 수정 필요(🔴 0, 🟡 2). 🟡1 README · PR 본문의 우회 예시 `git push origin main --no-verify` 는 이미 deny `git push origin main:*` 에 걸림 → `d9658d5` 예시를 `git push -u origin main --no-verify` 로 고침 · PR 본문 갱신. 🟡2 reviewer 가 시험을 못 돌림(환경, 1~3차와 같음) → CI secrets · test(3.12) · test(3.13) 모두 pass(head `fe2120b`).
- AI 리뷰 5차(head `40f4af6`): 수정 필요(🔴 0, 🟡 2). 🟡1 리뷰 중 CI test 잡이 끝나지 않음 → 끝난 뒤 secrets · test(3.12) · test(3.13) 모두 pass(head `40f4af6`). 🟡2 PR 본문 범위에 `40f4af6` 빠짐 → 본문에 추가.
- AI 리뷰 6차(head `40f4af6`): 문제 없음(🔴 0, 🟡 0). reviewer 는 이번에도 로컬 시험을 못 돌렸고(worktree 에 pytest · ruff 없음) 같은 head 의 CI pass 로 대신 확인. → PR #10 Ready, 다음 지시 1 · 4 [x], 상태 검토. 이 보고 커밋은 리뷰 뒤 작업 파일만 바꾼 것.
- 남은 것(사람): 실제 Terminal 창 확인(병합 뒤 T-006) · 공개 뒤 GitHub main 가지 보호 · 병합.
- 검증: `scripts/check.sh` → CHECK_PASS

## 사람 검토
<!-- PR에서 본 것 · 고친 것(있으면 review: 커밋) -->

## AI가 정한 것
<!-- 지시에 없던 선택을 한 줄씩, 이유와 함께 -->
- 이름표를 Terminal 탭 custom title 이 아니라 잠금 파일의 (창 id, tty) 기록으로 했다: 이 맥에서 탭 목록을 읽어 보니 custom title 이 Code 가 제목 줄에 쓰는 글(예: 작업 요약)로 바뀌어 있었다. 제목은 Code 가 덮어써 이름표로 믿을 수 없다. relay 가 띄운 창만 기록하므로 "relay 가 이름표를 단 탭만 닫는다"는 그대로 지켜진다.
- 닫기의 `검토` 는 worktree 작업 파일 상태로 본다(계획은 메인 폴더): Code 가 검토로 바꾸는 곳이 worktree 이고, 메인 폴더는 병합 전까지 `대기` 로 남아 메인 폴더만 보면 검토 닫기가 일어나지 않는다. `완료` 는 둘 중 어느 쪽이든.
- `검토` 라도 worktree 다음 지시에 `[ ]` 가 남아 있으면 닫지 않는다: 막 넘긴 지시를 사람이 아직 입력하지 않은 창을 닫지 않게.
- 셸만 남은 탭도 그 창에 탭이 하나이고 그 tty 프로세스의 작업 폴더가 worktree 일 때만 닫는다: Terminal 이 다시 켜져 창 id · tty 가 다른 창에 다시 쓰인 경우를 막는 추가 확인.
- 지시 4번의 다른 프로젝트 이름 두 개를 "다른 프로젝트 창" 으로 바꿔 커밋함: pre-commit 이름 검사가 그 줄을 막았고, 훅 안내가 일반 표현으로 바꾸라고 함. 뜻은 같음.
