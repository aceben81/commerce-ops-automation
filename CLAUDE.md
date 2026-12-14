# CLAUDE.md — 이 저장소에서 AI(Claude Code)가 지키는 작업 규칙

## 프로젝트
판매채널 주문 수집 → 송장 매칭·등록 → 미출고/배송지연 알림 → 재고 알림·발주 추천을 자동화하는 데모.
실제 판매채널·택배사 API 대신 mock 어댑터와 가짜 샘플 데이터를 쓴다.

## 구조
- `app/channels/` 판매채널 어댑터. 채널별 차이는 여기 안에서만 처리하고 밖으로는 `CommonOrder`만 내보낸다.
- `app/services/` 업무 로직(주문 저장, 송장, 알림 판정, 재고). DB 세션과 `now`를 인자로 받는다(시간을 직접 읽지 않는다).
- `app/jobs.py` 매일 실행 작업, `app/api.py` HTTP API, `mcp_server/` 읽기 전용 MCP 서버.
- `migrations/` Alembic. `scripts/make_sample_data.py` 가 `sample_data/` 를 만든다.

## 반드시 지킬 것
1. **비밀정보 금지**: API 키, 웹훅 URL, 비밀번호, `.env` 를 커밋하지 않는다. 설정은 환경변수로만 받는다.
   `.mcp.json` 에도 값을 쓰지 않고 `${ENV}` 참조만 쓴다.
2. **실제 데이터 금지**: 고객 이름·전화·주소, 실제 회사 코드·상품명을 넣지 않는다. 샘플은 `scripts/make_sample_data.py` 로만 만든다.
3. **DB 변경 전 백업**: 스키마 변경은 Alembic 마이그레이션으로만 한다. 운영 DB에 적용하기 전에 백업(mysqldump 또는 RDS 스냅샷)을
   먼저 만들고, `alembic upgrade` → `alembic check` → `alembic downgrade -1` 이 되는지 로컬 MySQL에서 확인한다.
4. **멱등성 유지**: 같은 주문·송장을 여러 번 넣어도 결과가 같아야 한다. 이를 깨는 변경은 하지 않는다.
5. **덮어쓰지 않기**: 이미 송장이 붙은 주문에 다른 송장이 들어오면 덮어쓰지 말고 충돌로 보고한다.
6. **외부 발송 기능은 읽기/추천까지만**: 발주 추천은 숫자만 계산한다. 실제 발주·채널 상태 변경을 자동으로 하는 코드는
   사람이 승인하는 단계 없이 추가하지 않는다.

## 테스트 범위
- 변경한 모듈의 테스트를 먼저 돌리고(`pytest tests/test_xxx.py -q`), 커밋 전에 전체 `pytest -q` 와 `ruff check . && ruff format --check .`.
- 업무 규칙(기준일, 경계값, 중복, 재시도)을 바꾸면 그 규칙의 경계 테스트를 같이 고친다. 테스트를 지우거나 skip 해서 통과시키지 않는다.
- 시간 관련 로직은 `now` 를 주입해 고정 시각으로 테스트한다. 기준 시각은 한국 시간(naive)이다.

## 커밋 규칙
- 한 커밋에 한 가지 목적. 메시지는 `feat: / fix: / test: / docs: / chore:` + 한국어 요약.
- 커밋 전 `git diff --staged` 로 비밀정보·실제 데이터가 없는지 확인한다.
- AI가 만든 코드에서 문제를 찾아 고친 경우 `docs/ai-review-log.md` 에 기록한다.
