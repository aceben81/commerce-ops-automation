"""조회·업로드용 HTTP API. 실행: uvicorn app.api:app --reload"""

import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app import queries
from app.channels.excel import ExcelFormatError, read_orders_xlsx
from app.config import get_settings
from app.db import Base, make_engine, make_session_factory
from app.jobs import current_time
from app.services.orders import ingest_orders

settings = get_settings()
engine = make_engine(settings.database_url)
Base.metadata.create_all(engine)
SessionLocal = make_session_factory(engine)

app = FastAPI(title="commerce-ops-automation", description="주문 수집 · 송장 · 미출고 알림 · 재고 알림 데모")


def get_session():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


DB = Annotated[Session, Depends(get_session)]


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
