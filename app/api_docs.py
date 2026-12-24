"""HTTP API 의 /docs(OpenAPI) 문서: 앱 소개 · 태그 · 응답 모델 · 오류 응답.

응답 모델의 필드 이름 · 타입은 지금 응답 JSON 과 같다(모양을 바꾸지 않는다). 예시 값은 모두 가짜다.
기준값(며칠 · 안전일수)은 고정 문구로 쓰지 않고 Settings 에서 읽어 넣는다.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.config import Settings

TAG_STATUS = "상태"
TAG_ORDERS = "주문"
TAG_SHIPMENTS = "배송"
TAG_INVENTORY = "재고"
TAG_ASK = "AI 질문"

OPENAPI_TAGS = [
    {"name": TAG_STATUS, "description": "서버가 살아 있는지 확인"},
    {"name": TAG_ORDERS, "description": "오래 안 나간(미출고) 주문 조회 · 엑셀 주문 올리기"},
    {"name": TAG_SHIPMENTS, "description": "송장은 붙었는데 배송 상태가 멈춘 건 조회"},
    {"name": TAG_INVENTORY, "description": "품절 임박 상품 · 발주 추천 수량(숫자만 계산, 실제 발주는 하지 않음)"},
    {"name": TAG_ASK, "description": "운영 질문 챗봇 — 읽기 전용 조회 도구만 부른다"},
]

# 실제 API 평가 결과(README "챗봇 평가")
EVAL_URL = "https://github.com/aceben81/commerce-ops-automation#챗봇-평가eval"


def app_description(s: Settings) -> str:
    return f"""판매채널 주문 수집 → 송장 매칭 · 등록 → 미출고 · 배송 지연 알림 → 재고 알림 · 발주 추천을
자동화하는 **데모**입니다.
실제 판매채널 · 택배사 API 대신 mock 어댑터와 가짜 샘플 데이터를 사용합니다(실제 고객 정보 없음).

### 데모 모드
- **API 키 없음** — `/ask` 는 실제 AI 대신 가짜 응답기가 답합니다(답 첫 줄에 "데모 모드" 안내, `mode: "demo"`).
  실제 API 연결은 따로 확인했습니다 — 2026-12-17 Anthropic `claude-sonnet-5-5` 로 질문 30개를 평가해
  도구 선택 30/30 · 답 28/30 ([README 챗봇 평가]({EVAL_URL})).
- **켜질 때마다 샘플 데이터로 다시 만듭니다** — 올린 엑셀 주문은 다시 켜지면 사라집니다.
- **기준 시각은 `DEMO_NOW`** — 샘플 데이터가 고정 날짜라서, "오늘"은 서버 시계가 아니라 `DEMO_NOW`(GMT+9)입니다.

### 눌러 볼 순서
1. `GET /orders/unshipped` → **Try it out** → **Execute**: 오래 안 나간 주문과 기다린 날 수
2. `GET /shipments/delayed` → **Try it out** → **Execute**: 배송이 멈춘 송장
3. `POST /ask` → **Try it out** → 본문에 `{{"question": "미출고 주문 몇 건이야?"}}` → **Execute**:
   `tools_called` 에 고른 도구(`unshipped_orders`)가 나옵니다. 데모 모드라 숫자로 답하지는 않습니다.

### 지금 기준값
미출고 {s.unshipped_after_days}일 · 배송 멈춤 {s.stalled_after_days}일 ·
판매 평균 기간 {s.sales_window_days}일 · 안전일수 {s.safety_days}일
(환경변수 `UNSHIPPED_AFTER_DAYS` · `STALLED_AFTER_DAYS` · `SALES_WINDOW_DAYS` · `SAFETY_DAYS`)
"""


def unshipped_description(s: Settings) -> str:
    return (
        f"주문 후 **{s.unshipped_after_days}일 이상**(`UNSHIPPED_AFTER_DAYS`) 지났는데 송장이 없는 신규 주문을 "
        "오래된 순으로 돌려줍니다. 날 수는 기준 시각(`DEMO_NOW`)에서 주문일시를 뺀 온전한 날 수입니다. 없으면 빈 목록 `[]`."
    )


def delayed_description(s: Settings) -> str:
    return (
        f"집하 이후 마지막 상태 변화 후 **{s.stalled_after_days}일 이상**(`STALLED_AFTER_DAYS`) "
        "바뀌지 않은 건을 오래 멈춘 순으로 돌려줍니다. 상태 조회 결과가 아예 없으면 송장 등록 시각을 기준으로 봅니다"
        f'(`last_status` = "조회 결과 없음"). 미집하는 송장 발급 후 **{s.pickup_after_days}일**(`PICKUP_AFTER_DAYS`) 기준이며'
        " 배송 중 지연과 구분합니다. 없으면 빈 목록 `[]`."
    )


def low_stock_description(s: Settings) -> str:
    return (
        f"최근 **{s.sales_window_days}일**(`SALES_WINDOW_DAYS`) 하루 평균 판매량으로 볼 때 (재고 + 입고 예정)으로 버티는 날이 "
        f"**리드타임 + {s.safety_days}일**(`SAFETY_DAYS`)보다 짧은 상품입니다. "
        "취소 주문은 판매량에서 뺍니다. 없으면 빈 목록 `[]`."
    )


def reorder_description(s: Settings) -> str:
    return (
        f"발주 추천 수량 = 하루 평균 판매량 × (리드타임 + {s.safety_days}일) − 재고 − 입고 예정, 발주 단위로 올림. "
        "0보다 큰 상품만 돌려줍니다. **숫자만 계산합니다 — 실제 발주는 하지 않습니다.**"
    )


UPLOAD_DESCRIPTION = """API 가 없는 채널 · 수기 주문을 엑셀(.xlsx)로 올립니다. 첫 시트의 첫 행이 머리글입니다.

| 열 | 예 | 설명 |
|---|---|---|
| 채널 | manual | 판매채널 이름 |
| 주문번호 | M-1 | 채널 안에서의 주문번호 |
| 주문일시 | 2026-12-14T08:00:00 | 엑셀 날짜 칸 또는 ISO 형식 글자(GMT+9) |
| 수령인 | 김테스트 | |
| 우편번호 | 12345 | 5자리(앞 0이 빠지면 채움) |
| SKU | DESK-1200 | 상품 코드 |
| 수량 | 1 | 정수 |

- 한 행 = 상품 1개. 같은 (채널, 주문번호) 행은 한 주문으로 묶습니다.
- 같은 파일을 다시 올려도 이미 있는 주문은 건너뜁니다(`skipped_duplicates`) — 결과가 같습니다.
- 오류: **400** 확장자가 .xlsx 가 아님 · **422** 필수 열이 없거나 주문일시 형식 오류(어느 행인지 `detail` 에 표시)
  또는 파일 칸이 없음.
"""

ASK_DESCRIPTION = """운영 질문 챗봇. 질문에 맞는 **읽기 전용** 조회 도구(미출고 · 배송 지연 · 재고 등)만 부르고,
주문 · 채널 상태는 바꾸지 않습니다.

- `mode`: `live` = 실제 AI, `demo` = API 키가 없어 가짜 응답기가 답함(답 첫 줄에 "데모 모드" 안내).
- `tools_called`: 모델이 부른 도구 이름(부른 순서).
- `usage`: 모델 호출 토큰 합계. 데모 모드는 모두 0.
- 오류: **422** 질문이 비었거나 500자 초과 · **502** AI 호출 실패(키 · 응답 본문은 담지 않음).
"""


# ---- 응답 모델 (필드 이름 · 타입 = 지금 응답 JSON) ----


class HealthOut(BaseModel):
    ok: bool = Field(description="서버가 살아 있으면 true", examples=[True])


class UnshippedOrderOut(BaseModel):
    channel: str = Field(description="판매채널", examples=["smartstore"])
    channel_order_id: str = Field(description="채널 주문번호", examples=["2026000005"])
    ordered_at: datetime = Field(description="주문일시(GMT+9)", examples=["2026-11-18T10:00:00"])
    days_waiting: int = Field(description="주문 후 지난 날 수(기준 시각 기준)", examples=[26])


class DelayedShipmentOut(BaseModel):
    delay_kind: str = Field(description="AWAITING_PICKUP(송장 발급 후 미집하) / IN_TRANSIT(집하 이후 지연)")
    shipment_stage: str = Field(description="실제 배송 단계")
    since: datetime | None = Field(description="지연 판정 기준 시각")
    channel: str = Field(description="판매채널", examples=["coupang"])
    channel_order_id: str = Field(description="채널 주문번호", examples=["C-1001"])
    carrier: str = Field(description="택배사 코드(가짜)", examples=["DEMO"])
    tracking_no: str = Field(description="송장번호", examples=["100000000001"])
    last_status: str = Field(description='마지막 배송 상태. 조회 결과가 없으면 "조회 결과 없음"', examples=["간선상차"])
    days_stalled: int = Field(description="마지막 상태 변화(없으면 송장 등록) 후 지난 날 수", examples=[4])


class LowStockOut(BaseModel):
    sku: str = Field(description="상품 코드", examples=["SOFA-3S"])
    name: str = Field(description="상품 이름", examples=["3인 소파"])
    stock: int = Field(description="현재 재고", examples=[4])
    incoming: int = Field(description="입고 예정 수량", examples=[0])
    avg_daily_sales: float = Field(description="최근 판매 기간 하루 평균 판매량(소수 2자리)", examples=[0.25])
    days_of_cover: float | None = Field(description="현재 재고로 버티는 날 수(소수 1자리). 판매가 0이면 null", examples=[16.0])
    stockout_soon: bool = Field(description="품절 임박 여부(이 목록은 모두 true)", examples=[True])
    overstock: bool = Field(description="과재고 여부", examples=[False])
    reorder_qty: int = Field(description="발주 추천 수량(0이면 추천 없음)", examples=[6])


class ReorderOut(BaseModel):
    sku: str = Field(description="상품 코드", examples=["SOFA-3S"])
    name: str = Field(description="상품 이름", examples=["3인 소파"])
    reorder_qty: int = Field(description="발주 추천 수량(발주 단위로 올림). 실제 발주는 하지 않음", examples=[6])
    avg_daily_sales: float = Field(description="최근 판매 기간 하루 평균 판매량", examples=[0.25])
    stock: int = Field(description="현재 재고", examples=[4])
    incoming: int = Field(description="입고 예정 수량", examples=[0])


class UploadOut(BaseModel):
    created: int = Field(description="새로 저장한 주문 수", examples=[1])
    skipped_duplicates: int = Field(description="이미 있어서 건너뛴 주문 수(같은 파일을 다시 올리면 전부 여기로)", examples=[0])


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=500, description="운영 질문(1~500자)")


ASK_EXAMPLES = {
    "unshipped": {"summary": "미출고 건수", "value": {"question": "미출고 주문 몇 건이야?"}},
    "delayed": {"summary": "배송 지연", "value": {"question": "배송이 멈춘 송장 있어?"}},
    "reorder": {"summary": "발주 추천", "value": {"question": "지금 발주해야 할 상품 알려줘"}},
}


class UsageOut(BaseModel):
    input_tokens: int = Field(description="입력 토큰 합계(데모 모드 0)", examples=[0])
    output_tokens: int = Field(description="출력 토큰 합계(데모 모드 0)", examples=[0])
    cache_read_input_tokens: int = Field(description="캐시에서 읽은 입력 토큰 합계(데모 모드 0)", examples=[0])


class AskOut(BaseModel):
    answer: str = Field(
        description="답. 데모 모드면 첫 줄에 데모 안내가 붙는다",
        examples=["데모 모드 — 실제 AI 아님(API 키 미연결)\n미출고 주문 목록을 조회했습니다. 조회 결과를 기준으로 답합니다."],
    )
    mode: Literal["live", "demo"] = Field(description="live = 실제 AI, demo = 가짜 응답기(API 키 없음)", examples=["demo"])
    tools_called: list[str] = Field(description="모델이 부른 읽기 전용 도구 이름(부른 순서)", examples=[["unshipped_orders"]])
    usage: UsageOut = Field(description="모델 호출 토큰 합계")
    latency_ms: int = Field(description="질문부터 답까지 걸린 시간(밀리초)", examples=[12])


class ErrorOut(BaseModel):
    detail: str = Field(description="오류 이유", examples=[".xlsx 파일만 받습니다"])


UPLOAD_ERRORS = {
    400: {"model": ErrorOut, "description": "확장자가 .xlsx 가 아님"},
    422: {"description": "필수 열 없음 · 주문일시 형식 오류(`detail` 은 글자) 또는 파일 칸 없음(`detail` 은 목록)"},
}
ASK_ERRORS = {
    422: {"description": "질문이 비었거나 500자 초과"},
    502: {
        "model": ErrorOut,
        "description": "AI 호출 실패(키 · 응답 본문은 담지 않음)",
        "content": {"application/json": {"example": {"detail": "LLM 호출 실패(timeout)"}}},
    },
}
