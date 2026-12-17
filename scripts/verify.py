"""压测后核对是否超卖 / 少卖。

用法：
    python scripts/verify.py

同时看 MySQL 订单数和 Redis 剩余库存，判断两边是否一致。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import func, select  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.models import Order, SeckillActivity  # noqa: E402
from app.redis_client import redis_client, stock_key  # noqa: E402


def main() -> None:
    with SessionLocal() as db:
        activity = db.scalars(select(SeckillActivity).order_by(SeckillActivity.id)).first()
        if activity is None:
            print("没有秒杀活动，先跑 python scripts/init_db.py")
            return

        order_count = db.scalar(
            select(func.count()).select_from(Order).where(Order.activity_id == activity.id)
        )

    # Redis 里的库存（W2 之后这才是真实权威值）
    redis_stock = None
    try:
        raw = redis_client.get(stock_key(activity.id))
        redis_stock = int(raw) if raw is not None else None
    except Exception as exc:
        print(f"[警告] 读不到 Redis：{exc}")

    print(f"活动 id           : {activity.id}")
    print(f"初始库存          : {activity.total_stock}")
    print(f"订单数            : {order_count}")
    print(f"MySQL 库存记录剩余: {activity.remaining_stock}")
    print(f"Redis 库存剩余    : {redis_stock if redis_stock is not None else '(未预热/不可用)'}")
    print("-" * 44)

    if order_count > activity.total_stock:
        print(f"[超卖] 超卖 {order_count - activity.total_stock} 件（订单数 > 初始库存）")
    elif order_count == activity.total_stock:
        print("[OK] 刚好卖完，没有超卖")
    else:
        print(f"[未卖完] 还差 {activity.total_stock - order_count} 件（并发不够，加大并发再压）")

    # 一致性检查：订单数 + Redis 剩余 应该等于 初始库存
    if redis_stock is not None:
        diff = activity.total_stock - (order_count + redis_stock)
        if diff == 0:
            print("[一致] 订单数 + Redis 剩余 = 初始库存")
        else:
            print(f"[不一致] 订单数 + Redis 剩余 与初始库存相差 {diff} 件")


if __name__ == "__main__":
    main()
