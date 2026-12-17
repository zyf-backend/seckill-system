"""把 MQ 消息落成订单 —— 幂等。

幂等的两层含义：
1. 同一条消息被重复投递（at-least-once 语义下很常见）→ 靠 request_id 唯一索引挡住
2. 同一个用户重复下单 → 靠 uk_user_activity 唯一索引挡住

所以 create_order_once 返回 (order, created)：
    created=True  这次真的创建了订单
    created=False 已经存在（重复消息或重复用户），不重复写
"""
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Order


def create_order_once(db: Session, message: dict) -> tuple[Order | None, bool]:
    """幂等创建订单。返回 (订单, 是否新建)。"""
    request_id = message.get("request_id")

    # 先查一次：绝大多数重复投递在这里就被挡掉
    if request_id:
        existing = db.scalar(select(Order).where(Order.request_id == request_id))
        if existing is not None:
            return existing, False

    order = Order(
        order_no=message["order_no"],
        request_id=request_id,
        user_id=message["user_id"],
        activity_id=message["activity_id"],
        product_id=message["product_id"],
        amount=Decimal(str(message["amount"])),
        status="CREATED",
    )
    db.add(order)
    try:
        db.commit()
    except IntegrityError:
        # 并发下两次投递同时到达，唯一索引兜底
        db.rollback()
        if request_id:
            existing = db.scalar(select(Order).where(Order.request_id == request_id))
            if existing is not None:
                return existing, False
        # 不是 request_id 冲突 → 很可能是 uk_user_activity（同一用户重复下单）
        return None, False

    db.refresh(order)
    return order, True
