"""Locust 压测脚本。

用法（先启动 FastAPI，再在另一个终端跑）：

    # 压 W2 优化版
    locust -f scripts/load_test.py --host http://127.0.0.1:8000

    # 压 W1 基线版（对照）
    $env:SECKILL_PATH="/seckill-baseline"; locust -f scripts/load_test.py --host http://127.0.0.1:8000

命令行无头模式（留压测报告）：
    locust -f scripts/load_test.py --host http://127.0.0.1:8000 `
        --headless -u 300 -r 100 -t 20s --csv locust_report/w2
"""
import os
import uuid

from locust import HttpUser, between, task

ACTIVITY_ID = int(os.getenv("ACTIVITY_ID", "1"))
# 默认压 W2；改成 /seckill-baseline 压 W1，改成 /seckill-async 压 W3
SECKILL_PATH = os.getenv("SECKILL_PATH", "/seckill")


class SeckillUser(HttpUser):
    # 每次请求之间等 0~0.2 秒，让并发真正压在同一时刻
    wait_time = between(0, 0.2)

    def on_start(self):
        # 每个虚拟用户分配一个唯一 user_id，避免被"一人一单"拦掉
        self.user_id = int(uuid.uuid4().int % 10**12)

    @task(3)
    def seckill(self):
        self.client.post(
            f"{SECKILL_PATH}/{ACTIVITY_ID}",
            json={"user_id": self.user_id},
            name=f"POST {SECKILL_PATH}/[id]",
        )

    @task(1)
    def list_products(self):
        self.client.get("/products", name="GET /products")
