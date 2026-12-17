"""秒杀核心逻辑：限流 + 活动校验 + 一人一单 + Lua 原子扣库存。

W2 同步下单和 W3 异步入队共用这一段"抢名额"的逻辑，
区别只在抢到名额之后：直接写库（W2）还是丢进 MQ（W3）。
"""
import time
from decimal import Decimal

from fastapi import HTTPException

from app.limiter import check_rate
from app.lua_scripts import DEDUCT_STOCK_LUA
from app.redis_client import redis_client, stock_key, user_set_key

# 活动元信息缓存（Hash）：product_id / seckill_price / start_ts / end_ts / total_stock
ACTIVITY_KEY = "seckill:activity:{activity_id}"


def load_activity(activity_id: int) -> dict:
    """从 Redis 读活动元信息，避免高并发下每个请求都查一次 MySQL。"""
    data = redis_client.hgetall(ACTIVITY_KEY.format(activity_id=activity_id))
    if not data:
        raise HTTPException(
            status_code=503,
            detail="活动未预热，请先执行 python scripts/warmup.py",
        )
    return data


def reserve(activity_id: int, user_id: int) -> tuple[dict, int]:
    """抢名额：限流 → 活动校验 → 一人一单 → 原子扣库存。

    成功返回 (活动信息, 扣减后的剩余库存)。
    失败抛 HTTPException，并且保证已经占用的名额被回滚。
    """
    # 1. 限流：每用户每秒最多 5 次
    check_rate(scope=str(user_id), limit=5, window_seconds=1)

    # 2. 活动校验（Redis 缓存，不打 DB）
    activity = load_activity(activity_id)
    now = int(time.time())
    if now < int(activity["start_ts"]):
        raise HTTPException(status_code=400, detail="活动未开始")
    if now > int(activity["end_ts"]):
        raise HTTPException(status_code=400, detail="活动已结束")

    # 3. 一人一单：Redis Set 先拦一层
    added = redis_client.sadd(user_set_key(activity_id), user_id)
    if added == 0:
        raise HTTPException(status_code=400, detail="你已参与过该活动（一人一单）")

    # 4. Lua 原子扣减库存
    remaining = int(redis_client.eval(DEDUCT_STOCK_LUA, 1, stock_key(activity_id), 1))

    if remaining == -2:
        # 库存 key 不存在，说明没预热。Lua 没扣过库存，所以只能退名额，不能 INCR
        release_user(activity_id, user_id)
        raise HTTPException(status_code=503, detail="库存未预热，请先执行 scripts/warmup.py")

    if remaining == -1:
        # 卖完了。同样只退名额（Lua 返回 -1 时并没有扣库存）
        release_user(activity_id, user_id)
        raise HTTPException(status_code=400, detail="已售罄")

    return activity, remaining


def release_user(activity_id: int, user_id: int) -> None:
    """退一人一单名额。用于**没有扣过库存**的失败分支。

    ⚠️ 这里绝对不能 INCR 库存 —— 没扣过却加了，就会凭白多卖（测试里真抓到过）。
    """
    redis_client.srem(user_set_key(activity_id), user_id)


def rollback(activity_id: int, user_id: int) -> None:
    """把已经扣掉的库存和一人一单名额还回去。

    用于**已经成功扣过库存**之后失败的场景（落库失败 / 发消息失败）。
    不还就会"少卖"——库存扣了却没人真正买到，比超卖更隐蔽。
    """
    redis_client.incr(stock_key(activity_id))
    redis_client.srem(user_set_key(activity_id), user_id)
