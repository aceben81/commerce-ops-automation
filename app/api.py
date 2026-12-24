"""조회·업로드용 HTTP API. 실행: uvicorn app.api:app --reload"""

import os
import tempfile
from dataclasses import asdict
from datetime import timedelta, timezone
from pathlib import Path
from typing import Annotated

from fastapi import Body, Depends, FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app import api_docs as docs
from app import assistant, queries
from app.channels.excel import ExcelFormatError, read_orders_xlsx
from app.config import get_settings
from app.db import Base, make_engine, make_session_factory
from app.jobs import current_time
from app.llm import DEMO_NOTICE, LLMError, LLMProvider, get_provider
from app.llm.fake_provider import FakeProvider
from app.services.alerts import manual_reviews
from app.services.inventory import inbound_rows, stock_report
from app.services.orders import ingest_orders

settings = get_settings()
engine = make_engine(settings.database_url)
Base.metadata.create_all(engine)
SessionLocal = make_session_factory(engine)
# 키가 없으면 가짜 응답기(데모 모드)로 돈다. 고른 공급자는 get_provider 가 로그로 남긴다
llm_provider = get_provider()

app = FastAPI(title="commerce-ops-automation", description=docs.app_description(settings), openapi_tags=docs.OPENAPI_TAGS)


def get_session():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


DB = Annotated[Session, Depends(get_session)]


def get_llm() -> LLMProvider:
    return llm_provider


LLM = Annotated[LLMProvider, Depends(get_llm)]


@app.get("/health", tags=[docs.TAG_STATUS], summary="서버 상태 확인", response_model=docs.HealthOut)
def health():
    return {"ok": True}


@app.get(
    "/orders/unshipped",
    tags=[docs.TAG_ORDERS],
    summary="미출고 주문 조회",
    description=docs.unshipped_description(settings),
    response_model=list[docs.UnshippedOrderOut],
)
def unshipped(session: DB):
    return queries.unshipped_orders(session, settings, current_time())


@app.get(
    "/shipments/delayed",
    tags=[docs.TAG_SHIPMENTS],
    summary="배송 지연(멈춘 송장) 조회",
    description=docs.delayed_description(settings),
    response_model=list[docs.DelayedShipmentOut],
)
def delayed(session: DB):
    return queries.delayed_shipments(session, settings, current_time())


@app.get(
    "/inventory/low-stock",
    tags=[docs.TAG_INVENTORY],
    summary="품절 임박 상품 조회",
    description=docs.low_stock_description(settings),
    response_model=list[docs.LowStockOut],
)
def low_stock(session: DB):
    return queries.low_stock(session, settings, current_time())


@app.get(
    "/inventory/reorder",
    tags=[docs.TAG_INVENTORY],
    summary="발주 추천 수량(계산만)",
    description=docs.reorder_description(settings),
    response_model=list[docs.ReorderOut],
)
def reorder(session: DB):
    return queries.reorder_suggestions(session, settings, current_time())


@app.post(
    "/orders/upload-xlsx",
    tags=[docs.TAG_ORDERS],
    summary="엑셀(.xlsx) 주문 올리기",
    description=docs.UPLOAD_DESCRIPTION,
    response_model=docs.UploadOut,
    responses=docs.UPLOAD_ERRORS,
)
async def upload_xlsx(file: UploadFile, session: DB):
    if not (file.filename or "").endswith(".xlsx"):
        raise HTTPException(400, ".xlsx 파일만 받습니다")
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "upload.xlsx"
        path.write_bytes(await file.read())
        try:
            orders = read_orders_xlsx(path)
        except (ExcelFormatError, ValueError) as e:
            raise HTTPException(422, str(e)) from e
    r = ingest_orders(session, orders)
    return {"created": r.created, "skipped_duplicates": r.skipped_duplicates}


@app.post(
    "/ask",
    tags=[docs.TAG_ASK],
    summary="운영 질문하기(읽기 전용 챗봇)",
    description=docs.ASK_DESCRIPTION,
    response_model=docs.AskOut,
    responses=docs.ASK_ERRORS,
)
def ask(body: Annotated[docs.AskIn, Body(openapi_examples=docs.ASK_EXAMPLES)], session: DB, llm: LLM):
    """운영 질문 챗봇. 읽기 전용 도구만 부른다. 데모 모드면 답 첫 줄에 안내를 붙인다."""
    try:
        r = assistant.run(body.question, provider=llm, session=session, settings=settings, now=current_time())
    except LLMError as e:  # 키 · 응답 본문은 담지 않는다
        raise HTTPException(502, f"LLM 호출 실패({e.kind})") from e
    answer = r.answer if r.mode == "live" else f"{DEMO_NOTICE}\n{r.answer}"
    u = r.usage
    return {
        "answer": answer,
        "mode": r.mode,
        "tools_called": r.tools_called,
        "usage": {
            "input_tokens": u.input_tokens,
            "output_tokens": u.output_tokens,
            "cache_read_input_tokens": u.cache_read_input_tokens,
        },
        "latency_ms": r.latency_ms,
    }


@app.get("/orders/manual-review", tags=[docs.TAG_ORDERS], summary="취소/배송 수동 확인 목록")
def order_manual_reviews(session: DB) -> list[dict]:
    return manual_reviews(session)


STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def dashboard_page():
    return FileResponse(STATIC / "index.html")


@app.get("/dashboard/data", tags=[docs.TAG_STATUS])
def dashboard_data(session: DB):
    now = current_time()
    delayed = queries.delayed_shipments(session, settings, now)
    stock = [
        asdict(s) for s in stock_report(session, now, settings.sales_window_days, settings.safety_days, settings.overstock_days)
    ]
    # Explicit projection: no recipient, tracking number, credentials or raw review text.
    from sqlalchemy import select

    from app.models import Order

    review_labels = {
        "CANCEL_AFTER_PICKUP": "집하 이후 취소 요청",
        "PICKUP_AFTER_CANCEL": "취소 이후 집하 확인",
        "MIGRATION_CONTRADICTION": "이관된 주문·배송 이력 불일치",
        "MIGRATION_MISSING_SHIPPED_SHIPMENT": "출고 주문의 송장 이력 누락",
        "MIGRATION_MISSING_DELIVERED_SHIPMENT": "완료 주문의 송장 이력 누락",
    }
    reviews = [
        {
            "channel": o.channel,
            "channel_order_id": o.channel_order_id,
            "days_waiting": max(0, (now - o.ordered_at).days),
            "reason": " · ".join(
                review_labels.get(reason, "취소·배송 상태 수동 확인 필요") for reason in o.review_reason.split("|")
            ),
        }
        for o in session.scalars(select(Order).where(Order.review_reason.is_not(None)).order_by(Order.id))
    ]
    groups = {
        "unshipped": queries.unshipped_orders(session, settings, now),
        "pickup": [
            {k: d[k] for k in ("channel", "channel_order_id", "days_stalled", "shipment_stage")}
            for d in delayed
            if d["delay_kind"] == "AWAITING_PICKUP"
        ],
        "delayed": [
            {k: d[k] for k in ("channel", "channel_order_id", "days_stalled", "shipment_stage")}
            for d in delayed
            if d["delay_kind"] == "IN_TRANSIT"
        ],
        "reviews": reviews,
        "stockout": [s for s in stock if s["stock"] <= 0],
        "low": [s for s in stock if s["stock"] > 0 and s["stockout_soon"]],
        "overstock": [s for s in stock if s["overstock"]],
        "reorder": [s for s in stock if s["reorder_qty"] > 0],
        "inbound": inbound_rows(session, now, True),
        "planning": stock,
        "schedules": inbound_rows(session, now),
    }
    for key in ("unshipped", "pickup", "delayed", "reviews"):
        groups[key].sort(key=lambda row: -row.get("days_waiting", row.get("days_stalled", 0)))
    return {
        "fixed_time": bool(os.getenv("DEMO_NOW")),
        "thresholds": {
            "unshipped": settings.unshipped_after_days,
            "pickup": settings.pickup_after_days,
            "delayed": settings.stalled_after_days,
        },
        "now": now.replace(tzinfo=timezone(timedelta(hours=9))).isoformat(),
        "data_mode": "샘플 출처 미확인",
        "assistant_mode": "demo",
        "groups": groups,
        "counts": {k: len(v) for k, v in groups.items()},
    }


@app.post("/dashboard/ask", response_model=docs.AskOut, tags=[docs.TAG_ASK])
def dashboard_ask(body: docs.AskIn, session: DB):
    # Never resolves the configured provider: public dashboard cannot call paid LLMs.
    return ask(body, session, FakeProvider())


@app.get("/inventory/inbound")
def inventory_inbound(session: DB, delayed_only: bool = False):
    """읽기 전용 입고 일정. 현재고는 이미 입고된 수량을 포함합니다."""
    return inbound_rows(session, current_time(), delayed_only)


@app.get("/inventory/planning")
def inventory_planning(session: DB):
    """입고 일정 미확인 여부·추천 차감량·지연량·예상 소진일 조회."""
    return [
        asdict(row)
        for row in stock_report(
            session, current_time(), settings.sales_window_days, settings.safety_days, settings.overstock_days
        )
    ]
