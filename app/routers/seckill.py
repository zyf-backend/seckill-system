"""秒杀下单接口 —— W1 基线版本（故意不加并发控制，用来做"优化前"的对照）。

路径故意留在 /seckill-baseline，方便随时重跑压测复现超卖。
线上接口 /seckill 走的是 app/routers/seckill_v2.py。
"""
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Order, SeckillActivity
from app.schemas import SeckillRequest, SeckillResponse

router = APIRouter(prefix="/seckill-baseline", tags=["seckill-baseline"])


@router.post("/{activity_id}", response_model=SeckillResponse)
def seckill(activity_id: int, req: SeckillRequest, db: Session = Depends(get_db)):
    """
    【W1 基线实现 —— 故意不加锁】

    这是"优化前"的写法：查库存 -> 判断 -> 减库存 -> 写订单，
    四步之间没有任何并发控制。并发一上来，多个请求读到同一个
    remaining_stock 值，各自减一，就会出现**超卖**。

    W2 会用 Redis Lua 原子扣减 + 数据库条件更新替换掉这一段。
    保留这个版本的目的：让压测数字有一个真实的"优化前"基线。
    """
    activity = db.get(SeckillActivity, activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail="活动不存在")

    now = datetime.now()
    if now < activity.start_at:
        raise HTTPException(status_code=400, detail="活动未开始")
    if now > activity.end_at:
        raise HTTPException(status_code=400, detail="活动已结束")
    if activity.remaining_stock <= 0:
        raise HTTPException(status_code=400, detail="已售罄")

    # ← 竞态就发生在这里：读取的是内存里的旧值，写回去是绝对数值
    activity.remaining_stock -= 1

    order = Order(
        order_no=uuid.uuid4().hex,
        user_id=req.user_id,
        activity_id=activity_id,
        product_id=activity.product_id,
        amount=activity.seckill_price,
        status="CREATED",
    )
    db.add(order)

    try:
        db.commit()
    except IntegrityError:
        # 触发了 uk_user_activity 唯一索引：这个用户已经抢过
        db.rollback()
        raise HTTPException(status_code=400, detail="你已参与过该活动（一人一单）")

    db.refresh(order)
    return SeckillResponse(success=True, order_no=order.order_no, message="下单成功")
