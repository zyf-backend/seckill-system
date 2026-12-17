"""W2 逻辑验证：正常下单 / 一人一单 / 并发不超卖 / 限流。

fixture 见 tests/conftest.py（fakeredis + 重建 MySQL + 预热）。
"""
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import SessionLocal  # noqa: E402
from app.limiter import check_rate  # noqa: E402
from app.models import Order  # noqa: E402
from app.redis_client import stock_key  # noqa: E402
from app.routers import seckill_v2  # noqa: E402
from app.schemas import SeckillRequest  # noqa: E402
from tests.conftest import STOCK  # noqa: E402


def _call(activity_id: int, user_id: int):
    """直接调用处理函数（不经过 HTTP），每个线程独立 session。"""
    db = SessionLocal()
    try:
        return seckill_v2.seckill(activity_id, SeckillRequest(user_id=user_id), db)
    except HTTPException as exc:
        return exc
    finally:
        db.close()


def test_seckill_success(activity, fake_redis):
    result = _call(activity, user_id=1)
    assert not isinstance(result, HTTPException), result
    assert result.success is True
    assert fake_redis.get(stock_key(activity)) == str(STOCK - 1)


def test_one_user_one_order(activity, fake_redis):
    first = _call(activity, user_id=2)
    assert not isinstance(first, HTTPException)

    second = _call(activity, user_id=2)
    assert isinstance(second, HTTPException)
    assert second.status_code == 400
    assert "一人一单" in second.detail

    # 第二次不应该再扣库存
    assert fake_redis.get(stock_key(activity)) == str(STOCK - 1)


def test_no_oversell_under_concurrency(activity, fake_redis):
    users = list(range(1000, 1000 + 120))  # 120 个人抢 100 件

    with ThreadPoolExecutor(max_workers=32) as pool:
        results = list(pool.map(lambda uid: _call(activity, uid), users))

    success = [r for r in results if not isinstance(r, HTTPException)]
    sold_out = [
        r for r in results
        if isinstance(r, HTTPException) and "售罄" in str(r.detail)
    ]

    with SessionLocal() as db:
        order_count = db.scalar(
            select(func.count()).select_from(Order).where(Order.activity_id == activity)
        )

    print(f"\n成功 {len(success)} / 售罄 {len(sold_out)} / 落库订单 {order_count}")

    assert len(success) == STOCK, f"成功数应等于库存 {STOCK}，实际 {len(success)}"
    assert order_count == STOCK, f"订单数应等于库存 {STOCK}，实际 {order_count}"
    assert int(fake_redis.get(stock_key(activity))) == 0
    assert order_count <= STOCK, "超卖了"


def test_rate_limit(fake_redis):
    fake_redis.flushall()

    for _ in range(5):
        check_rate(scope="rl-user", limit=5, window_seconds=10)

    with pytest.raises(HTTPException) as exc_info:
        check_rate(scope="rl-user", limit=5, window_seconds=10)

    assert exc_info.value.status_code == 429
