"""공통 주문 형식. 모든 채널 어댑터는 이 형식으로 변환해서 돌려준다."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class CommonItem(BaseModel):
    sku: str = Field(min_length=1)
    quantity: int = Field(gt=0)


class CommonOrder(BaseModel):
    status: Literal["NEW", "CANCELED"] | None = None
    channel: str
    channel_order_id: str = Field(min_length=1)
    ordered_at: datetime
    recipient_name: str = Field(min_length=1)
    recipient_zipcode: str
    items: list[CommonItem] = Field(min_length=1)

    @field_validator("recipient_zipcode")
    @classmethod
    def zipcode_5_digits(cls, v: str) -> str:
        v = v.strip()
        if not (len(v) == 5 and v.isdigit()):
            raise ValueError("우편번호는 숫자 5자리여야 합니다")
        return v
