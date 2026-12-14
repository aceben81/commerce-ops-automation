"""Runtime settings. Every value comes from environment variables; nothing secret lives in code."""

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///./local.db"))
    slack_webhook_url: str | None = field(default_factory=lambda: os.getenv("SLACK_WEBHOOK_URL") or None)
    # 미출고: 주문 후 N일 지나도 송장이 없으면 알림
    unshipped_after_days: int = field(default_factory=lambda: int(os.getenv("UNSHIPPED_AFTER_DAYS", "2")))
    # 지연: 송장은 있는데 N일째 배송 상태 변화가 없으면 알림
    stalled_after_days: int = field(default_factory=lambda: int(os.getenv("STALLED_AFTER_DAYS", "3")))
    # 재고 계산 기준
    sales_window_days: int = field(default_factory=lambda: int(os.getenv("SALES_WINDOW_DAYS", "28")))
    safety_days: int = field(default_factory=lambda: int(os.getenv("SAFETY_DAYS", "7")))
    overstock_days: int = field(default_factory=lambda: int(os.getenv("OVERSTOCK_DAYS", "120")))


def get_settings() -> Settings:
    return Settings()
