---
name: add-channel-adapter
description: 새 판매채널(예 11번가, 자사몰) 주문 수집·송장 등록 어댑터를 추가할 때 사용
---

# 새 판매채널 어댑터 추가

1. 채널 응답 예시를 **가짜 데이터로** `sample_data/<channel>_orders.json` 에 만든다. 실제 주문 응답을 붙여 넣지 않는다.
2. `app/channels/<channel>.py` 에 `ChannelAdapter` 를 상속한 클래스를 만든다.
   - `name` 은 소문자 영문 (DB `orders.channel` 값이 된다)
   - `fetch_orders(since)` 는 `CommonOrder` 리스트만 반환. 채널 고유 필드는 여기서 버리거나 변환한다.
   - 시간은 한국 시간 naive `datetime` 으로 맞춘다 (타임존 오프셋이 있으면 KST로 바꾼 뒤 tzinfo 제거).
   - `register_invoice` 실패는 `ChannelError(message, retryable=...)` 로 올린다. 4xx 성격(취소된 주문 등)은 `retryable=False`.
   - 인증 정보는 생성자 인자로 받고, 값은 환경변수에서 읽는다.
3. `app/demo.py` 또는 실행 구성에 어댑터를 등록한다.
4. 테스트 추가 (`tests/test_channels.py`):
   - 반환값이 모두 `CommonOrder` 이고 `channel == name`
   - `since` 필터
   - 상품 여러 개 주문, 우편번호 형식, 시간 변환
   - 송장 등록 재시도/포기 동작
5. `pytest -q`, `ruff check .` 통과 확인. README의 지원 채널 표를 고친다.
