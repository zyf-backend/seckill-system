"""W3：RabbitMQ 削峰 —— 异步下单。

流程：
    1. 和 W2 一样抢名额（限流 + 活动校验 + 一人一单 + Lua 扣库存）
    2. 生成 request_id / order_no，把下单信息丢进 RabbitMQ
    3. 立刻返回"排队中"，不等数据库
    4. 消费者 scripts/consumer.py 异步落库
    5. 客户端拿 order_no 轮询 GET /seckill-async/result/{order_no}

削峰的意义：
    W2 在 300 并发下还会因为同步写库把连接池打满；
    W3 把同步写库挪出请求链路，接口只做几下 Redis 操作。
"""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.mq import publish_order_message
from app.models import Order
from app.schemas import AsyncSeckillResponse, OrderResultResponse, SeckillRequest
from app.seckill_core import reserve, rollback

router = APIRouter(prefix="/seckill-async", tags=["seckill-async"])


@router.post("/{activity_id}", response_model=AsyncSeckillResponse)
def seckill_async(activity_id: int, req: SeckillRequest, db: Session = Depends(get_db)):
    activity, _remaining = reserve(activity_id, req.user_id)

    request_id = req.request_id or uuid.uuid4().hex
    order_no = uuid.uuid4().hex

    message = {
        "request_id": request_id,
        "order_no": order_no,
        "user_id": req.user_id,
        "activity_id": activity_id,
        "product_id": int(activity["product_id"]),
        "amount": activity["seckill_price"],
    }

    try:
        publish_order_message(message)
    except Exception:
        # 发消息失败：名额和库存必须还回去，否则"少卖"
        rollback(activity_id, req.user_id)
        raise HTTPException(status_code=503, detail="消息队列不可用，下单失败，请稍后重试")

    return AsyncSeckillResponse(
        success=True,
        request_id=request_id,
        order_no=order_no,
        message="排队中",
    )


@router.get("/result/{order_no}", response_model=OrderResultResponse)
def seckill_result(order_no: str, db: Session = Depends(get_db)):
    """轮询下单结果。消费者落库之前返回 PENDING。"""
    order = db.scalar(select(Order).where(Order.order_no == order_no))
    if order is not None:
        return OrderResultResponse(
            status="CREATED",
            order_no=order.order_no,
            request_id=order.request_id,
            message="订单已创建",
        )
    return OrderResultResponse(
        status="PENDING",
        order_no=order_no,
        message="排队中，请稍后查询",
    )
