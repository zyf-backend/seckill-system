"""数据表模型：商品 / 秒杀活动 / 订单。"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Product(Base):
    __tablename__ = "product"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    stock: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SeckillActivity(Base):
    """秒杀活动。库存单独存在这张表里，不直接改 product.stock。"""

    __tablename__ = "seckill_activity"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id"), nullable=False, index=True)
    seckill_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    total_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    remaining_stock: Mapped[int] = mapped_column(Integer, nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        Index("idx_activity_time", "start_at", "end_at"),
    )


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_no: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    # W3 幂等键：同一 request_id 的重试 / 重复投递只能产生一条订单
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    activity_id: Mapped[int] = mapped_column(ForeignKey("seckill_activity.id"), nullable=False, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    # CREATED 已创建 / PAID 已支付 / CANCELLED 已取消
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="CREATED")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        # 一人一单：数据库层的最后一道保险（W2 会在 Redis 层再做一次拦截）
        UniqueConstraint("user_id", "activity_id", name="uk_user_activity"),
        Index("idx_order_activity", "activity_id", "created_at"),
    )
