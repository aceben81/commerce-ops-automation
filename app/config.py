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
    pickup_after_days: int = field(default_factory=lambda: int(os.getenv("PICKUP_AFTER_DAYS", "3")))
    # 재고 계산 기준
    sales_window_days: int = field(default_factory=lambda: int(os.getenv("SALES_WINDOW_DAYS", "28")))
    safety_days: int = field(default_factory=lambda: int(os.getenv("SAFETY_DAYS", "7")))
    overstock_days: int = field(default_factory=lambda: int(os.getenv("OVERSTOCK_DAYS", "120")))
    # 운영 질문 챗봇 상한: 한 질문에 도구 호출 N회 · 전체 T초 · 한 번 호출의 출력 토큰
    assistant_max_tool_calls: int = field(default_factory=lambda: int(os.getenv("ASSISTANT_MAX_TOOL_CALLS", "6")))
    assistant_timeout_s: float = field(default_factory=lambda: float(os.getenv("ASSISTANT_TIMEOUT_S", "30")))
    assistant_max_tokens: int = field(default_factory=lambda: int(os.getenv("ASSISTANT_MAX_TOKENS", "2048")))
    # 업무 자동화(T-005): 안내 초안의 쇼핑몰 이름(실제 회사명 대신 가짜 기본값)
    # · LLM 호출 한 번의 초 · 한 번 실행에 만들 초안 수 · 요약 만들기 전체 예산(초, 알림을 이만큼만 늦춘다)
    shop_name: str = field(default_factory=lambda: os.getenv("SHOP_NAME", "데모상점"))
    ops_llm_timeout_s: float = field(default_factory=lambda: float(os.getenv("OPS_LLM_TIMEOUT_S", "20")))
    ops_max_drafts: int = field(default_factory=lambda: int(os.getenv("OPS_MAX_DRAFTS", "20")))
    ops_summary_budget_s: float = field(default_factory=lambda: float(os.getenv("OPS_SUMMARY_BUDGET_S", "30")))


def get_settings() -> Settings:
    return Settings()
