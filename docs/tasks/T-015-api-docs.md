# T-015 공개 데모 /docs 에 API 설명 · 파라미터 · 예시 넣기

- 받는 곳: Claude Code
- 상태: 완료 <!-- 대기 · 진행 · 검토 · 완료 · 보류. Code가 시작하면 진행, PR을 Ready로 올릴 준비가 되면 검토, 병합 뒤 사람이 완료.
  보류는 "보류 — 이유". relay(scripts/relay.py)는 정확히 "대기"(뒤에 설명 없음)인 작업만 집는다 -->
- 가지: feature/T-015-api-docs → PR(사람이 리뷰한 뒤 병합)
- 만든 곳: Claude 앱(기획) · 2026-12-17 — 사람 요청("API docs 에 설명 · 파라미터가 없고 API 만 보임")
- 관련: 공개 데모 https://commerce-ops-automation-production.up.railway.app/docs (Railway, main 자동 배포)

## 먼저 찾은 것(앱)
- 있음: `app/api.py` 엔드포인트 7개(/health, /orders/unshipped, /shipments/delayed, /inventory/low-stock, /inventory/reorder, /orders/upload-xlsx, /ask). `AskIn.question`(1~500자). 앱 description 한 줄. `/ask` 만 docstring 한 줄.
- 있음: `app/queries.py` 조회 함수는 `list[dict]`(dataclass asdict) 를 돌려준다. 기준값은 `settings`(unshipped_after_days · stalled_after_days 등).
- 없음: summary · description · tags · 응답 모델 · 예시 · 오류 응답(400 · 422 · 502) 설명.

## 지시(앱) — 계획 먼저 보고 → 사람 승인 뒤 구현
1. 앱 소개(`FastAPI(description=...)`)를 한국어 마크다운으로: 무엇을 하는 데모인지, **데모 모드**(API 키 없음 · 가짜 응답기 · 켜질 때마다 샘플 데이터로 다시 만듦 · 기준 시각 DEMO_NOW), 눌러 볼 순서 3개(README "웹에서 바로 눌러 보기"와 같게).
2. 태그로 묶기: 상태 · 주문 · 배송 · 재고 · AI 질문. 태그마다 한 줄 설명(`openapi_tags`).
3. 엔드포인트마다 `summary`(짧은 한국어) · `description`(무엇을, 기준값이 무엇인지 — 예: 며칠 넘게 안 나간 주문).
4. 응답 모델(pydantic)을 만들어 각 필드에 `description` · 예시. **지금 응답 JSON 모양(키 · 값)은 바꾸지 않는다** — 기존 테스트와 README 예시가 그대로 통과해야 한다.
5. `/ask` 본문에 예시 질문 2~3개(`examples`), 응답의 `mode` · `tools_called` · `usage` 설명. `/orders/upload-xlsx` 는 받는 열(엑셀 형식) 설명과 400 · 422 오류 설명.
6. 오류 응답(400 · 422 · 502)을 `responses=` 로 문서에 표시.
7. 테스트: `/openapi.json` 에 summary · 태그 · 응답 스키마가 있는지, 응답 모양이 그대로인지.

## 할 일
<!-- 앱이 쓴다. Code는 끝난 항목에 체크([x])만 한다 -->
- [x] 앱 소개 · 태그
- [x] 엔드포인트 summary · description · 오류 응답
- [x] 응답 모델 · 필드 설명 · 예시(응답 모양 그대로)
- [x] /openapi.json 테스트

## 완료 기준(앱)
- `scripts/check.sh` 마지막 줄 CHECK_PASS · CI 초록
- 로컬 `uvicorn` 으로 `/docs` 를 열어 각 API 에 설명 · 파라미터 · 예시가 보임
- PR 하나(feature/T-015-api-docs → main), 병합은 사람이 리뷰한 뒤
- push 전 `gh auth status` 활성 계정 = aceben81 확인(AI 보고에 한 줄)

## 결정(사람, 2026-12-17)
<!-- 지시보다 우선한다 -->
- 프론트엔드는 만들지 않는다. 공개 데모는 FastAPI `/docs` 로 보여 준다.

## 지시 변경
<!-- 지시보다 우선한다 -->

## AI 보고
<!-- 한 일 · 커밋 · 남은 것. 결과 · 판단 근거만 — 로그 원문 · 화면 붙여넣기 · 토큰 수치 금지.
     비어 있으면(주석 · 빈 줄만) Stop 훅이 막는다. 마지막 줄: 검증: <명령> → <마지막 줄> -->
### 계획(2026-12-17, 사람 승인됨)
- 바꿀 파일: `app/api.py`, 새 `app/api_docs.py`(문서 문구 · 응답 모델), `tests/test_api_docs.py`. `queries.py` · 서비스 · MCP 는 건드리지 않음.
- 앱 소개: 한국어 마크다운 — 하는 일, 데모 모드(API 키 없음 · 가짜 응답기 · 켜질 때마다 샘플로 다시 만듦 · 기준 시각 DEMO_NOW), 눌러 볼 순서 3개는 README "웹에서 바로 눌러 보기" 문구 그대로.
- 태그(`openapi_tags`): 상태(/health) · 주문(/orders/unshipped, /orders/upload-xlsx) · 배송(/shipments/delayed) · 재고(/inventory/low-stock, /inventory/reorder) · AI 질문(/ask).
- summary · description: 기준값은 코드 규칙 그대로 적음 — 미출고 = 주문 후 UNSHIPPED_AFTER_DAYS(기본 2)일 이상 송장 없음 · 지연 = 마지막 상태 변화 후 STALLED_AFTER_DAYS(기본 3)일 이상 · 품절 임박 = (재고+입고예정)/일평균판매 < 리드타임+SAFETY_DAYS(기본 7), 판매 기간 SALES_WINDOW_DAYS(기본 28) · 발주 추천은 숫자만(실제 발주 안 함). 기본값은 하드코딩하지 않고 `settings` 에서 읽어 넣음.
- 응답 모델: UnshippedOrderOut · DelayedShipmentOut · LowStockOut · ReorderOut · UploadResult · AskOut(+Usage) · HealthOut. 필드 이름 · 타입은 지금 JSON 과 같게, 각 필드 description · 예시(가짜 값). 응답 모양 그대로인지는 테스트에서 바꾸기 전 · 후 JSON 을 키 · 값까지 비교.
- /ask: `examples` 3개("미출고 주문 몇 건이야?" 등), mode(live/demo) · tools_called · usage · latency_ms 설명. 502 = LLM 호출 실패, 422 = 질문 길이(1~500자).
- /orders/upload-xlsx: 필수 열 7개(채널 · 주문번호 · 주문일시 · 수령인 · 우편번호 · SKU · 수량), 한 행 = 상품 1개, 같은 주문번호는 묶음, 다시 올려도 중복 건너뜀. 400 = .xlsx 아님, 422 = 열 없음 · 형식 오류.
- 오류 응답: `responses=` 로 400 · 422 · 502 를 해당 엔드포인트에만 표시(오류 본문 `{"detail": ...}` 모델).
- 테스트: /openapi.json 에 엔드포인트마다 summary · 태그 · 200 응답 스키마($ref) 있음, /ask 예시 · 오류 코드 있음, 기존 응답 JSON 이 그대로(기존 test_api_mcp 그대로 통과 + 키 집합 비교).
- 검증 순서: `pytest tests/test_api_docs.py tests/test_api_mcp.py -q` → `scripts/check.sh` → 로컬 uvicorn `/docs` 확인 → `gh auth status` 계정 확인 → push · Draft PR → reviewer.

### 결과
- 커밋: `feat: /docs 에 API 설명 …`(app/api.py · 새 app/api_docs.py), `test: /openapi.json …`(새 tests/test_api_docs.py 6개).
- 계획대로 구현. 엔드포인트 7개 모두 태그 · summary · description · 응답 모델(필드마다 description · 가짜 예시), /ask 예시 질문 3개, 400 · 422 · 502 표시.
- 응답 모양: 바꾸기 전 · 후 7개 엔드포인트 JSON(latency_ms 제외)을 키 · 값까지 비교해 같음. 기존 test_api_mcp 그대로 통과.
- 로컬 uvicorn: `/docs` 200, `/openapi.json` 에서 엔드포인트별 태그 · summary · 오류 코드 확인. 브라우저 화면은 사람이 확인 필요.
- push 전 `gh auth status` 활성 계정 = aceben81.
- Draft PR #15 올림.

### AI 리뷰 1차(reviewer) — 수정 필요(🔴 0, 🟡 4)
- PR 본문이 템플릿 칸을 따르지 않음 → 템플릿 칸대로 다시 씀.
- 검증 확인 못 함(reviewer 작업 트리에 pytest · ruff 없음) → CI secrets · test(3.12) · test(3.13) 모두 pass 확인.
- `api_docs as d` 가 업로드 임시 폴더 변수 `d` 와 겹침 → 별칭 `docs` 로(`69256cf`).
- 응답 값 비교 시험 없음 → 조회 함수 결과와 값까지 비교하는 시험 추가(`3e82f09`). ai-review-log 29번 기록.

### AI 리뷰 2차 · 3차(reviewer)
- 2차(`a0cd2da`): 수정 필요(🔴 0, 🟡 1) — head 기준 CI 미확인(리뷰 때 test 잡 진행 중). 코드 변경 없이 head CI secrets · test(3.12) · test(3.13) SUCCESS 확인, PR 본문에 적음.
- 3차(`a0cd2da`): 문제 없음(🔴 0, 🟡 0) → PR Ready 로 바꿈.
- 참고: reviewer 작업 트리에는 pytest · ruff 가 없고 venv 경로 사용은 reviewer 훅이 막아, reviewer 는 CI 결과로 검증을 봤다(로컬 재현은 이 세션에서 check.sh 로 함).
- 남은 것: 사람 리뷰 · 병합, 병합 뒤 Railway `/docs` 화면 확인(사람).

검증: scripts/check.sh → CHECK_PASS


## 사람 검토
<!-- PR에서 본 것 · 고친 것(있으면 review: 커밋) -->


## AI가 정한 것
<!-- 지시에 없던 선택을 한 줄씩, 이유와 함께 -->
- 문서 문구 · 응답 모델은 `app/api_docs.py` 로 분리 — api.py 를 라우트 위주로 짧게 두려고.
- 기준 일수는 문구에 박지 않고 `Settings` 에서 읽어 넣음 — 환경변수를 바꿔도 문서가 실제 동작과 맞게.
- 422 는 FastAPI 기본 검증 오류 스키마를 두고 설명만 붙임 — 파일 칸 없음(목록)과 형식 오류(글자) 두 모양이 다 나오므로.
- `/ask` 의 `mode` 는 `Literal["live","demo"]` — 코드의 Mode 타입과 같고 JSON 값은 그대로.
