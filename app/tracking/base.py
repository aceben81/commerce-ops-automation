"""배송조회 인터페이스. 실제 택배사/배송조회 API는 이 Protocol을 구현해 붙인다."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class TrackingStatus:
    status: str  # 예: 집하, 간선상차, 배송출발, 배송완료
    changed_at: datetime  # 이 상태가 된 시각
    delivered: bool


class TrackingClient(Protocol):
    def latest(self, carrier: str, tracking_no: str) -> TrackingStatus | None: ...
