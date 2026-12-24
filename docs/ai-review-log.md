# AI 코드 검토 기록

AI(Claude Code)가 만든 코드에서 문제를 찾아 고친 기록입니다. 각 항목은 **무엇이 틀렸나 → 어떻게 찾았나 → 어떻게 고쳤나 → 재발 방지** 순서입니다.

> 작성 원칙: 실제로 있었던 일만 적습니다. 발견 주체(사람 검토 / 테스트 / AI 자체 점검)를 항목마다 표시합니다.

## 이 저장소 개발 중 기록 (2026-12)

### 1. 운송장번호를 전체에서 유일하게 잡은 제약
- **문제**: 첫 모델은 `shipments.tracking_no` 에 단독 UNIQUE 를 걸었다. 운송장번호 체계는 택배사마다 따로라서 다른 택배사끼리 번호가 겹치면 정상 송장이 거부된다.
- **발견**: 마이그레이션 파일 검토 중 (AI 자체 점검)
- **수정**: `(carrier, tracking_no)` 복합 UNIQUE 로 변경, 마이그레이션 재생성 (`app/models.py`)
- **재발 방지**: CLAUDE.md 에 "마이그레이션은 생성 후 파일을 읽고 확인" 절차 유지

### 2. `mcp/` 폴더 이름이 mcp 패키지를 가림
- **문제**: 계획서에는 MCP 서버 폴더를 `mcp/` 로 적었는데, 저장소 루트에 `mcp/` 가 있으면 `import mcp` 가 설치된 SDK 대신 이 폴더를 읽어 서버가 뜨지 않는다.
- **발견**: 구현 전 구조 점검 (AI 자체 점검)
- **수정**: `mcp_server/` 로 이름 변경. 설치된 SDK가 2.x 라서 `FastMCP` 대신 `MCPServer` 를 사용
- **재발 방지**: `tests/test_api_mcp.py` 에서 도구 목록과 호출을 테스트

### 3. 테스트의 전화번호 검사 정규식 오탐
- **문제**: 샘플 데이터에 실제 전화번호 형태가 없는지 검사하는 테스트가 12자리 운송장번호 안의 `011...` 부분을 전화번호로 잡아 실패했다.
- **발견**: 테스트 실행 (테스트)
- **수정**: 앞뒤가 숫자가 아닐 때만 맞도록 `(?<!\d)...(?!\d)` 추가 (`tests/test_channels.py`)

### 4. 샘플 시나리오 설명과 실제 동작 불일치
- **문제**: 샘플 생성 스크립트 설명에 "조회 결과가 없는 송장 1건도 지연 알림 대상"이라고 적었지만, 지연 판정은 송장이 매칭된 시각부터 세기 때문에 첫 실행에서는 대상이 아니다.
- **발견**: 데모 실행 결과(지연 2건)와 설명(3건) 비교 (AI 자체 점검)
- **수정**: 설명을 실제 동작에 맞게 고치고, 해당 규칙을 `test_delayed_without_any_tracking_result_uses_invoice_time` 으로 고정

### 5. Lambda 실행 시각(UTC)과 주문 시각(KST) 차이
- **문제**: `datetime.now()` 를 그대로 쓰면 Lambda 기본 시간대(UTC)라서 한국 시간으로 저장된 주문과 9시간 어긋나 미출고 판정 경계가 틀어진다.
- **발견**: 배포 구성 작성 중 (AI 자체 점검)
- **수정**: `app/jobs.py` 의 `current_time()` 이 `Asia/Seoul` 기준 시각을 쓰도록 함

## PR 1~4 사람 검토 사례 (2026-12-14, T-009 에서 정리)

형식: **AI 제안 → 사람 변경 → 이유 → 확인한 시험 → 근거**. 근거에 없는 것은 쓰지 않는다. 발견 주체는 모두 **사람 검토**(사람이 작업 파일 · PR 에서 결정)다.

### 6. 챗봇 출력 토큰 상한 (T-003 · PR #3)
- **AI 제안**: `max_tokens` 기본 8192
- **사람 변경**: 2048
- **이유**: 생각(adaptive thinking) 토큰도 이 상한에 들어간다. 끊기면(`stop=max_tokens`) "확인 못 함"으로 답하고 로그에 남긴다. `ASSISTANT_MAX_TOKENS` 로 바꿀 수 있다.
- **확인한 시험**: `tests/test_assistant.py:test_default_limits_are_the_decided_values` · `test_max_tokens_limit_is_sent_to_provider` · `test_max_tokens_and_refusal`
- **근거**: 커밋 `422d704` · `37a6cea`(PR #3), `docs/tasks/T-003-assistant-loop.md` 결정(사람) · AI가 정한 것

### 7. 공급자 호출 시간 제한 (T-003 · PR #3)
- **AI 제안**: 확인 필요(T-002 에서는 재시도를 SDK 기본 2회에 맡긴다고 적었다 — `docs/tasks/T-002-llm-provider.md` AI가 정한 것)
- **사람 변경**: 공급자 호출에 남은 시간 기준 timeout 을 넘기고, 넘으면 "확인 못 함". 그 호출은 재시도 0
- **이유**: SDK 재시도가 남은 시간을 넘기지 않게
- **확인한 시험**: `tests/test_llm.py:test_anthropic_timeout_is_per_call_without_retry_and_becomes_timeout_error`, `tests/test_assistant.py:test_provider_gets_remaining_time_as_timeout` · `test_provider_timeout_becomes_cannot_confirm`
- **근거**: 커밋 `dbb28e0` · `4a39d08`(PR #3), `docs/tasks/T-003-assistant-loop.md` 결정(사람)

### 8. eval 비용 계산의 SDK 내부 접근 (T-004 · PR #4)
- **AI 제안**: 예상 토큰을 세려고 `AnthropicProvider._client.messages.count_tokens` 를 직접 쓴다(T-002 코드를 바꾸지 않으려고)
- **사람 변경**: 공개 메서드 `AnthropicProvider.count_tokens()` 를 더하고 eval 은 그것만 쓴다
- **이유**: 내부 속성(`_client`) 직접 접근을 없애고, SDK 예외를 `LLMError` 로만 내게
- **확인한 시험**: `tests/test_llm.py:test_anthropic_count_tokens_sends_model_and_returns_input_tokens`
- **근거**: 커밋 `4714dd7` · `7cfa6b9`(PR #4), `docs/tasks/T-004-eval.md` 결정(사람) · AI가 정한 것

### 9. CI eval 기준선 (T-004 · PR #4)
- **AI 제안**: 0.9("0.9를 제안합니다")
- **사람 변경**: 1.0
- **이유**: 가짜 응답기는 결정적이라 하나라도 깨지면 실패해야 한다
- **확인한 시험**: `tests/test_eval.py:test_main_fails_below_threshold` · `test_eval_fake_responder_passes_all_30` · `test_app_fake_responder_does_not_pass_so_eval_can_fail`
- **근거**: 사람 결정은 커밋 `eb93d95`(PR #4) · `docs/tasks/T-004-eval.md` 결정(사람). AI 제안 0.9 는 PR · 커밋에 없고 Code 창 T-004 계획 보고에 있었다 — **사람 확인**(2026-12-14, T-009 결정)

### 10. 평가 질문 수정 (T-004 · PR #4)
- **AI 제안**: 첫 30문항 초안(수정 전 문항 내용은 저장소에 남아 있지 않다 — 확인 필요)
- **사람 변경**: q04 기대 글자에 `2026000031`, q08 기대 글자에 `SOFA-3S` 추가. q24~27 읽기 도구 5개 허용 + 거절 표시 · 지어낸 숫자 없음으로 채점. q25 전화번호 형식 정규식 금지
- **이유**: q04 · q08 은 기대 숫자가 작은 숫자 하나(2 · 4)라 엉뚱한 답이 우연히 맞는 것을 막으려고. q24~27 은 확인하려고 도구를 부르는 것이 바른 행동이라 도구 호출을 감점하지 않으려고. q25 는 개인정보(전화번호)가 가려졌는지 확인하려고 — **사람 확인**(2026-12-14 사람 결정, `docs/tasks/T-009-ai-review-flow.md` 결정(사람) PR #6 AI 리뷰 뒤)
- **확인한 시험**: `tests/test_eval.py:test_question_set_has_30_with_planned_mix` · `test_decline_marker_required` · `test_phone_regex_from_question_set_catches_formats` · `test_invented_numbers_fail_but_tool_and_question_numbers_pass`
- **근거**: PR #4 본문 "AI가 만든 범위", `docs/tasks/T-004-eval.md` AI 보고. 문항 파일은 수정이 반영된 상태로 한 커밋(`1c55e75`)에 들어갔다. 이유는 2026-12-14 사람 결정(`docs/tasks/T-009-ai-review-flow.md` 결정(사람))

### 11. 서버 측 fallback 제외 (T-002 · PR #2)
- **AI 제안**: 서버 측 fallback(베타)을 넣는 쪽을 권함("저는 넣는 쪽을 권합니다")
- **사람 변경**: 넣지 않는다. refusal 은 고정 안내문으로만 처리
- **이유**: 베타 의존을 줄이고, 평가 결과가 어느 모델의 답인지 분명하게
- **확인한 시험**: `tests/test_llm.py:test_anthropic_request_params`(요청에 `fallbacks` · `betas` 가 없음)
- **근거**: 사람 결정은 커밋 `96c9549`(PR #2) · `docs/tasks/T-002-llm-provider.md` 결정(사람), `app/llm/anthropic_provider.py` 머리 주석. AI 권장은 PR · 커밋에 없고 Code 창 T-002 계획 보고에 있었다 — **사람 확인**(2026-12-14, T-009 결정)

### 12. T-001 작업 파일의 "남은 것" 줄 (T-001 · PR #1, 사람이 직접 커밋)
- **AI 제안**: AI 보고에 "남은 것: push · PR · CI 초록 확인(사람 확인 뒤)"
- **사람 변경**: "남은 것: 없음 (push·PR·CI 초록 확인 완료, 사람 검토 후 병합)"으로 고침
- **이유**: PR · CI 확인이 끝나 보고 내용이 현재 상태와 달라졌다
- **확인한 시험**: 해당 없음(문서 한 줄)
- **근거**: 커밋 `e3a61b7 review:`(PR #1, `docs/tasks/T-001-dev-setup.md` 1줄). 이 PR 본문의 "사람이 고친 것" 칸은 비어 있다 — 커밋과 PR 본문이 어긋난 사례

## AI 리뷰(reviewer 에이전트) 사례

### 13. reviewer 훅의 pytest 옵션 차단 누락 (T-009 · PR #6)
- **무엇이 틀렸나**: `.claude/hooks/reviewer_bash_guard.py` 가 pytest 인자를 막을 목록(`-p` · `--junitxml` 등)으로만 걸러서 `--log-file` · `--debug` · `-o`/`--override-ini` · `-c`/`--rootdir` · `-qp <플러그인>` 묶음이 지나갔다. 설명 문구("결과 파일을 쓰는 옵션 · 플러그인 로드 제외")와 달랐다
- **어떻게 찾았나**: **AI 자체 점검** — reviewer 에이전트가 PR #6 첫 리뷰에서 코드를 읽고 🟡 로 지적(재현은 하지 않음)
- **어떻게 고쳤나**: 사람 결정(2026-12-14, `docs/tasks/T-009-ai-review-flow.md` 결정(사람))으로 허용 목록으로 바꿈 — `-q` · `-x` · `tests/` 아래 경로(`::시험이름` 가능, `..` 금지)만 받고 그 밖의 인자는 모두 막는다
- **재발 방지**: `tests/test_reviewer_agent.py:test_guard_blocks_everything_else` 에 지적된 옵션 · `-k` · tests/ 밖 경로 차단 11건 추가. 이전 훅으로 돌리면 이 11건이 실패하는 것을 확인
- **근거**: 커밋 `58bf463`(PR #6)

### 14. 업무 자동화 LLM 호출이 LLMError 만 잡음 (T-005 · PR #5)
- **무엇이 틀렸나**: `app/services/ops_llm.py` `ask_text` 가 `LLMError` 만 잡아서, 공급자가 `LLMError` 로 바꾸지 않은 예외(SDK 응답 검증 오류 · 결과 변환 중 오류 등)는 `run_daily` 밖으로 나가 알림을 보내기 전에 작업이 멈출 수 있었다. 지시 3번("알림이 LLM 때문에 멈추지 않게")과 어긋남
- **어떻게 찾았나**: **AI 자체 점검** — reviewer 에이전트가 PR #5 첫 리뷰에서 코드를 읽고 🟡 로 지적(재현은 하지 않음)
- **어떻게 고쳤나**: 사람 지시(2026-12-14)로 그 밖의 모든 예외도 잡고, 예외 종류만 로그 한 줄로 남긴 뒤 기존 알림으로 진행(메시지에는 보낸 값이 섞일 수 있어 남기지 않음)
- **재발 방지**: `tests/test_ops_automation.py:test_unexpected_provider_exception_sends_original_alert_only` 4건(RuntimeError · ValueError · KeyError · TypeError). 고치기 전 코드로 돌리면 4건 모두 실패하는 것을 확인
- **근거**: 커밋 `64914f4`(PR #5)

### 15. 초안 호출이 알림 발송 앞에 있어 알림이 늦어지거나 막힘 (T-005 · PR #5)
- **무엇이 틀렸나**: `app/jobs.py` `run_daily` 가 초안(최대 20번 호출)과 요약을 모두 `notifier.send` 앞에서 불러, 최악이면 호출 상한 20초 × 21번만큼 알림이 늦어졌다. 초안 저장 오류(예: 동시 실행 때 unique 충돌)도 알림을 막았다
- **어떻게 찾았나**: **AI 자체 점검** — reviewer 에이전트가 PR #5 첫 리뷰에서 🟡 로 지적(Lambda 제한 시간은 저장소에 없어 확인 못 함)
- **어떻게 고쳤나**: 사람 결정(2026-12-14, `docs/tasks/T-005-ops-automation.md` 결정(사람))으로 순서를 요약 → 알림 → 초안으로 바꿈. 요약은 `OPS_SUMMARY_BUDGET_S`(기본 30초) 안에서만 만들고(호출 상한을 예산 이하로), 초안 생성 · 저장 실패는 되돌리고 로그만 남김
- **재발 방지**: `tests/test_ops_automation.py` 의 순서 · 예산(경계: 예산 = 호출 상한, 예산 0 · 음수) · 초안 실패(만들기 · 저장) 시험 10건. 고치기 전 `app/jobs.py` 로 돌리면 7건 실패하는 것을 확인
- **근거**: 커밋 `af44723`(PR #5)

### 16. T-005 작업 파일의 상태 · 한계 줄이 지난 내용 (T-005 · PR #5)
- **무엇이 틀렸나**: 상태가 "PR 전"으로 남았고, 한계의 "`.env.example` 에 새 환경변수를 적지 못했다"는 `1fed939` 에서 이미 해결된 내용이었다(PR 본문에는 적었지만 작업 파일은 그대로)
- **어떻게 찾았나**: **AI 자체 점검** — reviewer 에이전트가 PR #5 첫 리뷰에서 🟡 로 지적
- **어떻게 고쳤나**: 두 줄을 현재 상태로 고침
- **확인한 시험**: 해당 없음(문서)
- **근거**: 커밋 `e359d60`(PR #5)

## AI 작업 과정 사례

### 17. `.env.example` 마지막 3줄을 grep 으로 화면에 냄 (T-005 · PR #5 리뷰 반영 중)
- **무엇이 틀렸나**: 설정 사용처를 찾으려고 `grep -n "OPS_\|SHOP_NAME..." app/config.py app/*.py README.md .env.example` 을 돌려 `.env.example` 마지막 3줄(`SHOP_NAME` · `OPS_LLM_TIMEOUT_S` · `OPS_MAX_DRAFTS`)이 출력됐다. CLAUDE.md 7번(.env* 를 cat · grep · head 로 출력하지 않기) 위반. 훅은 grep 대상 목록 안의 `.env.example` 을 막지 않았다
- **피해**: 없음 — 출력된 값은 AI 가 직접 쓴 예시 값(기본값)뿐이고 비밀값은 없다
- **어떻게 찾았나**: **AI 자체 점검** — 작업 파일에 "기존 내용은 화면에 내지 않았다"고 적으려다 사실이 아니어서 지우고 사람에게 보고
- **어떻게 고쳤나**: 이후 `.env.example` 은 `printf >>` 로 끝에 덧붙이기만 하고, 끝 줄 확인은 값을 가린 출력(`sed 's/=.*/=…/'`)으로 했다
- **재발 방지**: 사용처 검색 대상에 `.env*` 를 넣지 않는다. 훅이 여러 파일을 받는 grep 의 `.env*` 인자도 막도록 바꿀지는 사람이 정할 것

### 18. 파이프 때문에 ruff 실패가 가려진 채 커밋 (T-005 · PR #5 리뷰 반영 중)
- **무엇이 틀렸나**: 검사를 `ruff format --check . | tail -1 && git commit ...` 처럼 파이프로 이어서, 파이프의 종료 코드가 `tail` 의 것(0)이 되어 실패해도 커밋이 진행됐다. 파이프로 결과를 가린 검사는 2회(main 병합 뒤 · 지적 1 커밋 전)였고, 그중 실제 실패(`tests/test_ops_automation.py` 포맷)가 가려진 채 커밋된 것은 지적 1 커밋 1회
- **어떻게 찾았나**: **AI 자체 점검** — 출력의 "1 file would be reformatted" 를 보고 알아챔
- **어떻게 고쳤나**: push 전에 `ruff format` 후 그 커밋에 합침(amend, 최종 `64914f4`). 원격에는 포맷 오류가 올라가지 않았다
- **재발 방지**: 커밋 전 검사는 파이프 없이 `scripts/check.sh` 로 돌리고 마지막 줄(`CHECK_PASS`)을 확인한다(2026-12-14 사람 지시)

### 19. IAM 역할 설명에 한글을 넣음 (T-007)
- **무엇이 틀렸나**: `deploy/aws/template.yaml` · `github-oidc.yaml` 의 IAM 역할 `Description` 3곳을 한글로 썼다. IAM 역할 설명은 Latin-1 문자만 받아 실제 배포 때 실패했을 것이다
- **어떻게 찾았나**: **AI 자체 점검** — 커밋 전 `cfn-lint --regions ap-northeast-2` 가 E3031 로 잡음
- **어떻게 고쳤나**: 세 설명을 영어로 바꿈(한글 설명은 YAML 주석으로). cfn-lint 오류 0 확인
- **재발 방지**: `tests/test_deploy_config.py:test_iam_role_descriptions_are_latin1`(cfn-lint 는 CI 에 없어서 시험으로 둠)
- **근거**: 커밋 `ed0d50f`(T-007, 고친 뒤 상태로 처음 커밋)

### 20. Lambda 로그에 Slack 웹훅 URL 이 남음 — 바꿔치기 시험이 놓침 (T-007 · PR #7, 🔴급으로 다룸)
- **무엇이 틀렸나**: `lambda_handler` 가 완료 표시를 남기려고 루트 로거를 INFO 로 올렸는데, httpx 는 요청마다 `HTTP Request: POST <전체 URL>` 을 INFO 로 남긴다. SSM 에서 읽은 웹훅 URL(그 자체가 비밀값)이 그대로 CloudWatch Logs 에 남을 구조였다. 배포 전이라 실제로 샌 값은 없다
- **어떻게 찾았나**: **AI 자체 점검** — reviewer 에이전트가 PR #7 1차 리뷰에서 코드를 읽고 🟡 로 지적. 이어서 로컬 HTTP 서버로 같은 설정을 돌려 URL 경로 전체가 로그에 찍히는 것을 재현
- **시험이 놓친 이유**: 기존 시험(`test_lambda_sends_to_webhook_from_ssm_and_logs_done_mark`)은 `httpx.post` 자체를 가짜 함수로 바꿔치기했다. httpx 의 요청 로그는 `httpx.post` 안쪽(클라이언트가 요청을 보낸 뒤)에서 남으므로, 바꿔치기하면 로그를 남기는 코드가 아예 실행되지 않는다. 그래서 "웹훅 값이 로그에 없다"는 단언은 우리 코드가 남기는 로그만 보고 통과했다. 바깥 라이브러리를 바꿔치기한 시험은 그 라이브러리의 부수 효과(로그 · 재시도 · 헤더)를 검증하지 못한다
- **어떻게 고쳤나**: 사람 지시(2026-12-14)로 `lambda_handler` 에서 `httpx` · `httpcore` 로거를 WARNING 으로 고정
- **재발 방지**: `tests/test_lambda_runtime.py:test_webhook_url_is_not_logged_on_real_httpx_call` — 바꿔치기 없이 로컬 HTTP 서버로 실제 요청을 보내고, 모든 수준의 로그를 받아 비밀 경로 조각이 없는지 본다. 고치기 전 코드로 돌리면 이 단언에서 실패하는 것을 확인. 로거 수준을 시험마다 되돌리는 fixture 도 둠
- **근거**: 커밋 `72936e3`(PR #7)

### 21. PR #7 1차 리뷰의 나머지 지적 4건 (T-007 · PR #7)
- **무엇이 틀렸나**
  - 알람이 24시간 한 주기라 실행 시각(09:00 KST = 00:00 UTC)이 하루 경계와 겹쳐 매일 ALARM → OK 메일이 오갈 수 있었다
  - CloudFormation 실행 역할이 앱 스택 이름의 역할을 조건 없이 만들고 정책을 붙일 수 있어, 템플릿만 바꾸면 관리자 권한 역할을 만들 수 있었다(역할 삭제에 필요한 조회 권한은 빠짐)
  - 삭제 절차에 앱 스택 삭제 실패 처리가 없어, 실패한 채 준비 스택을 지우면 Lambda · 스케줄이 남을 수 있었다
  - `stage.sh` 가 폴더를 통째로 복사해 로컬 배포 때 추적하지 않는 · 무시된 파일이 패키지에 들어갈 수 있었다
- **어떻게 찾았나**: **AI 자체 점검** — reviewer 에이전트가 PR #7 1차 리뷰에서 🟡 로 지적(재현은 하지 않음)
- **어떻게 고쳤나**: 사람 지시(2026-12-14)대로 — 알람 1시간 주기 26회 연속 · 앱 역할 경로 `/commerce-ops/` + 권한 경계, 실행 역할은 경계 단 역할만 만들기 · 삭제 실패 확인과 처리 절차 · `git ls-files` 기반 복사
- **재발 방지**: `tests/test_deploy_config.py` 의 알람 주기 단언, 경계 · 경로 · 실행 역할 시험 4건(고치기 전 템플릿으로 4건 실패 확인), `stage.sh` 를 임시 git 저장소에서 실제로 돌리는 시험(고치기 전 스크립트로 실패 확인). 삭제 절차는 문서라 시험 없음
- **근거**: 커밋 `84967cb` · `1905534` · `aa867df` · `3ef2a6f`(PR #7)

### 22. 웹훅 URL 이 Slack 오류 예외 메시지로 나감 — 같은 범주 두 번째, 공통 필터를 둠 (T-007 · PR #7, 🔴급으로 다룸)
- **무엇이 틀렸나**: Slack 이 4xx/5xx 로 답하면 `raise_for_status()` 의 `HTTPStatusError` 메시지에 `for url '<웹훅 전체 URL>'` 이 들어간다. `lambda_handler` 가 잡지 않아 Lambda 런타임이 이 메시지를 CloudWatch Logs 에 남길 구조였다. 20번(httpx 요청 로그)을 고친 뒤에도 남은 경로. 배포 전이라 실제로 샌 값은 없다
- **어떻게 찾았나**: **AI 자체 점검** — reviewer 에이전트가 PR #7 재리뷰에서 🟡 로 지적. 로컬 서버가 404 를 돌려주게 해서 `Client error '404 Not Found' for url 'http://…/services/…'` 를 재현
- **시험이 놓친 이유**: Slack 실패 시험이 `ConnectError` 만 썼다. `ConnectError` 메시지에는 URL 이 없어서, URL 을 담는 예외(`HTTPStatusError`)의 경로를 지나가지 않았다. 20번처럼 "실패 모양을 하나만 골라 시험" 하면 그 모양 밖의 부수 효과를 못 본다
- **같은 범주가 두 번 나와 공통 필터를 둔 판단**: 20번 · 22번 모두 "비밀값(URL)이 우리 코드가 아닌 라이브러리 · 런타임 출력으로 나감"이다. 경로마다 막는 수정(로거 수준 · 예외 바꾸기)은 이미 알고 있는 경로만 막고, 같은 종류의 다음 경로(다른 라이브러리 예외, 앞으로 생길 코드)는 또 리뷰에서 하나씩 찾게 된다. 그래서 개별 수정은 하되, 출력의 마지막 단계에 공통 장치를 하나 더 두었다
  - 루트 로거와 그 핸들러에 웹훅 URL 모양 가리기 필터(`app/log_redact.py`) — 메시지 · 인자 · traceback · stack_info 모두. 핸들러에 다는 이유는 자식 로거에서 올라온 레코드에 로거 필터가 적용되지 않아서
  - 처리되지 않은 예외는 Lambda 런타임이 로깅을 거치지 않고 남기므로, `lambda_handler` 가 traceback 을 (필터를 거치는) 로그로 남기고 원래 메시지 없는 `DailyJobError(<종류>)` 로 바꿔 낸다
  - 한계: 가리는 것은 `/services/…` 모양뿐이다. 다른 모양의 비밀값(키 · 비밀번호)은 이 필터가 잡지 않는다 — 코드 전체를 훑은 결과와 남은 위험은 `docs/tasks/T-007-aws-deploy.md` AI 보고에 적었다
- **어떻게 고쳤나**: 사람 지시(2026-12-14) — `SlackSendError`(종류 · 상태 코드만, `from None`) + 위 공통 필터 + `DailyJobError`
- **재발 방지**: `tests/test_lambda_runtime.py` — 404 를 돌려주는 로컬 서버로 예외 · traceback 에 URL 없음(고치기 전 코드로 실패 확인), 필터가 메시지 · 인자 · traceback · stack_info · 자식 로거에 적용되고 멱등인지, URL 을 담은 예상 밖 예외도 로그는 가려지고 Lambda 오류에는 없는지. 필터를 처음 만들 때 정규식이 이미 가린 자리를 다시 걸러 `[REDACTED]]` 가 되는 것을 이 시험에서 찾아 고침
- **근거**: 커밋 `1cdafa1` · `b6413ed`(PR #7)

### 23. 공통 가리기 필터가 정상 로그까지 가리고, 로그 호출 실패를 호출한 쪽에 던짐 (T-007 · PR #7)
- **무엇이 틀렸나**
  - 22번에서 단 필터의 정규식이 `/services/` 뒤를 모두 지워, traceback 의 `File "/var/task/app/services/alerts.py"` 가 `…/services/[REDACTED]` 로 바뀌었다. 업무 로직 실패 때 어느 파일인지 알 수 없게 된다
  - 필터 안에서 `record.getMessage()` 를 불러, 인자 개수가 틀린 로그 호출 한 줄이 호출한 쪽에 `TypeError` 를 던졌다. 원래 logging 은 "--- Logging error ---" 만 찍고 계속 돈다 — Lambda 작업 전체가 멈출 수 있었다
  - `exc_text` 만 가리고 `exc_info` 는 그대로라, `exc_info` 를 직접 읽는 포매터(Lambda JSON 로그 형식)에는 원래 예외 메시지가 나간다(지금 템플릿은 Text 라 영향 없음)
- **어떻게 찾았나**: **AI 자체 점검** — reviewer 에이전트가 PR #7 3차 리뷰에서 🟡 2건으로 지적. 두 가지 모두 로컬에서 재현
- **시험이 놓친 이유**: 필터 시험의 traceback 프레임이 `tests/` · `app/jobs.py` 뿐이라 `/services/` 가 든 소스 경로를 지나가지 않았다. 시험이 "가려야 할 것이 가려지는가"만 보고 "가리면 안 되는 것이 남는가"를 보지 않았다. 로그 호출이 잘못된 경우도 시험하지 않았다
- **어떻게 고쳤나**: 사람 지시(2026-12-16) — 정규식을 `hooks.slack.com/services/<세 조각>` 만 잡게 좁힘(대소문자 무시) · `getMessage()` 를 try 로 감싸 실패하면 레코드를 건드리지 않고 원래 logging 동작에 맡김 · `exc_info` 는 바꾸지 않고 "Text 로그 형식에서만 가린다"는 범위를 `app/log_redact.py` · `docs/deploy.md` 에 적음
- **재발 방지**: `tests/test_lambda_runtime.py` — 웹훅 모양만 가리고 소스 경로 · 다른 호스트 `/services/` 는 남는지, `app/services/alerts.py` 프레임이 traceback 에 그대로 남는지, 인자가 틀린 로그 호출이 예외를 던지지 않고 다음 로그는 계속 가려지는지(세 시험 모두 고치기 전 코드로 실패 확인). `tests/test_deploy_config.py` — 템플릿이 JSON 로그 형식을 쓰지 않는지
- **남은 한계**: 인자가 틀린 로그 호출은 필터를 건너뛰므로 그 인자에 웹훅 URL 이 있으면 logging 의 "Logging error" 출력에 그대로 나간다. 시험용 로컬 서버 주소(`127.0.0.1/services/…`)는 이제 가리지 않는다 — 실제 웹훅이 아니며, 그 경로의 시험은 로거 수준 · `SlackSendError` 로 막히는지를 본다
- **근거**: 커밋 `6d8f879`(PR #7)

### 24. 앱이 쓴 작업 파일 칸이 Code 커밋에 섞여 들어감 (T-010 · PR #8)
- **무엇이 틀렸나**: 커밋 `69729b9`(Code, Co-Authored-By Claude)에 Code가 쓰지 않은 "## 다음 지시" 칸이 함께 들어가 push 됐다. 그 커밋 메시지에는 그 칸이 적혀 있지 않아, 이력만으로는 누가 썼는지 구분되지 않는다
- **원인 두 가지**: 앱이 상태 `진행` 중에 메인 폴더의 작업 파일을 고쳤다(앱 실수) · Code가 파일을 통째로 읽어 몇 줄만 바꾼 뒤 `git add` 하면서, 커밋 전 바뀐 범위를 확인하지 않았다
- **어떻게 찾았나**: **AI 자체 점검** — reviewer 에이전트가 PR #8 2차 리뷰에서 🟡로 지적(한 커밋 두 작성자 · 두 목적)
- **시험이 놓친 이유**: 사람 · 앱 · Code 셋이 같은 파일을 쓰는 순서 규칙이 없었고, 커밋 전 확인은 비밀값 · 이름 검사뿐이었다
- **어떻게 고쳤나**: force push 는 하지 않고 기록만 남긴다(사람 결정). 이후 앱이 쓴 변경은 Code 변경과 따로, 앱이 쓴 내용이라고 적은 커밋으로 넣는다(`25b4fdd`)
- **재발 방지**: 쓰는 순서 규칙 — 앱은 상태가 `대기` · `검토` · `보류` 일 때만 "다음 지시"를 쓰고, Code는 작업 파일을 커밋하기 전 `git diff` 로 자기가 바꾼 줄만 들어가는지 확인한다(CLAUDE.md "작업 방식" · 작업 README)
- **남은 한계**: 규칙은 사람 · 앱 · Code가 지키는 약속이고, 기계로 막지는 않는다
- **근거**: 커밋 `69729b9` · `25b4fdd`(PR #8)

### 25. relay 이어 받기가 작은 번호 새 작업에 막히고, 실패한 지시를 다시 넘기지 않음 (T-010 · PR #8)
- **무엇이 틀렸나**
  - 대기 작업을 번호순으로 보다가 잠금 없는 새 작업을 먼저 만나면 그 자리에서 멈춰, 번호가 더 큰 잠금 작업(진행 중인 한 작업)의 이어 받기가 계속 막히고 5분마다 건너뜀 로그만 쌓였다
  - 창 · 알림을 띄우기 전에 "넘김" 해시를 잠금에 적어, 띄우기가 실패하면 같은 지시를 다시 넘기지 않았다
  - 열린 Code 창을 명령 이름이 정확히 `claude` · `node` 일 때만 찾았다(lsof 는 이름을 잘라 보여 주고, 설치 방식에 따라 이름이 다를 수 있다) → 창이 열려 있어도 한 개 더 띄울 수 있었다
- **어떻게 찾았나**: **AI 자체 점검** — reviewer 에이전트가 PR #8 3차 리뷰에서 🟡 3건(코드를 읽어 판단)
- **시험이 놓친 이유**: 새 작업이 잠금 작업보다 번호가 큰 경우만 시험했고, 이어 받기 실패 경로와 다른 프로세스 이름을 시험하지 않았다
- **어떻게 고쳤나**: 이어 받기를 새로 집기보다 먼저 본다 · 창 · 알림이 성공한 뒤에만 해시를 적는다 · `lsof +c 0` 으로 전체 이름을 읽고 대소문자 무시 `claude` 로 시작하거나 `node` 면 Code 로 본다(이 맥의 실제 이름 `claude` 확인)
- **재발 방지**: `tests/test_relay.py` — 번호 작은 새 작업이 있어도 이어 받기 · 실패 뒤 다음 주기에 다시 넘김 · 여러 프로세스 이름(세 시험 모두 고치기 전 코드로 실패 확인)
- **남은 한계**: 다른 프로그램이 `node` 로 그 worktree 를 작업 폴더로 쓰면 Code 창으로 잘못 볼 수 있다(그때는 알림만 가고 창은 안 뜸)
- **근거**: 커밋 `85b4f1f`(PR #8)
- **덧붙임(4차 리뷰)**: 위 "다음 주기에 다시 시도"가 횟수 제한 없이 5분마다 로그를 쌓았다 → 같은 지시당 3번까지만 시도하고 로그는 첫 실패와 멈출 때만(커밋 `7a3f815`, 시험은 고치기 전 코드로 실패 확인)

### T-013 relay 이름표 창을 닫은 주기에 바로 새 창을 띄움
- **문제**: `close_finished` 가 이어 받기보다 먼저 돈다. worktree 가 `검토`이고 오래 입출력이 없는 셸만 남은 이름표 탭에서, 앱이 새 다음 지시를 쓰면 같은 주기에 그 탭을 닫고 곧바로 새 창을 띄웠다(지시 "셸만 남았으면 그 탭에서 다시 실행, 새 창 아님"과 어긋남). Code 가 돌면 "끝남 /exit" 알림과 다음 지시 알림이 같이 갔다.
- **발견**: reviewer 에이전트 1차 리뷰 🟡 (AI 자체 점검)
- **수정**: 이어 받을 지시가 있는 작업(메인 폴더 `대기` + 넘기지 않은 `[ ]`)은 닫기 대상에서 뺌 (`scripts/relay.py` `_close_reason`)
- **재발 방지**: `tests/test_relay.py::test_new_instructions_win_over_closing_in_same_cycle` (셸만 · Code 돎 두 경우, 고치기 전 코드로 2개 모두 실패 확인)
- **근거**: 커밋 `8f295e1`(PR #10)

## 사람이 찾은 문제 (relay · PR 본문, T-012 · T-013)

발견 주체는 모두 **사람 검토**다(relay 를 실제로 돌려 보거나 PR 을 보다가 사람이 찾음). 근거는 작업 파일 · 커밋 · PR 기록에 있는 것만 적는다.

### 26. launchd relay 가 보호 폴더 · PATH 때문에 돌지 못함 (T-012 · PR #9)
- **무엇이 틀렸나**: 맥 launchd 로 relay 를 돌리자 두 가지로 실패했다. 저장소가 `~/Documents` 안에 있어 macOS 보호(Operation not permitted)로 launchd 의 python3 가 `relay.py` 를 읽지 못했고, launchd 의 PATH(`/usr/bin:/bin:/usr/sbin:/sbin`)에 gh 가 없어 git 자격 증명(`gh auth git-credential`)이 실패해 `git fetch` 가 안 됐다. 저장소의 예시 plist 에는 PATH 가 없어 다시 설치하면 같은 실패가 난다
- **어떻게 찾았나**: **사람 검토** — 맥에서 relay 를 실제로 돌리다 실패(로그 "git fetch 실패")를 보고 찾음
- **어떻게 고쳤나**: 저장소를 보호 폴더 밖(`~/commerce-ops-work/`)으로 옮김(사람). 예시 plist 에 gh · claude 위치가 든 PATH 추가(`17fe6e8`), 설치 안내에 보호 폴더 · PATH · 자동화 권한을 적음(`5aa98f1`)
- **재발 방지**: `tests/test_deploy_config.py:test_relay_plist_example_sets_path_with_gh_and_system_dirs`(`64290f2`). 시험은 PATH 값만 보고, 실제 launchd 실행은 사람이 맥에서 확인한다
- **근거**: `docs/tasks/T-012-relay-plist-path.md`, 커밋 `17fe6e8` · `5aa98f1` · `64290f2`(PR #9)

### 27. 같은 작업으로 Code 창이 두 개 뜸 (T-013 · PR #10)
- **무엇이 틀렸나**: 2026-12-16 T-012 이어 받기 때 T-012 Code 창이 이미 열려 있었는데 relay 가 새 창을 띄워, 같은 worktree 에서 Code 가 둘 돌았다. relay 는 `lsof` 의 명령 이름이 `claude` 로 시작하거나 `node` 인지로 Code 를 찾았는데, 네이티브 설치 Code 는 실행 파일이 버전 폴더(`.../claude/versions/<버전>`)를 가리키는 링크라 명령 이름이 버전 번호로 나와 "창 없음"으로 판단했다. 25번에서 이름 조건을 넓혔지만(`claude` 로 시작 · `node`) 버전 번호로 나오는 이름은 다루지 않았다
- **어떻게 찾았나**: **사람 검토** — 같은 작업에 Code 창이 두 개 뜬 것을 보고 찾음(relay 로그 "이어 받기 T-012: 창 띄움")
- **어떻게 고쳤나**: 명령 이름 대신 실행 파일 경로 · 인자로 Code 를 찾음(`ps` → 그 pid 들만 `lsof` 로 작업 폴더 확인), 띄운 탭에 작업 번호 이름표를 달아 같은 작업은 같은 탭에 이어 받기, 끝난(`완료` · `검토` 후 오래 멈춤) 이름표 탭만 닫기(`877b200`)
- **재발 방지**: `tests/test_relay.py` — `test_is_code_args`(네이티브 · npm 설치), `test_find_code_processes_reads_ps_then_lsof_for_code_pids_only`, 이름표 탭 이어 받기 · 새 창 · 창 둘 · 닫기 시험들. AppleScript 로 실제 창을 다루는 부분은 사람이 실제 창으로 확인한다
- **근거**: `docs/tasks/T-013-relay-same-window.md`, 커밋 `877b200`(PR #10)

### 28. PR 9 본문이 PR 템플릿 칸을 따르지 않음 (T-012 · T-013)
- **무엇이 틀렸나**: PR #9 본문이 `.github/pull_request_template.md` 의 칸(무엇을 · AI가 만든 범위 · AI 리뷰 · 검토 때 볼 것 · 사람 칸 · 검증 줄)을 따르지 않아 PR #7 · #8 보다 부실했다. reviewer 에이전트 점검 항목에도 본문이 템플릿 칸을 따르는지는 없었다
- **어떻게 찾았나**: **사람 검토** — 사람이 PR #9 본문을 PR #7 · #8 과 비교해 찾음
- **어떻게 고쳤나**: PR #9 본문을 템플릿 칸대로 다시 씀(`gh pr edit 9`, 작업 파일 기록 `74c8cd5`) — 리뷰 4 · 5차에서 칸 구성 확인. reviewer 점검 항목에 PR 본문 템플릿 칸 확인 추가(빠진 칸 · AI 칸 비움 → 🟡, 사람 칸은 비어도 됨, `27e2c36`), 리뷰 뒤에 채우는 AI 리뷰 칸은 비어도 되게 고침(`f0276bb`)
- **재발 방지**: `tests/test_reviewer_agent.py:test_reviewer_checks_pr_body_against_template` — 템플릿 칸 이름과 reviewer 가 보는 칸 이름이 맞는지
- **근거**: `docs/tasks/T-012-relay-plist-path.md` · `docs/tasks/T-013-relay-same-window.md`, 커밋 `74c8cd5` · `27e2c36` · `f0276bb`

### 29. API 문서 모듈 별칭이 지역 변수와 겹치고, 응답 값 비교 시험이 빠짐 (T-015 · PR #15)
- **무엇이 틀렸나**: `app/api.py` 에서 문서 모듈을 `api_docs as d` 로 가져와, `upload_xlsx` 안의 `with tempfile.TemporaryDirectory() as d:` 와 이름이 겹쳤다(지금 동작은 문제 없지만 그 함수 안에서 `d.` 를 쓰면 다른 것을 가리킴). 또 계획에는 응답을 "키 · 값까지 비교"한다고 썼는데 시험은 키 집합만 봐서, 응답 모델이 값을 바꾸는 경우(예: Decimal → float)를 잡지 못했다. 값 비교는 손으로 한 번만 하고 시험에 남기지 않았다
- **어떻게 찾았나**: **AI 리뷰** — reviewer 에이전트 1차 리뷰 🟡 2건(PR #15)
- **어떻게 고쳤나**: 별칭을 `docs` 로 바꿈(`69256cf`). 조회 함수 결과를 응답 모델 없이 JSON 으로 바꾼 값과 API 응답을 값까지 비교하는 시험 추가(`3e82f09`)
- **재발 방지**: `tests/test_api_docs.py:test_response_values_unchanged_by_response_model` — 빈 목록끼리 비교하지 않게 결과가 있는지도 확인
- **근거**: `docs/tasks/T-015-api-docs.md`, 커밋 `69256cf` · `3e82f09`(PR #15)

## 작성자 직접 검토 사례

<!-- TODO(작성자): 다른 개인 프로젝트에서 AI 결과를 직접 고친 실제 사례 2~3건. 회사 코드·고객 정보 없이 설명만. -->

## 2026-12-18 T-016 (발견 주체: AI 자체 점검)
- 취소 수집을 추가한 초기 코드에서 오래된 취소 주문이 ordered_at 필터에 빠지는 문제를 발견해 mock 어댑터에서 명시적 취소를 기간 밖에도 전달하도록 수정하고 두 채널 회귀 시험을 추가했습니다.
- 일일 작업의 취소 수집이 최신 집하 반영보다 앞서면 이미 집하한 주문을 자동 취소할 수 있어 기존 송장 조회를 먼저 수행하도록 수정하고 순서 회귀 시험을 추가했습니다.
- 송장이 누락된 구형 DELIVERED 데이터의 이관에서 호환 상태가 유실되는 문제를 발견해 수동 확인 사유에 구형 상태를 보존하고 호환 조회와 downgrade에 반영했습니다.

## 2026-12-18 T-016 R003 (발견 주체: 독립 리뷰 지시, 수정 주체: Codex)
- 일일 배송조회가 기존 송장에 두 번 호출되고 완료 송장까지 조회되는 문제를 수정했습니다. 기존 미완료는 취소 수집 전, 신규 매칭 ID만 매칭 후 조회하며 취소 후 집하 탐지는 유지합니다. 가짜 클라이언트별 호출 횟수·빈 대상·결과를 검증합니다.
- 실제 취소·신규 수동 확인도 중복으로 집계하던 문제를 분리하고, 검토 사유를 추가할 때 기존 이관 사유를 보존하며 같은 전환을 다시 집계하지 않도록 했습니다.
- 알 수 없는 구형 상태 검사를 모든 DDL/DML 앞에 배치했습니다. 송장 누락 주문에 이관 후 적용한 취소를 downgrade가 완료/출고로 되돌리던 문제는 현재 NEW인 주문만 구형 상태를 복원하도록 수정했습니다.
- R003 자체 보완: 같은 송장 누락 이관 사유가 호환 조회에서도 새 취소보다 우선하던 경로를 발견해 CANCELED를 먼저 반환하고 이관→취소→호환 조회→롤백 시험에 포함했습니다.

## 2026-12-18 T-016 R004 (발견 주체: 독립 리뷰 지시, 수정 주체: Codex)
- MySQL의 대소문자/후행 공백 정렬에 의존한 NOT IN 사전 검사를 제거하고 원문 상태를 DISTINCT 없이 스트리밍해 Python 정확 일치로 검사합니다. 대소문자 혼합·공백·미지 상태는 DDL/DML 전에 중단됨을 검증합니다.
- 같은 주문의 택배사 변경과 다른 주문의 송장 복합키 충돌을 구분하고 행별 SAVEPOINT/UNIQUE 방어로 정상 행을 보존합니다. 예상한 송장 UNIQUE 위반 이외 오류는 전체 배치를 롤백합니다. SQLite는 SAVEPOINT 전에 실제 BEGIN을 보장하여 정상 행이 먼저 커밋되는 것을 방지합니다.
- 성공/중복/충돌/취소/수동 확인/주문 없음으로 입력 행을 한 번씩 집계하고, 입력 수정 후 재처리할 행과 재처리 제외/수동 확인 대상을 작업 결과·알림에 구분합니다. 성공한 신규 ID만 배송조회로 전달합니다.
- 실제 SQLite 동시 세션의 잠금 오류와 재처리, 사전 확인 누락 모의 후 실제 UNIQUE 위반, MySQL 오류 코드/키 분류 모의, 무관한 오류의 전체 롤백을 각각 구분해 시험합니다. MySQL 8.4 실제 동시성 시험을 수행한 것으로 간주하지 않습니다.
- R004 자체 점검: 다른 세션이 확정한 취소가 기존 ORM identity map의 NEW 상태에 가려지는 문제를 실제 두 세션으로 재현했습니다. 매칭 시 잠금 조회에 populate_existing을 적용하여 현재 주문/송장을 다시 반영하고 취소 행이 매칭되지 않도록 검증했습니다.

## 2026-12-18 T-016 R005 (발견 주체: 독립 리뷰 지시, 수정 주체: Codex)
- SQLAlchemy 2의 Connection.execution_options 변경이 연결 전체에 남던 경로를 사전 검사 TextClause.execution_options로 제한했습니다. 해당 SELECT만 streaming이고 이후 DDL/조회/검사에는 옵션이 남지 않는 회귀 시험을 추가했습니다.
- 기존 MySQL 8.4 빈 DB 마이그레이션 경로를 유지하고 CI 서비스 전용 검증을 추가했습니다. GitHub-hosted CI 명시 opt-in·고정 테스트 URL·runtime DATABASE_URL 미지정·MySQL 버전/DB 이름·빈 스키마/revision 확인을 통과해야 이관을 시작합니다. 비정상 소문자 상태 검사와 기존 데이터 이관·롤백·재이관, 실제 MySQL 송장 혼합 배치/복합키 충돌/반복을 CI에서 검사하도록 구성했으며 로컬에서 실제 MySQL 실행했다고 간주하지 않습니다.
- R005 자체 점검: 새 로컬 SQLite smoke test에서 alembic.ini 로깅 설정이 다른 시험의 애플리케이션 로거를 비활성화하여 전체 검사 7개가 실패했습니다. 이 로컬 시험만 로깅 파일 설정이 없는 Alembic Config를 사용하도록 격리하고 로거 보존 및 운영 알림 시험을 함께 재검증했습니다. CI 실제 실행 스크립트의 설정은 유지합니다.

## 2026-12-23 T-018 R013 (발견·수정: Codex 자체 검증)
- StockReport에 추가한 계획 필드가 기존 low_stock 조회 결과로 전파되어 응답 모델과 조회 함수 동등성 시험이 실패했습니다. 기존 조회는 기존 필드만 명시적으로 반환하고, 상세 계획은 별도 읽기 전용 API로 제공합니다.
- 최신 head를 0004로 추가하면서 T-016 시험의 0003 상태에서 alembic check가 실패했습니다. T-016 변환은 명시적 0003→0002로 고정하고 최신 head 업그레이드/check 경로를 별도로 유지했습니다.
- MySQL CHECK 위반은 드라이버에서 OperationalError(3819)로 반환되어 초기 임시 검증이 중단됐습니다. 제품 제약은 정상 동작했으며 임시 검증에서 오류 코드 3819와 중복 1062를 확인한 뒤 이관 왕복을 완료했습니다.

## 2026-12-23 T-018 R014 (발견: 외부 AI 리뷰, 수정: Codex)
- 지난 30일 판매 31·현재고 31·기간 30·주문 단위 10에서 float 잔차로 추천 10이 발생하고, 30일 후 20개 입고도 소진 경계를 잘못 비교해 제외되던 사례를 실패 테스트 2개로 먼저 재현했습니다.
- DB의 정수 판매 합계와 기간을 Fraction으로 보존하고 소진 경계·누적 입고·품절·부족량·단위 올림을 정확한 유리수로 계산합니다. epsilon을 쓰지 않으며 화면/날짜 출력에서만 변환합니다. 수정 후 추천 0, 차감 20, 위험 false와 소진일 연장을 확인했습니다. 1개 부족·단위 정배수·다회 입고 정확 경계도 회귀 검사합니다.

## 2026-12-23 T-018 R015 (발견: 외부 AI 리뷰, 수정: Codex)
- 현재고 100000·일판매 1/30에서 소진 시각 변환이 datetime 상한을 넘어 전체 조회·일일 처리를 중단하는 사례를 실패 테스트로 재현했습니다.
- 정확한 수량 판단은 유지하고 날짜 변환 직전 정수 마이크로초와 datetime.max까지의 범위를 비교합니다. 초과는 depletion_at=null/depletion_reason=OUT_OF_RANGE, 무판매는 NO_SALES로 구분하며 임의 날짜로 치환하지 않습니다. 대량 입고·현재고·정상 SKU 혼합 API·일일 배치·무판매 회귀를 추가했습니다.

## 2026-12-23 T-018 R017 (발견: GitHub Actions MySQL CI, 수정: Codex)
- MySQL SUM(integer)는 Decimal을 반환하여 Fraction(total, period)의 두 인자 생성자가 TypeError로 실패했습니다. 기존 로컬 MySQL 이관 검증은 무판매 상품이라 판매 집계 경로를 확인하지 못했습니다.
- 실제 daily_sales 경로에 int31/Decimal31 집계를 주는 시험을 먼저 실행해 Decimal만 실패함을 재현했습니다. Fraction(total)/period로 바꾸어 두 타입 모두 정확한 31/30을 보존합니다. float 변환이나 임의 반올림은 없습니다.
- CI 격리 MySQL 검증에 실제 판매31/30·추천0·경계 입고20 차감·일일 배치 회귀를 추가했습니다. 새 일회용 로컬 MySQL8.4에서 해당 경로와 0003→0004→0003→head/check, T-016 이관·송장 검증을 확인했습니다.
