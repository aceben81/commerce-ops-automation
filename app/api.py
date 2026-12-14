"""조회·업로드용 HTTP API. 실행: uvicorn app.api:app --reload"""

import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import assistant, queries
from app.channels.excel import ExcelFormatError, read_orders_xlsx
from app.config import get_settings
from app.db import Base, make_engine, make_session_factory
from app.jobs import current_time
from app.llm import DEMO_NOTICE, LLMError, LLMProvider, get_provider
from app.services.orders import ingest_orders

settings = get_settings()
engine = make_engine(settings.database_url)
Base.metadata.create_all(engine)
SessionLocal = make_session_factory(engine)
# 키가 없으면 가짜 응답기(데모 모드)로 돈다. 고른 공급자는 get_provider 가 로그로 남긴다
llm_provider = get_provider()

app = FastAPI(title="commerce-ops-automation", description="주문 수집 · 송장 · 미출고 알림 · 재고 알림 데모")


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


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/orders/unshipped")
def unshipped(session: DB):
    return queries.unshipped_orders(session, settings, current_time())


@app.get("/shipments/delayed")
def delayed(session: DB):
    return queries.delayed_shipments(session, settings, current_time())


@app.get("/inventory/low-stock")
def low_stock(session: DB):
    return queries.low_stock(session, settings, current_time())


@app.get("/inventory/reorder")
def reorder(session: DB):
    return queries.reorder_suggestions(session, settings, current_time())


@app.post("/orders/upload-xlsx")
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


@app.post("/ask")
def ask(body: AskIn, session: DB, llm: LLM):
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
