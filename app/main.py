from fastapi import FastAPI

from app.routers import products, seckill, seckill_async, seckill_v2

app = FastAPI(
    title="高并发秒杀系统",
    description=(
        "三个版本并存，方便对照压测：\n"
        "- `POST /seckill-async/{id}` W3 优化版（Redis + MQ 削峰 + 幂等）\n"
        "- `POST /seckill/{id}` W2（Redis Lua + 一人一单 + 限流，同步落库）\n"
        "- `POST /seckill-baseline/{id}` W1 基线（朴素实现，会超卖）"
    ),
    version="0.3.0",
)

app.include_router(products.router)
app.include_router(seckill_async.router)  # /seckill-async/{id}  W3
app.include_router(seckill_v2.router)     # /seckill/{id}        W2
app.include_router(seckill.router)        # /seckill-baseline/{id}  W1


@app.get("/health")
def health():
    from app.redis_client import ping as redis_ping

    return {"status": "ok", "redis": "up" if redis_ping() else "down"}
