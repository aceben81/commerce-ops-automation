"""DB tables. 채널마다 다른 주문을 공통 형식(orders/order_items)으로 저장한다."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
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
    status: Mapped[str] = mapped_column(String(20), default="NEW")  # NEW / SHIPPED / DELIVERED / CANCELED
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
