# 작업 파일

- 지시는 Claude 앱에서 기획해 `docs/tasks/T-NNN-*.md`(틀: [_TEMPLATE.md](_TEMPLATE.md))로 만든다.
- 구현은 Claude Code가 `feature/T-NNN-*` 가지에서 계획 먼저 보고 → 승인 뒤 구현 → PR로 올린다.
- 검토 · 병합은 사람이 PR에서 한다(고친 것은 `review:` 커밋, Co-Authored-By 없이).

## 흐름

1. 사람이 Claude Code 창에 "T-NNN 해"(또는 relay가 상태 `대기`인 작업으로 창을 띄움).
2. Code가 작업 파일의 상태(`진행` → `검토`)와 "## AI 보고" 칸을 갱신한다(채팅 보고 대신 작업 파일에).
3. 앱이 작업 파일 · PR · CI를 읽고 확인한다. 병합은 사람이 승인한다(설정 ask). push · Draft PR 만들기 · Ready 는 ask 목록에서 뺐다(allow 도 아니라 실제로 묻는지는 권한 모드에 따름). Ready 는 reviewer 판정이 "문제 없음"일 때만. main 으로 직접 push 는 설정 deny와 .githooks/pre-push 가 막는다. `git push --no-verify ...` 도 설정 deny 가 막지만 다른 모양(예: `git push -u origin main --no-verify`)은 못 막으므로, 저장소 공개 뒤 GitHub main 가지 보호는 사람이 켠다.
4. 이어서 할 일이 있으면 앱이 작업 파일에 "## 다음 지시"(`- [ ]` 목록)를 쓰고 상태를 `대기`로 돌린다 → Code가 "T-NNN 다음 지시 해"로
   상태 `진행` → 항목을 차례로 하고 `[x]` → AI 보고 → 상태 `검토`(사람 결정이 필요하면 `보류 — 이유`). `[ ]`가 남으면 Stop 훅이 막는다.
- 쓰는 순서(경합 막기): 앱은 상태가 `대기` · `검토` · `보류`일 때만 "## 다음 지시"를 쓴다(`진행` 중에는 쓰지 않음).
  Code는 작업 파일을 커밋하기 전 `git diff` 로 자기가 바꾼 줄만 들어가는지 확인하고, 앱이 쓴 변경은 따로 커밋한다.

## 자동 실행(relay, 맥 전용)

- [scripts/relay.py](../../scripts/relay.py)가 5분마다 이 폴더에서 상태가 정확히 `대기`인 작업 하나를 번호순으로 집는다.
  `진행` 작업이나 잠금(`~/.local/state/commerce-ops/*.lock`)이 있으면 아무것도 하지 않는다(한 번에 한 작업).
- 집으면: 잠금 → `origin/main` 기준 worktree(`<저장소 부모>/commerce-ops-wt/T-NNN`) · `feature/T-NNN-*` 가지 →
  작업 파일 복사 → Terminal 창에서 `claude "T-NNN 해"`(권한 모드 기본, 승인 건너뛰기 없음).
- 로그: `~/Library/Logs/commerce-ops-relay.log`(언제 · 어떤 T · 건너뛴 이유만).
- 설치(사람, 한 번): [deploy/mac/com.commerce-ops.relay.plist.example](../../deploy/mac/com.commerce-ops.relay.plist.example)의
  `__REPO__` · `__HOME__` 을 저장소 · 홈 폴더 절대 경로로 바꿔 `~/Library/LaunchAgents/com.commerce-ops.relay.plist` 로 저장한 뒤
  `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.commerce-ops.relay.plist`.
  - 저장소는 `~/Documents` · `~/Desktop` · `~/Downloads` 같은 macOS 보호 폴더 밖에 둔다. 안에 두면 launchd 의 python3 가 `relay.py` 를 못 읽는다.
  - plist 의 `EnvironmentVariables` → `PATH` 에 gh · claude 위치가 있어야 한다. git 자격 증명이 `gh auth git-credential` 이라 gh 가 없으면
    `git fetch` 가 실패한다. 예시 값은 Apple 실리콘 Homebrew(`/opt/homebrew/bin`) · `~/.local/bin`(claude) 기준이고, Intel 맥이면 `/usr/local/bin` 으로 바꾼다.
  - 첫 실행 때 뜨는 macOS 자동화(Terminal 제어) 권한 창을 허용해야 한다. 거부하면 창이 열리지 않는다
    (시스템 설정 → 개인정보 보호 및 보안 → 자동화에서 다시 켬).
- 끄기 두 가지: `touch ~/.config/commerce-ops/relay.off`(다음 주기부터 아무것도 안 함) /
  `launchctl bootout gui/$(id -u)/com.commerce-ops.relay`.
- 정리(사람, 병합 뒤): 메인 폴더에서 추적 안 된 그 작업 파일을 치우고 `git pull` → `scripts/relay.py --cleanup T-NNN`.
  worktree(강제 아님, 커밋 안 한 변경이 있으면 멈춤) · 잠금만 지우고 가지는 남긴다.
  메인 폴더의 작업 파일이 아직 `대기`면 거절한다(잠금을 지우면 다음 주기에 또 집으므로).
- 조건이 있는 작업은 `대기 — 조건` 이 아니라 `보류 — 이유` 로 둔다. relay 는 상태 칸이 정확히 `대기`(뒤에 설명 없음)인 것만 집는다.
- 이어 받기: 그 작업의 잠금 · worktree가 있고, 메인 폴더 작업 파일이 정확히 `대기`이며 "## 다음 지시"에 아직 넘기지 않은 `[ ]` 항목이 있으면
  새 가지 · worktree 없이 그 칸만 worktree 작업 파일에 옮긴다(worktree 쪽이 기준: AI 보고 등 다른 칸과 이미 `[x]`인 항목은 그대로).
  worktree 작업 파일이 `진행`이면 넘기지 않고, 넘긴 지시는 잠금 파일에 해시로 적어 두 번 넘기지 않는다.
- 같은 작업은 같은 창(T-013): relay가 띄운 창의 (창 id, tty)를 잠금 파일 `tab=` 줄에 이름표로 적는다
  (Terminal 탭 제목은 Code가 바꾸므로 이름표로 쓰지 않는다). 이어 받을 때
  - 이름표 탭에서 Code가 돌면: 그 탭을 앞으로 가져오고 맥 알림만. 글자는 넣지 않으니 그 창에 "T-NNN 다음 지시 해"를 입력한다.
  - 이름표 탭에 셸만 남았으면: 그 탭에서 `claude "T-NNN 다음 지시 해"`를 다시 실행(새 창 아님).
  - 이름표 없는 창에서 그 worktree의 Code가 돌면: 알림만. Code가 어디에도 없으면 새 창(이름표 기록).
  - 그 worktree의 Code가 둘 이상이면: 띄우지 않고 로그 + 알림. 같은 지시로 3번까지만 되풀이한다.
  - Code 찾기는 실행 파일 경로 · 인자로 한다(네이티브 `claude` · `.../claude/versions/<버전>` · npm `node .../claude`). `.app` 안의 데스크톱 앱은 세지 않는다.
- 끝난 창 닫기(T-013, 매 주기, `relay.off`면 안 함): 이름표 기록과 창 id · tty가 맞는 창만 본다. 다른 창은 건드리지 않는다.
  - 작업 파일 상태가 `완료`(메인 폴더 또는 worktree), 또는 worktree 쪽이 `검토`이고 남은 `[ ]` 다음 지시가 없으며
    그 탭이 `RELAY_IDLE_CLOSE_MIN`분(기본 30, plist `EnvironmentVariables`에서 바꿈)을 넘게 입출력이 없을 때.
  - Code가 아직 돌면 죽이지 않고 알림 한 번("/exit 하면 relay가 창을 닫음"). 사람이 `/exit` 하면 다음 주기에 닫는다.
  - 셸만 남은 탭은 그 창에 탭이 하나뿐이고 셸 작업 폴더가 그 worktree일 때만 창을 닫는다. 닫으면 로그 한 줄.
- 다른 프로젝트의 relay와 라벨 · 로그 · 잠금 · 폴더를 공유하지 않는다.
