"""限流：固定窗口计数器（最简单、面试能讲清楚的一种）。

为什么用固定窗口而不是令牌桶：
    秒杀场景只需要「快速挡住明显超量的请求」，实现越简单越不容易出错。
    固定窗口的边界突刺问题在这里可以接受——真正的兜底是库存扣减的原子性。

如果后续要更平滑，可以换成令牌桶 / 滑动窗口（用 Redis ZSET 或 Lua 实现）。
"""
from fastapi import HTTPException

from app.redis_client import rate_key, redis_client


def check_rate(scope: str, limit: int = 5, window_seconds: int = 1) -> None:
    """
    在 window_seconds 秒内最多允许 limit 次请求。

    scope 通常是 user_id 或客户端 IP。
    超限直接抛 429，让流量在进入业务逻辑之前就被挡住。
    """
    key = rate_key(scope)

    # INCR 是原子操作，返回自增后的值
    current = redis_client.incr(key)

    # 第一次访问时设置过期时间，窗口结束后 key 自动消失
    if current == 1:
        redis_client.expire(key, window_seconds)

    if current > limit:
        ttl = redis_client.ttl(key)
        raise HTTPException(
            status_code=429,
            detail=f"请求过于频繁，请在 {max(ttl, 1)} 秒后重试",
        )
