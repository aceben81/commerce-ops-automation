"""쿠팡 형식을 단순화해 본뜬 mock 어댑터. 실제 Open API 스키마가 아니다.

스마트스토어 mock과 달리 주문 1건에 상품 여러 개가 들어 있고, 시간이 다른 형식이다.
"""

import json
from datetime import datetime
from pathlib import Path

from app.channels.base import ChannelAdapter
from app.schemas import CommonItem, CommonOrder


class CoupangMockAdapter(ChannelAdapter):
    name = "coupang"

    def __init__(self, data_file: Path):
        self.data_file = data_file
        self.registered: dict[str, tuple[str, str]] = {}

    def fetch_orders(self, since: datetime) -> list[CommonOrder]:
        raw = json.loads(self.data_file.read_text(encoding="utf-8"))
        orders = [self._to_common(r) for r in raw["data"]]
        return [o for o in orders if o.ordered_at >= since or o.status == "CANCELED"]

    def register_invoice(self, channel_order_id: str, carrier: str, tracking_no: str) -> None:
        self.registered[channel_order_id] = (carrier, tracking_no)

    def _to_common(self, r: dict) -> CommonOrder:
        return CommonOrder(
            channel=self.name,
            status=r.get("status"),
            channel_order_id=str(r["orderId"]),
            ordered_at=datetime.strptime(r["orderedAt"], "%Y-%m-%dT%H:%M:%S"),
            recipient_name=r["receiver"]["name"],
            recipient_zipcode=r["receiver"]["postCode"],
            items=[CommonItem(sku=i["externalVendorSkuCode"], quantity=int(i["shippingCount"])) for i in r["orderItems"]],
        )
