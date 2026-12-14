"""판매채널 어댑터 인터페이스.

채널마다 인증 방식과 응답 형식이 다르므로, 채널별 차이는 어댑터 안에 가두고
나머지 코드는 CommonOrder만 다룬다. 새 채널은 이 클래스를 상속해 추가한다.
"""

from abc import ABC, abstractmethod
from datetime import datetime

from app.schemas import CommonOrder


class ChannelError(Exception):
    """채널 API 호출 실패. retryable=True면 재시도 대상."""

    def __init__(self, message: str, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


class ChannelAdapter(ABC):
    name: str

    @abstractmethod
    def fetch_orders(self, since: datetime) -> list[CommonOrder]:
        """since 이후 들어온 주문을 공통 형식으로 돌려준다."""

    @abstractmethod
    def register_invoice(self, channel_order_id: str, carrier: str, tracking_no: str) -> None:
        """판매채널에 송장번호를 등록(발송 처리)한다. 실패 시 ChannelError."""
