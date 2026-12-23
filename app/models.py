"""DB tables. 채널마다 다른 주문을 공통 형식(orders/order_items)으로 저장한다."""

from datetime import date, datetime

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("channel", "channel_order_id", name="uq_channel_order"),
        Index("ix_orders_status_ordered_at", "status", "ordered_at"),  # 미출고 조회용
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(30))
    channel_order_id: Mapped[str] = mapped_column(String(64))
    ordered_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(20), default="NEW")  # NEW / CANCELED (배송 상태는 Shipment에 보존)
    review_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    recipient_name: Mapped[str] = mapped_column(String(50))
    recipient_zipcode: Mapped[str] = mapped_column(String(10))

    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan")
    shipment: Mapped["Shipment | None"] = relationship(back_populates="order", uselist=False)


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    sku: Mapped[str] = mapped_column(String(40))
    quantity: Mapped[int] = mapped_column(Integer)

    order: Mapped[Order] = relationship(back_populates="items")


class Shipment(Base):
    __tablename__ = "shipments"
    # 운송장번호는 택배사가 다르면 겹칠 수 있으므로 (택배사, 번호) 조합으로 유일하게 둔다
    __table_args__ = (UniqueConstraint("carrier", "tracking_no", name="uq_carrier_tracking"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), unique=True)
    carrier: Mapped[str] = mapped_column(String(20))
    tracking_no: Mapped[str] = mapped_column(String(40))
    registered_to_channel: Mapped[bool] = mapped_column(default=False)
    register_attempts: Mapped[int] = mapped_column(Integer, default=0)
    stage: Mapped[str] = mapped_column(String(20), default="INVOICED")
    stage_changed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    last_status_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)

    order: Mapped[Order] = relationship(back_populates="shipment")


class Product(Base):
    __tablename__ = "products"

    sku: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    stock: Mapped[int] = mapped_column(Integer, default=0)
    incoming: Mapped[int] = mapped_column(Integer, default=0)  # 발주했지만 아직 입고 안 된 수량
    lead_time_days: Mapped[int] = mapped_column(Integer, default=14)
    order_unit: Mapped[int] = mapped_column(Integer, default=1)  # 발주 단위(박스 입수 등)


class NoticeDraft(Base):
    """배송 지연 고객 안내 문구 초안. 사람이 승인하기 전까지 보내지 않는다(이 저장소에 발송 코드 없음)."""

    __tablename__ = "notice_drafts"
    # 주문 하나에 초안 하나 — 다시 돌려도 새로 만들거나 덮어쓰지 않는다
    __table_args__ = (UniqueConstraint("channel", "channel_order_id", name="uq_notice_draft_order"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(30))
    channel_order_id: Mapped[str] = mapped_column(String(64))
    tracking_no: Mapped[str] = mapped_column(String(40))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="PENDING_APPROVAL")  # 승인 대기
    mode: Mapped[str] = mapped_column(String(10))  # live / demo
    model: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime)


class InboundSchedule(Base):
    """입고 기록은 계획용이다. Product.stock은 이미 입고된 수량을 포함한다."""

    __tablename__ = "inbound_schedules"
    __table_args__ = (
        UniqueConstraint("reference", name="uq_inbound_reference"),
        CheckConstraint("quantity >= 0", name="ck_inbound_quantity"),
        CheckConstraint("received_quantity >= 0 AND received_quantity <= quantity", name="ck_inbound_received"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(ForeignKey("products.sku"))
    reference: Mapped[str] = mapped_column(String(100))
    expected_date: Mapped[date] = mapped_column(Date)
    quantity: Mapped[int] = mapped_column(Integer)
    received_quantity: Mapped[int] = mapped_column(Integer, default=0)
    canceled: Mapped[bool] = mapped_column(Boolean, default=False)
