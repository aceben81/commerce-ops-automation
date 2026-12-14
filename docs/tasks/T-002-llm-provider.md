# T-002 LLM 공급자 인터페이스 + 가짜 응답기

- 받는 곳: Claude Code
- 상태: 초안(앱) — T-001 병합 뒤 넣는다
- 가지: feature/T-002-llm-provider → PR
- 만든 곳: Claude 앱(기획) · 2026-12-14 — plan.md "순서" 2번
- 관련: 앞 T-001, 다음 T-003(챗봇 루프)

## 먼저 찾은 것(앱)
- 프로젝트는 Python. 공식 SDK `anthropic`(1.x)은 HTTP 라이브러리로 `httpx2`를 쓴다. 기존 Slack 알림은 `httpx`. 둘은 다른 패키지라 같이 설치돼도 충돌은 없지만, SDK에 넘기는 클라이언트 객체는 섞지 않는다.
- 기본 모델 `claude-sonnet-5-5`(문서 기준 2026-11): `thinking: {type: "disabled"}`는 400(끄려면 `between_tools`), effort 기본 `high`(대화형은 `low`부터 시험 권장), `tool_choice` 강제(`any`/`tool`)는 400 → `auto` + 도구에 `strict: true`. Opus 5.5로 바꿀 때는 thinking을 끌 수 없고 effort 기본이 `medium`이라 effort를 명시한다.
- API 사용료는 claude.ai 구독과 별개로 Console에서 선불 크레딧으로 낸다. Max·Ultra·Team 구독은 Console 조직을 연결하면 월 API 크레딧이 나온다(Pro는 없음).
- Bedrock은 Mantle 클라이언트(`AnthropicBedrockMantle`), 모델 ID에 `anthropic.` 접두어. [추정: 구현 시 공식 문서로 다시 확인]

## 지시(앱) — 계획 먼저 보고 → 사람 승인 뒤 구현
1. `app/llm/base.py`: 공급자 인터페이스 한 개. 입력 = system · messages · tools · 상한(max_tokens) / 출력 = 텍스트 블록 · 도구 호출 목록 · stop_reason · 사용 토큰 · 걸린 시간(ms). SDK 응답 객체를 밖으로 내보내지 않고 이 형식으로 바꾼다.
2. `app/llm/anthropic_provider.py`: 공식 SDK 사용. 키는 환경변수(`ANTHROPIC_API_KEY`)로만. 모델 · effort는 환경변수로 바꿀 수 있게(`LLM_MODEL`, `LLM_EFFORT`). `stop_reason == "refusal"` 처리.
3. `app/llm/bedrock_provider.py`: **틀만** — 같은 인터페이스를 따르는 클래스와 "미구현" 오류, 연결 방법 주석. 실제 호출 코드는 넣지 않는다.
4. `app/llm/fake_provider.py`: 미리 적은 시나리오(질문 → 부를 도구 → 최종 답)를 순서대로 돌려준다. 네트워크 없음. CI 기본.
5. `app/llm/__init__.py`: `get_provider()` — `LLM_PROVIDER=anthropic|bedrock|fake`, 값이 없거나 키가 없으면 fake. 어떤 공급자를 골랐는지 로그 한 줄. 공급자 결과에 `mode: "live" | "demo"`를 담아 화면 표시에 쓴다.
6. 시험: 가짜 응답기 시나리오 재생 · 공급자 선택 규칙 · Anthropic 응답 변환(SDK 호출은 가짜로 바꿔서, 네트워크 없이) · 키가 없으면 fake로 떨어지는지.
7. `.env.example`에 `LLM_PROVIDER`, `LLM_MODEL`, `LLM_EFFORT`, `ANTHROPIC_API_KEY=`(빈 값) 추가.

## 완료 기준(앱)
- check.sh 마지막 줄 CHECK_PASS · CI 초록 · 실제 API 호출 0회(CI)
- PR 하나, 사람 리뷰 뒤 병합

## 결정(사람, 2026-12-14)
- 챗봇 기본 모델 = `claude-sonnet-5-5`. 환경변수(`LLM_MODEL`)로 Opus(`claude-opus-5-5`) 등으로 바꿀 수 있게.
- API 키가 없으면 가짜 응답기로 돈다(검토자가 키 없이 바로 실행 가능).
- Bedrock은 인터페이스(틀)만. 구현은 뒤로 미룸.
- 챗봇은 빼지 않는다(MCP만으로 대체하지 않음).
- 웹 서버(API · `/ask`)는 Railway에 올린다. 키 없이 가짜 응답기로 돌고, 응답과 화면에 "데모 모드 — 실제 AI 아님(API 키 미연결)"을 표시한다.
- 키는 저장소 · Railway 어디에도 넣지 않는다. 실행 중 키가 없으면 "API 키가 연결되지 않아 데모 모드로 답합니다"라고 알린다.
- 시험: 가짜 응답기 시험은 CI에서 항상. 실제 API 시험은 키가 있을 때만(`--live`, 기본 건너뜀).
- Console API 키는 사람이 만든다. 로컬 `.env`에만 두고 커밋하지 않는다.

## 사람이 정할 것
- (없음 — 위 결정으로 진행)

## AI 보고


## 사람 검토
<!-- PR에서 본 것 · 고친 것(있으면 review: 커밋) -->


## AI가 정한 것

