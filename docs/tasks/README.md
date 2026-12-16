# 작업 파일

- 지시는 Claude 앱에서 기획해 `docs/tasks/T-NNN-*.md`(틀: [_TEMPLATE.md](_TEMPLATE.md))로 만든다.
- 구현은 Claude Code가 `feature/T-NNN-*` 가지에서 계획 먼저 보고 → 승인 뒤 구현 → PR로 올린다.
- 검토 · 병합은 사람이 PR에서 한다(고친 것은 `review:` 커밋, Co-Authored-By 없이).

## 흐름

1. 사람이 Claude Code 창에 "T-NNN 해"(또는 relay가 상태 `대기`인 작업으로 창을 띄움).
2. Code가 작업 파일의 상태(`진행` → `검토`)와 "## AI 보고" 칸을 갱신한다(채팅 보고 대신 작업 파일에).
3. 앱이 작업 파일 · PR · CI를 읽고 확인한다. push · PR 만들기 · Ready · 병합은 사람이 승인한다.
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
  그 worktree에서 Code가 돌고 있으면 새 창 없이 맥 알림만(창에 "T-NNN 다음 지시 해" 입력), 아니면 `claude "T-NNN 다음 지시 해"` 창을 띄운다.
  worktree 작업 파일이 `진행`이면 넘기지 않고, 넘긴 지시는 잠금 파일에 해시로 적어 두 번 넘기지 않는다.
- 다른 프로젝트의 relay와 라벨 · 로그 · 잠금 · 폴더를 공유하지 않는다.
