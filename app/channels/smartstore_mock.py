"""스마트스토어 형식을 단순화해 본뜬 mock 어댑터.

실제 커머스API 스키마가 아니다. 응답 구조가 채널마다 다르다는 점(중첩 구조, 필드명, 시간 형식)을
보여 주기 위한 가짜 데이터이며, 실제 연동 시 이 파일의 _to_common만 실제 응답에 맞추면 된다.
"""

import json
from datetime import datetime
from pathlib import Path

from app.channels.base import ChannelAdapter, ChannelError
from app.schemas import CommonItem, CommonOrder


class SmartStoreMockAdapter(ChannelAdapter):
    name = "smartstore"

    def __init__(self, data_file: Path, fail_register_times: int = 0):
        self.data_file = data_file
        self.registered: dict[str, tuple[str, str]] = {}
        self._fail_left = fail_register_times  # 테스트용: 송장 등록을 n번 실패시킨다

    def fetch_orders(self, since: datetime) -> list[CommonOrder]:
        raw = json.loads(self.data_file.read_text(encoding="utf-8"))
        orders = [self._to_common(r) for r in raw["data"]["contents"]]
        return [o for o in orders if o.ordered_at >= since or o.status == "CANCELED"]

    def register_invoice(self, channel_order_id: str, carrier: str, tracking_no: str) -> None:
        if self._fail_left > 0:
            self._fail_left -= 1
            raise ChannelError("mock: 일시적 오류(503)", retryable=True)
        self.registered[channel_order_id] = (carrier, tracking_no)

    def _to_common(self, r: dict) -> CommonOrder:
        po = r["productOrder"]
        return CommonOrder(
            channel=self.name,
            status=po.get("status"),
            channel_order_id=str(r["productOrderId"]),
            ordered_at=datetime.fromisoformat(r["order"]["orderDate"]).replace(tzinfo=None),
            recipient_name=po["shippingAddress"]["name"],
            recipient_zipcode=po["shippingAddress"]["zipCode"],
            items=[CommonItem(sku=po["sellerProductCode"], quantity=int(po["quantity"]))],
        )
