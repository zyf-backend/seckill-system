"""测试共用 fixture：fakeredis + 重置 MySQL + 预热 Redis。

放在 conftest.py 里，test_w2 / test_w3 自动共享。
"""
import os
import sys
from datetime import datetime, timedelta
from decimal import Decimal

import fakeredis
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import Product, SeckillActivity  # noqa: E402
from app.redis_client import stock_key, user_set_key  # noqa: E402
from app.seckill_core import ACTIVITY_KEY  # noqa: E402

STOCK = 100


@pytest.fixture()
def fake_redis(monkeypatch):
    """把所有模块里的 redis_client 换成 fakeredis。"""
    fake = fakeredis.FakeRedis(decode_responses=True)

    import app.limiter as limiter_module
    import app.redis_client as redis_module
    import app.seckill_core as core_module

    monkeypatch.setattr(core_module, "redis_client", fake)
    monkeypatch.setattr(limiter_module, "redis_client", fake)
    monkeypatch.setattr(redis_module, "redis_client", fake)

    return fake


@pytest.fixture()
def activity(fake_redis):
    """重建 MySQL 表 + 造 1 个活动 + 预热 Redis。"""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    with SessionLocal() as db:
        product = Product(name="iPhone 15 Pro", price=Decimal("7999.00"), stock=100)
        db.add(product)
        db.flush()

        now = datetime.now()
        act = SeckillActivity(
            product_id=product.id,
            seckill_price=Decimal("4999.00"),
            total_stock=STOCK,
            remaining_stock=STOCK,
            start_at=now - timedelta(hours=1),
            end_at=now + timedelta(days=1),
        )
        db.add(act)
        db.commit()
        db.refresh(act)

        fake_redis.hset(
            ACTIVITY_KEY.format(activity_id=act.id),
            mapping={
                "product_id": act.product_id,
                "seckill_price": str(act.seckill_price),
                "start_ts": int(act.start_at.timestamp()),
                "end_ts": int(act.end_at.timestamp()),
                "total_stock": act.total_stock,
            },
        )
        fake_redis.set(stock_key(act.id), STOCK)
        fake_redis.delete(user_set_key(act.id))

        return act.id
