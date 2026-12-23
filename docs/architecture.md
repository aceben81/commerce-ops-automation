# 구성

```mermaid
flowchart LR
    subgraph 판매채널
        SS[스마트스토어 mock]
        CP[쿠팡 mock]
        XL[엑셀 업로드]
    end
    SS & CP --> AD[채널 어댑터<br/>CommonOrder로 변환]
    XL --> AD
    AD --> DB[(MySQL<br/>orders · items · shipments · products)]
    INV[송장 CSV<br/>주문번호·택배사·운송장] --> M[송장 매칭]
    M --> DB
    M --> REG[채널에 송장 등록<br/>재시도 3회]
    TR[배송조회<br/>TrackingClient] --> DB
    DB --> J[매일 작업<br/>미출고·지연·재고 판정]
    J --> SL[Slack 알림]
    DB --> API[FastAPI]
    DB --> MCP[MCP 서버<br/>읽기 전용]
```

## 판정 규칙

| 알림 | 조건 | 설정 |
|---|---|---|
| 미출고 | 주문 후 N일 경과, 송장 없음, 상태 NEW | `UNSHIPPED_AFTER_DAYS` (기본 2) |
| 배송 지연 | 송장 있음, 배송완료 아님, 마지막 상태 변화(없으면 송장 매칭 시각) 후 N일 | `STALLED_AFTER_DAYS` (기본 3) |
| 품절 임박 | (재고 + 입고예정) ÷ 하루 평균 판매 < 리드타임 + 안전일수 | `SAFETY_DAYS` (기본 7) |
| 과재고 | 재고 ÷ 하루 평균 판매 > N일, 또는 최근 판매 0인데 재고 있음 | `OVERSTOCK_DAYS` (기본 120) |
| 발주 추천 | 평균 판매 × (리드타임 + 안전일수) − 재고 − 입고예정, 발주 단위로 올림 | `SALES_WINDOW_DAYS` (기본 28) |

## 멱등성과 실패 처리

- 주문: `(channel, channel_order_id)` UNIQUE. 같은 주문을 다시 받으면 건너뛴다.
- 송장: 주문당 1개, `(carrier, tracking_no)` UNIQUE. 다른 송장이 들어오면 덮어쓰지 않고 충돌로 알린다.
- 송장 등록: 재시도 가능한 오류는 다음 실행에서 다시 시도, 3회 실패 또는 재시도 불가 오류는 알림으로 넘긴다.

## 확장 설계 제안

현재 구현과 구분한 [3PL 확장 설계 제안과 ERD](3pl-architecture.md)를 참고합니다.
