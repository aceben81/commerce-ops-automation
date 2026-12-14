from app.tracking.base import TrackingStatus


class MockTrackingClient:
    """테스트·데모용. {운송장번호: TrackingStatus} 를 그대로 돌려준다."""

    def __init__(self, statuses: dict[str, TrackingStatus]):
        self.statuses = statuses

    def latest(self, carrier: str, tracking_no: str) -> TrackingStatus | None:
        return self.statuses.get(tracking_no)
