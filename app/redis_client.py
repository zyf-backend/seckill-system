"""Redis 连接与库存相关的 key 约定。"""
import redis

from app.config import settings

# decode_responses=True：读出来就是 str，省掉到处 .decode()
# socket_timeout：Redis 挂了快速失败，不要卡住整个请求
pool = redis.ConnectionPool.from_url(
    settings.REDIS_URL,
    decode_responses=True,
    max_connections=200,
    socket_timeout=3,
    socket_connect_timeout=3,
    health_check_interval=30,
    # 兼容 Redis 5（不支持 RESP3/HELLO）：不显式指定的话每次连接都会打印回退警告
    protocol=2,
)

redis_client = redis.Redis(connection_pool=pool)


# ---------- key 约定 ----------
# 秒杀库存：seckill:stock:{activity_id}  ->  int，剩余库存
# 一人一单：seckill:user:{activity_id}   ->  SET，存已下单的 user_id
# 限流计数：seckill:rate:{user_id or ip} -> int，窗口内请求次数


def stock_key(activity_id: int) -> str:
    return f"seckill:stock:{activity_id}"


def user_set_key(activity_id: int) -> str:
    return f"seckill:user:{activity_id}"


def rate_key(scope: str) -> str:
    return f"seckill:rate:{scope}"


def ping() -> bool:
    """启动自检用。"""
    try:
        return bool(redis_client.ping())
    except Exception:
        return False
