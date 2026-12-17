"""W3 验证：幂等 + 异步下单 + 结果轮询 + 回滚 + 共用核心并发不超卖。

fixture 见 tests/conftest.py。
"""
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import SessionLocal  # noqa: E402
from app.models import Order  # noqa: E402
from app.order_service import create_order_once  # noqa: E402
from app.redis_client import stock_key, user_set_key  # noqa: E402
from app.routers import seckill_async  # noqa: E402
from app.schemas import SeckillRequest  # noqa: E402
from app.seckill_core import reserve  # noqa: E402
from tests.conftest import STOCK  # noqa: E402


def _order_count(activity_id: int) -> int:
    with SessionLocal() as db:
        return db.scalar(
            select(func.count()).select_from(Order).where(Order.activity_id == activity_id)
        )


def test_idempotent_message(activity):
    message = {
        "request_id": "req-1",
        "order_no": "ord-1",
        "user_id": 1,
        "activity_id": activity,
        "product_id": 1,
        "amount": "4999.00",
    }

    with SessionLocal() as db:
        order1, created1 = create_order_once(db, message)
    assert created1 is True
    assert order1.order_no == "ord-1"

    # 同一条消息再投一次（at-least-once 常见情况）→ 不重复写
    with SessionLocal() as db:
        order2, created2 = create_order_once(db, message)
    assert created2 is False
    assert order2.id == order1.id
    assert _order_count(activity) == 1


def test_duplicate_user_different_request_id(activity):
    with SessionLocal() as db:
        create_order_once(db, {
            "request_id": "req-a", "order_no": "ord-a", "user_id": 7,
            "activity_id": activity, "product_id": 1, "amount": "4999.00",
        })
    with SessionLocal() as db:
        order, created = create_order_once(db, {
            "request_id": "req-b", "order_no": "ord-b", "user_id": 7,
            "activity_id": activity, "product_id": 1, "amount": "4999.00",
        })

    assert created is False
    assert order is None
    assert _order_count(activity) == 1


def test_async_endpoint_publishes_without_db_write(activity, fake_redis, monkeypatch):
    published = []
    monkeypatch.setattr(seckill_async, "publish_order_message", published.append)

    with SessionLocal() as db:
        resp = seckill_async.seckill_async(
            activity, SeckillRequest(user_id=11, request_id="req-async-1"), db
        )

    assert resp.success is True
    assert resp.request_id == "req-async-1"
    assert resp.message == "排队中"
    assert len(published) == 1

    # 关键：接口返回时订单还没落库（异步），但库存已经扣了
    assert _order_count(activity) == 0
    assert fake_redis.get(stock_key(activity)) == str(STOCK - 1)


def test_async_result_polling(activity, fake_redis, monkeypatch):
    published = []
    monkeypatch.setattr(seckill_async, "publish_order_message", published.append)

    with SessionLocal() as db:
        resp = seckill_async.seckill_async(
            activity, SeckillRequest(user_id=12, request_id="req-poll-1"), db
        )
        pending = seckill_async.seckill_result(resp.order_no, db)
    assert pending.status == "PENDING"

    # 模拟消费者落库
    with SessionLocal() as db:
        create_order_once(db, published[0])
        created = seckill_async.seckill_result(resp.order_no, db)
    assert created.status == "CREATED"
    assert created.request_id == "req-poll-1"


def test_publish_failure_rolls_back(activity, fake_redis, monkeypatch):
    def boom(_message):
        raise ConnectionError("rabbitmq down")

    monkeypatch.setattr(seckill_async, "publish_order_message", boom)

    with SessionLocal() as db:
        with pytest.raises(HTTPException) as exc_info:
            seckill_async.seckill_async(activity, SeckillRequest(user_id=13), db)

    assert exc_info.value.status_code == 503
    # 库存和名额都被还回去了
    assert fake_redis.get(stock_key(activity)) == str(STOCK)
    assert fake_redis.sismember(user_set_key(activity), "13") == 0


def test_core_no_oversell(activity, fake_redis):
    """W2/W3 共用的抢名额逻辑并发不超卖。"""

    def call(uid):
        try:
            reserve(activity, uid)
            return "ok"
        except HTTPException as exc:
            return "sold_out" if "售罄" in str(exc.detail) else "other"

    with ThreadPoolExecutor(max_workers=32) as pool:
        results = list(pool.map(call, range(5000, 5120)))

    assert results.count("ok") == STOCK
    assert int(fake_redis.get(stock_key(activity))) == 0
