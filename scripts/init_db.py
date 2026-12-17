"""建表 + 造数据。

用法：
    python scripts/init_db.py            # 首次初始化（已有数据则跳过）
    python scripts/init_db.py --reset    # 删表重建（表结构有变更时必须用它，比如 W3 加了 request_id）

注意：--reset 是 DROP TABLE + CREATE TABLE，而不是 TRUNCATE。
      因为 SQLAlchemy 的 create_all 不会给已存在的表加新列，
      表结构改了之后必须重建才能生效。
"""
import argparse
import os
import sys
from datetime import datetime, timedelta
from decimal import Decimal

# 让脚本能 import 到 app 包
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import func, select  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import Product, SeckillActivity  # noqa: E402  (需要 import 才会注册到 metadata)

SECKILL_STOCK = 100  # 活动库存


def seed(reset: bool = False) -> None:
    if reset:
        Base.metadata.drop_all(engine)
        print("已删除旧表")

    Base.metadata.create_all(engine)

    with SessionLocal() as db:
        existing = db.scalar(select(func.count()).select_from(Product))
        if existing:
            print(f"已有 {existing} 条商品数据，跳过初始化。要重来请加 --reset")
            return

        products = [
            Product(name="联想拯救者 Y9000P", price=Decimal("8999.00"), stock=50),
            Product(name="iPhone 15 Pro", price=Decimal("7999.00"), stock=100),
            Product(name="小米 14", price=Decimal("3999.00"), stock=200),
        ]
        db.add_all(products)
        db.flush()  # 拿到自增 id

        now = datetime.now()
        activity = SeckillActivity(
            product_id=products[1].id,
            seckill_price=Decimal("4999.00"),
            total_stock=SECKILL_STOCK,
            remaining_stock=SECKILL_STOCK,
            start_at=now - timedelta(hours=1),
            end_at=now + timedelta(days=7),
        )
        db.add(activity)
        db.commit()

        print("初始化完成：")
        print(f"  商品 {len(products)} 条")
        print(f"  秒杀活动 id={activity.id}，库存 {SECKILL_STOCK} 件")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="先清空再初始化")
    args = parser.parse_args()
    seed(reset=args.reset)


if __name__ == "__main__":
    main()
