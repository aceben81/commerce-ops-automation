# 3PL 확장 설계 제안

**문서 제안이며 아래 테이블·제약·권한·처리 흐름은 아직 구현하지 않았습니다.** 현재 구현 근거는 [models.py](../app/models.py)와 [0004 이관](../migrations/versions/0004_inbound_schedules.py)입니다. 현재 실행 구조는 [기존 구성](architecture.md)을 참고합니다.

| 구분 | 현재 구현 | 제안 범위 |
|---|---|---|
| 소유 범위 | 화주·채널 계정·창고 없음 | 화주별 상품/주문, 채널 계정별 수집, 창고별 재고 |
| 출고 | 주문당 송장 최대 1 개 | 주문행 수량을 여러 출고행으로 배분, 부분 출고·반품 |
| 입고 | SKU 별 복수 일정·누적 완료량, 재고 자동 변경 없음 | 입고행·검수 이벤트·수불과 잔량 대조 |
| 재고 | 상품의 현재고/legacy 입고예정 | 화주·창고·상품별 수불/예약/보류·가용량 |
| 정산 | 없음 | 작업/보관/반품 근거 이벤트와 중복 없는 정산 |
| AI | 읽기 전용 도구와 모의 응답 | 서버가 화주·창고 범위를 강제하는 읽기 전용 조회 |

핵심 선택은 다음과 같습니다.

- 화주 소유 데이터에 `tenant_id`를 두고 모든 참조를 화주 포함 복합 FK 로 묶습니다. ID 만 숨기거나 앱 필터에 의존하면 다른 화주 ID 를 전달하는 실수를 막기 어렵습니다.
- 주문·출고·택배 운송을 분리합니다. 하나의 주문을 여러 창고/일정으로 나누거나 여러 주문을 한 박스로 합치는 경우를 수량 배분 행으로 표현합니다.
- 재고 수불과 정산 근거는 불변 이벤트로 저장합니다. 수정은 취소/역분개 이벤트로 표현해 재전송·재계산을 대조할 수 있게 합니다.
- 공유 창고는 물리 시설이고 재고 소유자는 화주입니다. 초기에는 승인된 화주-창고 연결만 허용하고 다른 화주의 재고를 대신 쓰지 않습니다.
- 실제 발주·채널 변경·외부 발송은 사람 승인 후 전용 실행 경로만 허용합니다. AI 가 승인하거나 실행 토큰을 만들지 않습니다.

## 시스템 구성 제안

```mermaid
flowchart LR
    Channel[채널 계정별 어댑터] --> Inbox[수신 이벤트함]
    Hook[창고와 택배 웹훅] --> Inbox
    Inbox --> Worker[중복 및 버전 검사 워커]
    User[운영자와 화주 사용자] --> API[인증 및 권한 범위 API]
    API --> Domain[주문 입고 출고 재고 정산 서비스]
    Worker --> Domain
    Domain --> DB[(화주 복합 키 DB)]
    Domain --> Outbox[트랜잭션 발신함]
    Outbox --> Approval[사람 승인과 실행 워커]
    Approval --> External[외부 변경과 알림]
    AI[AI 및 읽기 전용 MCP] --> API
    Batch[화주 범위 배치] --> API
```

단일 DB·도메인 서비스로 시작하는 제안입니다. 분산 서비스 전환은 처리량과 운영 근거가 생겼을 때 검토합니다. 수신 이벤트함은 입력 원문 보관 정책을 적용하고, 발신함은 승인된 대상·내용 해시·목적·만료를 포함합니다.

## 기존 키 → 제안 키

아래 `UQ`는 UNIQUE, `PK`는 기본 키입니다. 제안 ID 는 내부 대체 키이며 외부 번호를 PK 로 쓰지 않습니다.

| 현재 키·제약 | 현재 유일 범위 | 제안 키·제약 |
|---|---|---|
| `Product.sku` PK | 전체 저장소에서 SKU 유일 | Product PK `(tenant_id, product_id)`, UQ `(tenant_id, sku)` |
| Order UQ `(channel, channel_order_id)` | 계정 구분 없는 채널+주문번호 | ChannelAccount PK `(tenant_id, account_id)`, Order UQ `(tenant_id, account_id, external_order_no)` |
| `OrderItem.id`, `order_id` FK | 주문행 ID 전역, 주문 소유 범위 없음 | OrderLine PK `(tenant_id, line_id)`, FK `(tenant_id, order_id)`, FK `(tenant_id, product_id)`, UQ `(tenant_id, order_id, external_line_key)` |
| `InboundSchedule.reference` UQ | 전체에서 참조 유일, SKU FK | Inbound UQ `(tenant_id, source_account_id, external_reference)`, InboundLine UQ `(tenant_id, inbound_id, external_line_key)` |
| NoticeDraft UQ `(channel, channel_order_id)` | 주문별 초안 하나, 주문 FK 없음 | Draft FK `(tenant_id, order_id)`, UQ `(tenant_id, order_id, purpose, revision)`; 활성 버전 단일 선택은 잠금으로 검사 |
| Shipment `order_id` UQ | 한 주문에 최대 송장 1 개, 반대 방향도 한 주문 | Fulfillment/Allocation 으로 다대다 분리; 운송행은 여러 출고행을 담을 수 있음 |
| Shipment UQ `(carrier, tracking_no)` | 택배사가 다르면 동일 번호 가능, 동일 택배사에서는 재사용 불가 | 아래 운송 등록 정책 적용. tenant 만 추가해 같은 송장을 여러 화주가 소유하게 만들지 않음 |
| Product `stock`, `incoming` | 상품 전체 합계, 창고 없음 | Balance PK `(tenant_id, warehouse_id, product_id)`, legacy incoming 은 이관 참고값 |

ChannelAccount 의 인증 공급자 계정 식별자는 승인된 연동 레지스트리에서 중복 연결을 막습니다. 같은 외부 계정을 여러 화주에게 임의로 연결하지 않습니다. 입고의 수기 입력도 명시적 내부 source_account 를 사용하여 NULL 때문에 유일 제약이 빠지지 않게 합니다.

### 참조 차단 규칙

- 화주 자식 테이블의 PK 와 참조 대상 UNIQUE 키에는 `tenant_id`가 포함됩니다. `(tenant_id, order_id)` 등 복합 FK 가 있어 다른 화주의 ID 가 들어오면 DB 도 거부해야 합니다.
- TenantWarehouse PK `(tenant_id, warehouse_id)`는 허용 창고를 나타냅니다. Balance·Inbound·Fulfillment 는 이 키를 참조합니다. 상품 참조도 `(tenant_id, product_id)`로 제한합니다.
- Allocation 은 동일 tenant 의 OrderLine·Fulfillment 를 각각 참조하고, Reservation 은 Allocation 과 Balance 의 동일 tenant/product/warehouse 조합을 참조합니다. 허용되는 조합에 UNIQUE 후보 키를 먼저 정의한 뒤 복합 FK 로 연결합니다. 실제 DDL 작성 시 각 후보 키와 FK 열 순서를 검증해야 합니다.
- 공유 물리 창고의 전역 ID 는 있어도, 업무 요청에는 사용자에게 허용된 TenantWarehouse 만 사용합니다. 운영자 교차 화주 작업도 서버가 단일 화주 컨텍스트를 명시적으로 선택하고 감사 기록을 남깁니다.

## 주문·출고·반품 ERD

도식의 연결은 개념 관계입니다. 아래 표의 복합 FK·유일 제약·수량 잠금 규칙을 함께 적용해야 하며 Mermaid 자체가 DDL 을 보장하지 않습니다.

```mermaid
erDiagram
    TENANT ||--o{ CHANNEL_ACCOUNT : owns
    CHANNEL_ACCOUNT ||--o{ SALES_ORDER : collects
    SALES_ORDER ||--|{ ORDER_LINE : contains
    ORDER_LINE ||--o{ ALLOCATION : allocates
    FULFILLMENT ||--o{ ALLOCATION : contains
    TENANT_WAREHOUSE ||--o{ FULFILLMENT : ships
    FULFILLMENT ||--o{ PARCEL : packs
    PARCEL ||--o{ PARCEL_LINE : contains
    ALLOCATION ||--o{ PARCEL_LINE : packs
    ORDER_LINE ||--o{ CANCEL_EVENT : cancels
    PARCEL_LINE ||--o{ RETURN_LINE : returns
    RETURN_CASE ||--|{ RETURN_LINE : contains
    SALES_ORDER ||--o{ DRAFT : drafts
```

| 요소 | 주요 제약 |
|---|---|
| OrderLine | 양의 주문수량. 취소는 미출고 잔량 이내이며 출고 이력은 지우지 않음 |
| Allocation | 양의 배분량. 미출고 배분+출고+취소 ≤ 주문수량을 부모 행 잠금으로 검사 |
| ParcelLine | 배분량 이내의 양의 포장량. 박스별 추적, 확정 출고만 출고수량으로 전환 |
| ReturnLine | 원래 ParcelLine FK, 승인 반품 합계 ≤ 원 출고량. 반품과 취소 분리 |

### 포장 부모 일치와 수량 보존

ParcelLine 에는 `tenant_id`, `fulfillment_id`, `parcel_id`, `allocation_id`를 함께 저장합니다. 다음 후보 키와 복합 FK 를 모두 둡니다.

| 부모 후보 키 | 자식 FK |
|---|---|
| Parcel UQ `(tenant_id, fulfillment_id, parcel_id)` | ParcelLine `(tenant_id, fulfillment_id, parcel_id)` |
| Allocation UQ `(tenant_id, fulfillment_id, allocation_id)` | ParcelLine `(tenant_id, fulfillment_id, allocation_id)` |

Parcel 과 Allocation 은 각각 `(tenant_id, fulfillment_id)`로 Fulfillment 를 참조합니다. ParcelLine 의 같은 fulfillment_id 가 두 FK 에 동시에 들어가므로, 화주 A 의 F1 소속 박스 P1 에 같은 화주 A 의 F2 소속 배분 L2 를 연결하면 두 번째 FK 가 거부합니다. fulfillment_id 를 F2 로 바꾸면 첫 번째 FK 가 거부합니다. 화주 B 의 박스/배분을 섞는 경우도 tenant_id 를 포함한 FK 가 거부해야 합니다. ERD 의 Fulfillment→Parcel/Allocation 과 두 부모→ParcelLine 관계는 이 제약을 함께 뜻합니다.

여러 박스에 나누어 포장하더라도 `활성 포장량 + 확정 출고 포장량 ≤ 배분량`을 지킵니다. 예를 들어 배분 5 개에 P1 3 개를 포장하면 P2 에는 최대 2 개만 추가할 수 있습니다. 두 작업자가 각각 3 개를 동시에 포장할 때는 같은 Allocation 행 잠금을 먼저 잡고 유효 ParcelLine 합계 확인과 삽입을 한 트랜잭션에서 처리해 합계 6 개를 막습니다. 여러 배분을 잠글 때는 ID 순서를 고정합니다.

포장 취소는 해당 ParcelLine 을 실효 처리해 활성 합계에서 한 번만 해제합니다. 배분·예약도 함께 취소한다면 동일 트랜잭션에서 상태와 예약을 갱신합니다. 박스 재포장만 하는 경우 예약은 유지합니다. 이미 확정 출고된 포장량은 포장 취소로 해제하지 않고 반품/역처리 승인으로 관리합니다. 포장·취소 요청의 UQ `(tenant_id, source_account_id, request_id)`와 요청 내용 해시를 저장하여 재전송은 같은 결과만 반환하고, 같은 키로 다른 수량이 오면 충돌 처리합니다. 재전송이 포장량이나 해제량을 중복 반영해서는 안 됩니다.

분할 예시는 주문 10 개, 취소 2, 출고 3 과 4, 미출고 1 로 `10 = 2 + 3 + 4 + 1`입니다. 출고 7 개 중 반품 2 개라면 출고 이력 7 은 유지하고 반품 2·고객 보유 5 로 구분합니다. 미출고 1 을 예약했다면 추가 배분 여지는 0 입니다. 창고 이동이나 해제는 기존 배분을 해제하고 같은 트랜잭션에서 새로 배분합니다.

출고된 상품의 취소 요청은 자동 취소하지 않고 반품/배송 중지 수동 확인으로 넘깁니다. 반품 접수·도착·검품·양품 복귀·불량 격리를 구분하며 접수만으로 재고를 늘리지 않습니다. 동시 반품 신청의 합계는 원 ParcelLine 잠금 안에서 검사합니다.

### 운송장 충돌·재사용

초기안은 전체 레지스트리 CarrierLabel 에 UQ `(carrier_service_id, normalized_tracking_no)`를 두고 재사용을 거부해 사람이 확인합니다. 화주별 번호 중복 허용은 오등록 시 다른 화주의 추적 정보를 읽을 위험이 있습니다. 정규화는 계약별로 고정하며 선행 0 을 유지합니다. 다른 번호로 덮어쓰지 않고 기존 라벨 실효·신규 발행 이력을 남깁니다.

공유 계약의 합포장도 초기에는 같은 tenant 의 Parcel 로 제한합니다. CarrierLabel 에 tenant 포함 후보 키를 정의해 Parcel 이 복합 FK 로 참조하며 전체 UQ 는 별도로 유지합니다. 번호만으로 추적 결과를 반환하지 않고 권한 있는 Parcel 의 소유 관계를 확인합니다.

대안은 계약 계정+발행 세대를 키로 하여 택배사의 번호 재사용을 허용하는 방식입니다. 다만 발행 세대 없는 웹훅은 귀속을 확정할 수 없으며 시각 추측은 위험합니다. 공식 식별자와 기간으로 대조할 수 없는 알림은 격리하고 구현 전 계약·재사용 주기를 정합니다. 옛 번호를 단순 삭제해 재사용하지 않습니다.

## 입고·재고·예약 ERD

```mermaid
erDiagram
    TENANT ||--o{ PRODUCT : owns
    TENANT ||--o{ TENANT_WAREHOUSE : permits
    WAREHOUSE ||--o{ TENANT_WAREHOUSE : hosts
    TENANT_WAREHOUSE ||--o{ INBOUND : receives
    INBOUND ||--|{ INBOUND_LINE : contains
    PRODUCT ||--o{ INBOUND_LINE : expects
    INBOUND_LINE ||--o{ RECEIPT_EVENT : receives
    RECEIPT_EVENT ||--o{ STOCK_MOVEMENT : posts
    PRODUCT ||--o{ BALANCE : stocks
    TENANT_WAREHOUSE ||--o{ BALANCE : holds
    BALANCE ||--o{ STOCK_MOVEMENT : records
    BALANCE ||--o{ RESERVATION : reserves
    ALLOCATION ||--o{ RESERVATION : requires
```

Balance 는 `(tenant, warehouse, product)` 단위로 `on_hand = available + reserved + hold`입니다. hold 는 검품·불량·반품 격리이며 배분 대상이 아닙니다. reserved 는 on_hand 에 포함된 예약 수량이며, 예약만으로 실제 재고가 줄어들지는 않습니다. 로케이션·로트·유효기간은 후속 설계에서 별도 재고 구분으로 다루고 이 등식의 단위를 명확히 유지합니다.

StockMovement 는 입고·출고·반품 양품 복귀·격리·재고조정·창고 이동을 불변 행으로 기록합니다. 예약/해제는 예약 이벤트와 Balance.reserved 를 동시에 갱신하고 물리 입출고와 구분합니다. 창고 이동은 출고·운송중·수령을 연결하며 미수령 물량을 양쪽 창고에 중복 집계하지 않습니다.

입고 예정 10 개에 수령 이벤트 3 과 4 가 오면 수령 7·잔량 3 입니다. 같은 4 개 이벤트를 재전송해도 잔량 3 입니다. 수령합계+취소잔량 ≤ 예정량을 InboundLine 잠금 하에 검사합니다. 초과 입고는 자동 합산하지 않고 차이 보류로 처리합니다. 정정은 원 수령을 참조하는 역이벤트로 남기고 누계를 덮어쓰지 않습니다. 수령 UQ `(tenant_id, source_account_id, external_event_id)`와 행 잠금을 함께 사용합니다.

StockMovement 는 UQ `(tenant_id, source_event_id, movement_component)`로 한 이벤트의 동일 수불 효과가 두 번 기록되지 않게 합니다. 시작 잔고·창고 이동의 양쪽 행에도 고정된 component 를 부여합니다.

현재 received_quantity 는 이미 현재고에 포함된 완료량입니다. 이관하면서 수령 이벤트로 다시 현재고에 더하면 안 됩니다. 과거 이력은 참고 스냅샷, 시작 재고는 한 번만 기록하는 시작 잔고 이벤트로 만들고 중복 합산을 대조합니다.

## 작업 요금·보관료·반품료 ERD

```mermaid
erDiagram
    TENANT ||--o{ RATE_PLAN : contracts
    RATE_PLAN ||--|{ RATE_VERSION : versions
    TENANT ||--o{ BILLABLE_EVENT : incurs
    BILLABLE_EVENT ||--o| CHARGE : charges
    RATE_VERSION ||--o{ CHARGE : prices
    INVOICE ||--o{ INVOICE_LINE : contains
    CHARGE ||--o| INVOICE_LINE : settles
    CHARGE ||--o{ CREDIT : reverses
```

**조정 관계:** BillableEvent 동일 테이블의 자기참조입니다. 이벤트별 원본은 0..1개이며 일반 이벤트는 원본이 없고 조정 이벤트는 원본 1개를 필수로 참조합니다. 원본별 조정 이벤트는 0..N개입니다. `(tenant_id, original_event_id)` 복합 FK로 동일 화주의 원본만 연결하며, 조정은 원본 Charge도 동일 화주 복합 FK로 참조합니다. 별도 테이블은 추가하지 않습니다. 이벤트별 최초 Charge 0..1개 규칙은 조정 이벤트에도 동일하게 적용합니다.

출고 작업은 확정 Parcel/작업 이벤트, 반품은 검품 완료 이벤트, 보관은 KST 업무일 종료 시 창고별 스냅샷을 근거로 합니다. 단가 버전·과금 단위·통화·세금·반올림·근거량을 Charge 에 고정하며 재계산으로 과거 청구액을 덮어쓰지 않습니다.

- BillableEvent UQ `(tenant_id, source_type, source_event_id, fee_kind)`. 보관은 날짜·창고·과금 재고 구분을 포함한 안정된 source_event_id 를 발급합니다.
- 이벤트 하나에는 요금 종류 하나만 둡니다. Charge 에는 fee_kind 를 중복 저장하지 않고 BillableEvent 에서 조회합니다. Charge UQ `(tenant_id, billable_event_id)`로 이벤트당 최초 Charge 는 0..1 개입니다. 소급 요율 조정은 위 조정 관계에 따라 별도 BillableEvent 로 기록하고 고유한 원천 참조로 재처리 중복을 막습니다.
- InvoiceLine UQ `(tenant_id, charge_id)`로 확정 청구 중복 배정을 막습니다. 재발행은 같은 Charge 를 새 청구행으로 복제하지 않고 문서 버전/재발행 참조로 원 청구행을 가리킵니다. 발행 후 취소는 Credit/조정 청구로 상쇄하며 청구행 삭제로 재과금하지 않습니다. 모든 참조에 tenant 복합 FK 를 적용합니다. Credit 은 UQ `(tenant_id, external_credit_reference)`로 재시도 중복을 막고 원 Charge 잠금 안에서 누적 상쇄량을 검증합니다. 일반 취소 Credit 은 원 청구액을 넘지 않으며 별도 손해 조정은 독립 승인 이벤트로 다룹니다.
- 가상 요금 예시는 출고 작업 2 건×100=200, 보관 10 단위×3 일×2=60, 반품 검품 1 건×50=50 으로 세전 310 입니다. 날짜별 보관 스냅샷은 별도 이벤트입니다. 재실행해도 310 이며 반품검품 Credit 50 확정 시 순액 260 입니다. 세금·반올림 계약은 미결입니다.

## 두 화주·같은 번호의 검산

가상 화주 A/B 가 모두 SKU `SKU-1`과 외부 주문번호 `ORD-1`을 사용합니다. A 의 채널계정 CA 와 B 의 채널계정 CB 는 다른 tenant 소유입니다. `(A, CA, ORD-1)`과 `(B, CB, ORD-1)`은 별도 주문이고 `(A, SKU-1)`과 `(B, SKU-1)`도 별도 상품입니다.

| 소유/창고 | 시작 현재고 | 입고 | 출고 | 가용 | 예약 | 보류 | 끝 현재고 |
|---|---:|---:|---:|---:|---:|---:|---:|
| A/W1 | 10 | 7 | 3 | 11 | 2 | 1 | 14 |
| B/W1 | 5 | 0 | 2 | 2 | 1 | 0 | 3 |

A 는 `10+7−3=14=11+2+1`, B 는 `5−2=3=2+1+0`입니다. A 의 주문 10 은 위 출고 검산처럼 나눌 수 있으며 A/W2 에서 4 출고한 물량은 A/W1 수불에 넣지 않습니다. A/W2 의 해당 출고 전 재고 4·후 재고 0 을 별도로 검증합니다. A/W1 예약 2 는 예시 주문의 미출고 1 과 다른 주문의 예약 1 로 구성됩니다. 반품 2 는 아직 검품 전이라 이 표의 현재고에는 포함하지 않았습니다. 같은 W1 이어도 B 의 부족을 A 의 가용재고로 채우지 않습니다. `(B, A의 order_id)` 등 교차 참조는 FK 와 서비스 권한 검사에서 모두 실패해야 합니다.

## 권한·비밀정보·비동기 처리

인증 주체와 화주 멤버십, 역할, 허용 창고를 서버가 조회해 Scope 를 만듭니다. 클라이언트/LLM 의 tenant 인자를 권한으로 신뢰하지 않습니다. 화주는 자기 범위만, 창고 작업자는 할당 창고의 필요한 작업만, 정산 담당자는 허용 화주의 요금만 조회합니다. 플랫폼 관리자 조회는 명시적 화주 전환·목적·감사 기록이 필요합니다.

채널/창고/택배 비밀은 코드·DB 업무행·도구 결과에 넣지 않고 비밀 저장소 참조로 관리합니다. 화주/계정별 자격 증명과 최소 권한을 사용하며 회전·폐기 후 재시도 동작을 정합니다. 고객 연락처는 별도 접근 통제와 가림·보관기간을 적용합니다. 예외·평가·알림에 원문 비밀/고객값을 기록하지 않습니다.

| 실행 경로 | 서버 강제 방식 | 차단 시험 제안 |
|---|---|---|
| API | Scope 를 필수 서비스 인자, 모든 SQL 에 tenant/창고 조건, 복합 FK | 다른 화주 ID·같은 외부번호·직접 리소스 조회 거부 |
| AI/MCP | 도구 생성 시 인증 Scope 고정, 도구 결과 가림·행수 제한 | 프롬프트/도구 입력의 tenant 변경·원문 개인정보 요구 거부 |
| 배치 | 서버가 활성 화주별 Scope 생성, 계정별 커서·잠금 | 전 화주 fallback 금지, 한 화주 실패가 다른 커서 오염 못 함 |
| 알림/발신함 | tenant 별 목적지 참조·템플릿·승인·범위 재검사 | A 결과가 B 목적지로 나가면 차단, 승인 후 내용 변경·만료 거부 |
| 정산 | tenant/기간 Scope, 이벤트·Charge 유일 제약 | 동시 청구·재실행·같은 이벤트 재전송의 이중 청구 차단 |

웹훅은 검증된 연동 계정에서 tenant 를 결정합니다. 입력 tenant 값은 무시합니다. 이벤트 ID 중복은 payload 해시까지 비교해 동일하면 재처리하지 않고, 같은 ID/다른내용은 격리합니다. 단순 수신 시각 대신 공급자 버전/확정 상태를 비교하며 역순 이벤트가 배송완료를 집하로 되돌리게 하지 않습니다. 순번이 없으면 원천 재조회 또는 수동 확인으로 넘기고 수량 변경을 추측하지 않습니다.

수신 기록·업무 변경·발신함 삽입은 한 DB 트랜잭션으로 커밋합니다. 상품/주문행/입고행 잠금은 일관된 순서로 잡고, 수량 조건 검사와 갱신을 분리하지 않습니다. 데드락 재시도는 같은 멱등 키로 수행합니다. 외부 호출은 커밋 후 워커가 처리하며 재시도에도 같은 실행 키를 사용합니다. 외부 시스템이 멱등 키나 조회로 결과 확인을 지원하지 않으면 타임아웃 뒤 무조건 재발송하지 않고 불명 상태로 보류합니다. ‘정확히 한 번 전달’을 가정하지 않습니다.

## 단계 전환·검증·롤백

1. 운영 적용 전 별도 백업과 복구 시험을 준비합니다. 기존 데이터는 승인된 기본 화주 T0·창고 W0·채널별 기본 계정에 매핑하되 실제 소유자 확인 전 임의 분할하지 않습니다.
2. 새 키/매핑을 추가하고 현재 PK→새 tenant/ID 대응표를 불변 보존합니다. 기존 송장·초안은 같은 주문에 귀속하며 초안의 채널/번호와 실제 주문이 일치하지 않으면 격리합니다. 입고 참조는 기존 유일값을 보존하고 명시적 기본 source 계정을 붙입니다.
3. 과거 주문행에 외부 행키가 없으면 기존 OrderItem.id 기반의 안정 이관키를 만듭니다. 현재 수량·입고 완료량을 시작 잔고와 참고 이력으로 이관하고 이미 받은 수량을 다시 입고하지 않습니다.
4. 격리 DB 에서 주문/상품/송장/초안/입고 건수·합계·취소상태·소유권·참조 누락을 대조합니다. 창고별 시작현재고 합은 기존 Product.stock, 미입고 잔량은 기존 서비스 기준과 비교합니다. legacy incoming 은 일정 이력이 없는 상품만 미확인으로 보존합니다. 입고일·추천 0 경계와 Fraction 정밀도를 유지합니다.
5. 읽기 shadow 비교 후 화주별 작은 범위로 전환합니다. 쓰기 주체는 단계마다 하나만 유지하며 신규 이벤트 ID/워터마크와 대조 로그를 기록합니다. 예약+출고+취소 수량 보존, 수불 합계, 재전송/동시성, 다른 화주 참조 거부, 이중 정산을 차단 시험합니다.
6. 분할 출고 전에는 기능 중지·새 쓰기 중단·매핑/시작 잔고 확인 후 이전 읽기 경로로 되돌릴 수 있습니다. 백업 시점 이후 이벤트의 재적용 대상을 별도로 확정합니다. 단순 downgrade 가 이벤트를 보존한다고 가정하지 않습니다.
7. 분할 출고·다중 창고·정산 이후에는 기존 주문당송장 1 구조로 무손실 복원이 불가능합니다. 새 데이터 보존·발신 중지·수동 정리 또는 전진 수정이 우선입니다. 송장을 임의로 하나 선택하거나 분할 수량을 버리는 롤백은 금지합니다. 0004 자체 downgrade 도 입고 상세를 삭제하므로 백업 없이 수행하지 않습니다.

미결 사항은 운송장 재사용 식별 계약, 화주별 역할·보관기간, 로케이션/로트 필요성, 요금 단위·세금·반올림·마감시각, 반품 과입고 처리와 승인 담당입니다. 이 문서는 구현·운영 보안 검증이나 실제 3PL 연동 완료를 뜻하지 않습니다.
