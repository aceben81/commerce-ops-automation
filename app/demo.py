"""데모용 샘플 구성. sample_data/ 의 데이터는 모두 만든 가짜 데이터다(실제 고객·상품 아님)."""

import json
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.channels.coupang_mock import CoupangMockAdapter
from app.channels.smartstore_mock import SmartStoreMockAdapter
from app.models import Product
from app.tracking.base import TrackingStatus
from app.tracking.mock import MockTrackingClient

SAMPLE = Path(__file__).resolve().parent.parent / "sample_data"


def demo_adapters(sample_dir: Path = SAMPLE):
    return {
        "smartstore": SmartStoreMockAdapter(sample_dir / "smartstore_orders.json"),
        "coupang": CoupangMockAdapter(sample_dir / "coupang_orders.json"),
    }


def demo_tracking(sample_dir: Path = SAMPLE) -> MockTrackingClient:
    raw = json.loads((sample_dir / "tracking.json").read_text(encoding="utf-8"))
    return MockTrackingClient(
        {no: TrackingStatus(v["status"], datetime.fromisoformat(v["changed_at"]), v["delivered"]) for no, v in raw.items()}
    )


def seed_products(session: Session, sample_dir: Path = SAMPLE) -> None:
    for p in json.loads((sample_dir / "products.json").read_text(encoding="utf-8")):
        session.merge(Product(**p))
    session.commit()
