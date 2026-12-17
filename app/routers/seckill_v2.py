"""W2：Redis 预减库存 + 一人一单 + 限流（同步落库版本）。

抢名额的逻辑在 app/seckill_core.py，和 W3 异步版共用；
区别是抢到之后 W2 直接写 MySQL，W3 丢进 MQ 削峰。

对照：
     W1 基线                                     W2 优化后
     ───────────────────────────────────────────────────────────────
     SELECT 库存 → 内存判断 → UPDATE 绝对值      Lua 脚本原子扣减（DECRBY）
     高并发超卖                                    不会超卖
     一人一单只靠数据库唯一索引                     Redis SADD 先拦 + 唯一索引兜底
     没有限流                                       固定窗口计数器挡住超量请求
     每个请求都查 DB 拿活动信息                     活动元信息缓存在 Redis Hash
     300 并发时连接池被打满                         热路径不打 DB
"""
import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Order
from app.redis_client import stock_key, user_set_key
from app.seckill_core import ACTIVITY_KEY, reserve, rollback  # noqa: F401  (ACTIVITY_KEY 供 warmup/tests 引用)
from app.schemas import SeckillRequest, SeckillResponse

router = APIRouter(prefix="/seckill", tags=["seckill"])


@router.post("/{activity_id}", response_model=SeckillResponse)
def seckill(activity_id: int, req: SeckillRequest, db: Session = Depends(get_db)):
    activity, remaining = reserve(activity_id, req.user_id)

    order = Order(
        order_no=uuid.uuid4().hex,
        request_id=req.request_id,
        user_id=req.user_id,
        activity_id=activity_id,
        product_id=int(activity["product_id"]),
        amount=Decimal(activity["seckill_price"]),
        status="CREATED",
    )
    db.add(order)
    try:
        db.commit()
    except IntegrityError:
        # 数据库唯一索引兜底：Redis 层漏掉的重复在这里被挡住
        db.rollback()
        rollback(activity_id, req.user_id)
        raise HTTPException(status_code=400, detail="你已参与过该活动（一人一单）")
    except Exception:
        # 其它异常（比如连接池超时）：库存和名额都必须回滚，否则会"少卖"
        db.rollback()
        rollback(activity_id, req.user_id)
        raise

    db.refresh(order)
    return SeckillResponse(
        success=True,
        order_no=order.order_no,
        message=f"下单成功，剩余 {remaining} 件",
    )
