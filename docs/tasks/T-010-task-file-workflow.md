# T-010 작업 파일 흐름 — 틀 보강 · Stop 훅 확장 · 이름 검사 · push/PR 사람 승인

- 받는 곳: Claude Code
- 상태: 진행 — T-007(PR 7) 병합 확인(2026-12-16), **T-006보다 먼저**
- 가지: feature/T-010-task-file-workflow → Draft PR → reviewer 에이전트 → Ready → 사람 병합(T-009 흐름)
- 만든 곳: Claude 앱(기획) · 2026-12-16 — 사람 요청 "이 프로젝트에도 relay, 복붙 없이"
- 관련: T-001(Stop 훅 · 작업 틀), T-009(리뷰 흐름), 다음 T-006

## 결정(사람, 2026-12-16)
- (2026-12-16 바뀜) **자동 창 띄우기를 넣는다**: launchd가 상태 `대기`인 작업 파일을 집어 Claude Code 창을 띄우고 "T-0NN 해"를 넘긴다. 단 push · PR 만들기는 계속 사람 승인. 최소 구성으로 새로 만들고, 다른 프로젝트의 relay 코드를 가져오지 않는다(메일 · judge 창 · 여러 작업 폴더 없음).
- Code는 작업 파일의 **상태 · AI 보고 칸**만 고친다(채팅 보고 대신). Claude 앱 스레드는 맥 폴더 연결로 작업 파일을 읽고 쓴다(계획 · 결과 확인만, 코드는 Code 창).
- 작업 파일 위치는 저장소 안 `docs/tasks/`(작업 과정이 공개 증거). 커밋 전 **gitleaks + 이름 검사 0건**이어야 커밋.
- 작업 파일에는 결과 · 판단 근거만. 로그 원문 · 화면 붙여넣기 · 토큰 수치는 넣지 않는다.
- 새 훅을 만들지 않고 T-001의 Stop 훅(`require_verification.py`)을 **넓힌다**(같은 일을 하는 훅 둘 금지).
- push · PR 만들기 · Ready 전환 · 병합은 **사람 승인**. 자동화는 "보고가 작업 파일에 넘어오는 것"까지만.
- push 전 `gh auth status`로 활성 계정이 `aceben81`인지 확인(맥에 GitHub 계정이 둘).

## 먼저 찾은 것(앱, 2026-12-16 로컬 확인)
- 있음: `.claude/hooks/require_verification.py`(Stop: 파일을 바꾼 세션에서 마지막 응답에 `검증:` 줄이 없으면 한 번 막음, `stop_hook_active`면 통과), `guard_secrets.py`, `reviewer_bash_guard.py`, `.claude/agents/reviewer.md`, `docs/tasks/_TEMPLATE.md`(상태: 대기 · 진행 · 검토 · 완료, AI 보고 칸 있음), `scripts/check.sh`(ruff · pytest · gitleaks), `.githooks/pre-push`, `tests/test_claude_hooks.py`.
- 없음: 이름 검사, pre-commit 훅, "할 일" 칸, `gh auth status` 확인 줄, push · PR에 대한 승인 설정.
- T-007(PR 7)은 `.claude/` 를 건드리지 않음 → 충돌 없음. T-006은 아직 시작 전(저장소에 작업 파일 없음).

## 지시(앱) — 계획 먼저 보고 → 사람 승인 뒤 구현
1. **작업 틀** `docs/tasks/_TEMPLATE.md`:
   - "## 할 일" 칸(체크 목록, 앱이 씀) 추가. Code는 끝난 항목에 체크만.
   - 상태 줄 규칙 주석: Code가 시작하면 `진행`, PR을 Ready로 올릴 준비가 되면 `검토`, 병합 뒤 사람이 `완료`.
   - "## AI 보고" 주석에 "결과 · 판단 근거만, 로그 원문 · 화면 붙여넣기 · 토큰 수치 금지".
   - 완료 기준 기본 줄에 "push 전 `gh auth status` 활성 계정 = aceben81 확인(AI 보고에 한 줄)".
   - `docs/tasks/README.md` 에 흐름 세 줄 추가: 사람이 "T-0NN 해" → Code가 작업 파일 상태 · 보고 칸 갱신 → 앱이 작업 파일 · PR · CI를 읽고 확인.
2. **Stop 훅 확장** `require_verification.py`(새 파일 만들지 않음):
   - 현재 가지 이름 `feature/T-NNN-*` → `docs/tasks/T-NNN-*.md` 를 찾는다. 못 찾으면 기존 동작만.
   - 이번 세션에서 파일을 바꿨는데 그 작업 파일의 "## AI 보고" 칸이 비어 있으면(주석 · 빈 줄만) 막는다. 상태가 아직 `대기`여도 막는다.
   - 기존 `검증:` 조건과 이유를 합쳐 **한 번에** 보여 준다. `stop_hook_active`면 통과(무한 반복 방지 그대로).
   - 시험 추가(`tests/test_claude_hooks.py`): 보고 칸 빔 → 막음 / 보고 칸 있음 + 검증 있음 → 통과 / 상태 대기 → 막음 / 작업 파일 없는 가지 → 기존 동작 / 파일 변경 없음 → 통과 / 두 번째 Stop → 통과 / 두 이유가 함께 나옴.
3. **이름 검사** `scripts/check_names.sh` (결정(사람, 2026-12-16 이름 검사) 그대로):
   - 목록: `~/.config/commerce-ops/names.txt`(환경변수 `NAME_DENYLIST`로 바꿀 수 있음). 저장소 · CI에 두지 않는다. 한 줄에 하나, `#` 주석, 대소문자 무시, 부분 일치(`grep -i -F -f`).
   - **목록 내용을 작업 파일 · 코드 · 시험 · 로그에 적지 않는다.** 시험은 임시 목록(가짜 단어)으로만.
   - 출력은 **건수와 파일:줄만**. 걸린 단어는 어디에도 출력하지 않는다(`grep -n -o` 금지, 줄 내용 출력 금지).
   - 목록 파일 권한이 600보다 넓으면 경고 한 줄(`chmod 600` 안내).
   - 모드 두 개: 기본 = 작업 폴더(git이 추적 · 추적 예정인 파일), `--history` = `git log -p --all` 전체 + 커밋 메시지 · 작성자. `--history`는 공개 전 한 번 돌려 0건이어야 한다(T-006 완료 기준에 넣음).
   - **맥에서만** 돈다. CI(GitHub Actions)에서는 부르지 않는다(`CI` 환경변수가 있으면 `SKIP names — CI에서는 돌리지 않음`). 걸린 단어가 공개 CI 로그에 찍히는 것을 막기 위해.
   - 목록 파일이 없으면 `SKIP names — 목록 없음` 한 줄.
   - 시험: 걸림 · 안 걸림 · 목록 없음 SKIP · CI SKIP · 출력에 단어가 안 나옴 · `--history`가 지운 줄도 잡음.
4. **pre-commit 훅** `.githooks/pre-commit`: 스테이징된 내용에 gitleaks(스테이징 검사 옵션은 공식 문서 확인) + 이름 검사(스테이징된 diff 기준, 같은 출력 규칙). 하나라도 걸리면 커밋 막음. `setup-dev.sh`가 이미 hooksPath를 설정하므로 파일만 추가.
4-1. **지금 걸리는 것 정리**(앱이 2026-12-16 초안 목록으로 미리 센 결과, 단어는 적지 않음): 추적 파일 `docs/ai-review-log.md` 1줄(맨 아래 "작성자 직접 검토 사례" TODO 주석)이 목록 단어를 포함 → 이 PR에서 그 줄을 일반 표현으로 바꾼다. 이력에는 첫 커밋 묶음 중 `8c5da82`에 같은 줄이 남아 있음 → 처리는 아래 "사람이 정할 것".
5. **push · PR 승인**: `.claude/settings.json` permissions에 `git push`, `gh pr create`, `gh pr ready`, `gh pr merge`를 사람 승인 대상(ask)으로. 기존 force push 거부는 그대로. 설정 문법은 공식 문서 확인 후 "AI가 정한 것"에 한 줄. `.githooks/pre-push`에 `gh auth status` 활성 계정 확인(aceben81이 아니면 막음, gh 없으면 경고만).
5-1. **자동 실행(최소)** — 계획 보고 때 구성 · 파일 이름 확정:
   - `scripts/relay.py`(표준 라이브러리만): 메인 작업 폴더의 `docs/tasks/T-*.md` 중 상태 `대기`인 것을 번호순으로 **한 개만** 집는다. 상태가 `진행`인 작업이 하나라도 있거나 잠금 파일이 있으면 아무것도 하지 않는다(한 번에 한 작업).
   - 집은 작업: 잠금 파일(`~/.local/state/commerce-ops/T-NNN.lock`, 저장소 밖) → `git worktree add`로 origin/main 기준 새 폴더(저장소 밖, 예: `~/codes/commerce-ops-wt/T-NNN`)와 `feature/T-NNN-*` 가지 → 작업 파일을 그 폴더로 복사 → 터미널 창(`osascript`)에서 그 폴더로 들어가 `claude "T-NNN 해"` 실행. 상태를 `진행`으로 바꾸는 것은 Code가 한다.
   - 권한 모드는 **기본(default)**. auto · 승인 건너뛰기 모드로 띄우지 않는다. push · `gh pr create` · `gh pr ready` · `gh pr merge` 는 5번의 승인 설정으로 사람이 창에서 승인.
   - 끄는 방법 두 가지: `~/.config/commerce-ops/relay.off` 파일이 있으면 아무것도 안 함 / `launchctl bootout`. README에 둘 다.
   - launchd 설정은 예시 파일만 저장소에(`deploy/mac/*.plist.example`, 사용자 경로는 자리표시). 실제 설치는 사람이 한 줄 명령으로. 5분 간격.
   - 로그는 `~/Library/Logs/commerce-ops-relay.log`에 "언제 · 어떤 T를 집었나 · 건너뛴 이유"만. 작업 내용 · 비밀값 없음.
   - **다른 프로젝트와 완전히 분리**: launchd 라벨은 `com.commerce-ops.relay` 하나(다른 relay 라벨 · plist 재사용 금지). 로그 · 잠금 · worktree 경로는 모두 `commerce-ops` 이름이 들어간 이 프로젝트 전용 위치(위 경로). 읽는 작업 파일은 이 저장소의 `docs/tasks/`만(실행 간격 5분, WatchPaths를 쓴다면 이 저장소 `docs/tasks`만). 다른 프로젝트의 작업 파일 · 로그 · 잠금 · 창은 읽거나 닫거나 고치지 않는다. 띄우는 창은 이 저장소 worktree에서만 연다.
   - 끝난 작업의 worktree · 잠금 정리는 사람이 병합 뒤 `scripts/relay.py --cleanup T-NNN`으로(자동 삭제 없음).
   - 시험(창을 띄우는 부분은 가짜로 바꿔서): 대기 한 개 집음 · 진행 중이면 안 집음 · 잠금 있으면 안 집음 · off 파일 · 번호순 · 상태 줄 읽기(주석 · 공백) · 창 띄우기 명령에 위험 모드 옵션이 없음.
6. CLAUDE.md "작업 방식"에 두 줄(문구는 계획 보고 때 사람 확인): 작업 파일 상태 · AI 보고 칸 갱신 의무 / 작업 파일에 로그 원문 · 화면 · 토큰 수치 금지.
7. README "AI 작업 방식"에 한 줄: 작업 파일 흐름(앱 계획 → Code 구현 · 보고 → reviewer → 사람 병합).

## 완료 기준(앱)
- CHECK_PASS · CI 초록 · 훅 시험 통과 · reviewer 코멘트 · 사람 리뷰 뒤 병합
- 이 PR에서 새 흐름을 실제로 한 번 씀: 상태 `진행` → `검토`, AI 보고 칸 채움, push 전 `gh auth status` 한 줄
- 병합 뒤 동작 확인(사람이 launchd 설치 후, 가짜 작업 파일 T-999 상태 대기로). 결과는 AI 보고가 아니라 사람 검토 칸에 한 줄씩:
  1. 5분 안에 터미널 창이 하나 뜨고, 저장소 밖 worktree와 `feature/T-999-*` 가지가 생긴다
  2. 다음 주기에 창이 또 뜨지 않는다(한 번에 한 작업)
  3. Code가 상태를 `진행`으로 바꾼다
  4. AI 보고가 빈 채로 끝내려 하면 Stop 훅이 한 번 막고, 두 번째는 통과한다
  5. `git push` 시도 때 승인 창이 뜬다(거부로 답함)
  6. 이름 검사 결과가 건수와 파일:줄만 보인다
  7. `relay.off` 파일을 두면 다음 주기에 아무것도 띄우지 않는다
  8. `scripts/relay.py --cleanup T-999` 로 정리하고 T-999 파일을 지운다
  9. 분리 확인: `launchctl list | grep commerce-ops` 에 이 작업 하나만 보이고, 다른 프로젝트 relay의 plist · 로그 파일 수정 시각이 이 확인 전후로 바뀌지 않는다

## 결정(사람, 2026-12-16 이름 검사)
- 목록 위치 `~/.config/commerce-ops/names.txt`, `chmod 600`, 저장소 · CI에 절대 올리지 않음. 내용은 사람이 관리(작업 파일에 옮겨 적지 않음).
- 이름 검사는 맥에서만. 결과는 건수와 파일:줄만, 단어는 출력하지 않음.
- 공개 전 git 이력 전체 검사 0건(예전에 넣었다 지운 것도 이력에 남음).

## 결정(사람, 2026-12-16)
- 저장소 주인 계정 이름은 이름 목록에서 뺀다(목록 파일은 사람이 직접 고침).
- 이력의 `8c5da82` 한 줄은 T-011(이력 고치기)에서 처리: T-006 직전, 강제 push 전에 사람이 다시 승인. 이 작업(T-010)은 현재 파일만 고친다(4-1번).
- 자동 실행이 실제로 동작하는지 확인을 완료 기준에 넣는다(위 1~9).
- 자동 실행은 다른 프로젝트(별도 relay들)와 라벨 · 로그 · 잠금 · 폴더를 공유하지 않는다.

## 사람이 정할 것
- [ ] CLAUDE.md에 더할 두 줄 문구

## AI 보고
- 2026-12-16 시작: main 받아 `feature/T-010-task-file-workflow` 가지, 작업 파일 첫 커밋 `10381bd`. 계획 보고 → 사람 승인(1번은 사람 지시로 바꿈) 뒤 구현.
- 상태 정리 `ecd3c84`: 병합된 T-001~T-004 · T-007 · T-009 → `완료`. T-006 · T-008 은 저장소 어느 가지에도 작업 파일이 없어 바꿀 것 없음(앱이 만들 때 `보류 — T-011 뒤` / `보류 — 선택 작업` 으로).
- 1 작업 틀 `2d1ee4c` · 작업 README `2b27b9d`: 할 일 칸 · 상태 규칙(`보류` 추가) · AI 보고 금지 항목 · `gh auth status` 완료 기준 · 흐름 세 줄 · relay 설치/끄기/정리.
- 2 Stop 훅 `c194e31`: `cwd` 의 `feature/T-NNN-*` 가지 → 작업 파일의 빈 AI 보고 · `대기` 상태를 `검증:` 조건과 합쳐 한 번에 막음. 시험 7가지(경우별 매개변수 포함 10개) — 고치기 전 훅으로 막아야 하는 4개 실패 확인.
- 3·4 이름 검사 · pre-commit `11b7767`: `scripts/check_names.sh`(기본 · `--staged` · `--history`), 출력은 파일:줄 · 건수만(경로에 이름이 있으면 경로도 가림), CI · 목록 없음 SKIP, 권한 경고. `check.sh` 에 names 단계. 시험 11개는 가짜 단어만. 이 PR의 커밋부터 pre-commit 이 실제로 돌아 매번 `names: 0건`.
- 4-1 `fe4dc9e`: `docs/ai-review-log.md` 끝 TODO 한 줄을 일반 표현으로 → 작업 폴더 `names: 0건`. `--history` 는 2건: `8c5da82`(넣은 줄)와 `fe4dc9e`(이번에 지운 줄이 diff 에 남음) — 둘 다 같은 줄, T-011 에서 처리.
- 5 승인 `8238b66`: `permissions.ask` 에 `git push` · `gh pr create` · `gh pr ready` · `gh pr merge`, force 거부 유지. pre-push 가 gh 활성 계정이 aceben81 이 아니면 막음(gh 없으면 경고). 시험 5개.
- 5-1 relay `52faacf`: `scripts/relay.py` · `deploy/mac/com.commerce-ops.relay.plist.example`. 시험 19개(창 띄우기는 가짜, git 은 임시 origin 으로 실제). 시스템 python 3.9 에서도 동작 확인.
- 6·7 `7918717`: CLAUDE.md 두 줄(승인 문구 그대로) · README 한 줄.
- push 전 `gh auth status` 활성 계정: aceben81.
- AI 리뷰 1차(PR #8, 커밋 `801ba31`): 🔴 0 · 🟡 3, 판정 "수정 필요" — 셋 다 코드 수정이 아니라 사람 확인 · 결정이라 이 PR에서 고친 것 없음.
  - 🟡1 다른 작업 파일 상태 변경: 사람이 계획 승인 때(2026-12-16) 직접 지시한 범위(병합된 T-001~T-004 · T-007 · T-009 → 완료). 결정(사람) 칸에 옮길지는 사람이.
  - 🟡2 "사람이 정할 것"의 CLAUDE.md 문구: 사람이 승인 때 "제안한 문구 그대로"라고 답함. 체크는 사람 칸이라 Code가 하지 않음.
  - 🟡3 4-1에서 지운 줄의 diff가 PR #8 화면 · `fe4dc9e` 에 남음. 이력을 고쳐도 GitHub PR 참조에는 남을 수 있음(확인 안 함) → T-011 범위에 넣을지 사람이.
- 남은 것: 위 🟡 세 가지 사람 결정 뒤 다시 reviewer 리뷰 → "문제 없음"이면 상태 `검토` · Ready(사람 승인). 병합 뒤 launchd 설치와 동작 확인 1~9 는 사람이(사람 검토 칸).
- 검증: scripts/check.sh → CHECK_PASS

## 사람 검토
<!-- PR에서 본 것 · 고친 것(있으면 review: 커밋) -->


## AI가 정한 것
- 승인 설정은 `permissions.ask`, 규칙 `Bash(<명령>:*)`. 공식 문서(code.claude.com/docs/en/permissions): 순서는 deny → ask → allow, ask · deny 규칙은 복합 명령의 하위 명령 하나만 맞아도 적용. 한계: `git -C <dir> push` 처럼 앞에 옵션이 붙으면 이 접두어와 안 맞는다 — pre-push 계정 확인이 한 겹 더.
- Stop 훅은 훅 입력의 `cwd` 로만 저장소를 찾는다(없으면 작업 파일 검사 안 함). 테스트 실행 폴더의 가지가 기존 시험 결과를 바꾸지 않게.
- relay 는 상태 칸이 정확히 `대기`(뒤에 설명 없음)일 때만 집는다 — `대기 — 조건` 은 안 집음(조건부는 `보류 — 이유`). 진행 여부는 첫 단어로 본다.
- relay worktree 위치는 `<저장소 부모>/commerce-ops-wt/T-NNN`(이 맥에서는 `~/Documents/codes/commerce-ops-wt/T-NNN`).
- relay 는 집을 것이 없거나 `relay.off` 일 때 로그를 남기지 않는다(5분마다 로그가 쌓이지 않게). git · 창 띄우기가 실패하면 잠금을 남겨 되풀이하지 않는다.
- `--cleanup` 은 메인 폴더 작업 파일이 아직 `대기` 면 거절한다(잠금을 지우면 다음 주기에 또 집으므로). 가지는 지우지 않는다.
- 이름 검사는 경로에 이름이 들어 있으면 경로도 `(이름이 걸린 경로)` 로 가린다. `--history` 는 diff 의 추가 · 삭제 줄 둘 다, 커밋 메시지 · 작성자 · 커미터도 본다.
- `check.sh` 에 이름 검사(기본 모드) 단계를 넣었다(CI 에서는 스스로 SKIP).
- pre-push 의 계정 확인은 gh 활성 계정만 본다. git 자격 증명(키체인)이 다른 계정이면 잡지 못한다(훅 주석에 적음).

