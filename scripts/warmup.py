"""把活动库存预热到 Redis（W2 必需）。

用法：
    python scripts/warmup.py            # 预热所有活动
    python scripts/warmup.py --reset-users   # 同时清空"一人一单"记录
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import select  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.models import SeckillActivity  # noqa: E402
from app.redis_client import redis_client, stock_key, user_set_key  # noqa: E402
from app.routers.seckill_v2 import ACTIVITY_KEY  # noqa: E402


def warmup(reset_users: bool = False) -> None:
    try:
        redis_client.ping()
    except Exception as exc:
        print(f"[错误] 连不上 Redis：{exc}")
        print("       先启动 Redis，或在 docker-compose.yml 里起 redis 服务。")
        sys.exit(1)

    with SessionLocal() as db:
        activities = db.scalars(select(SeckillActivity).order_by(SeckillActivity.id)).all()
        if not activities:
            print("没有秒杀活动，先跑 python scripts/init_db.py")
            return

        for act in activities:
            meta_key = ACTIVITY_KEY.format(activity_id=act.id)

            # 活动元信息缓存：热路径读这个，不用查 MySQL
            redis_client.hset(
                meta_key,
                mapping={
                    "product_id": act.product_id,
                    "seckill_price": str(act.seckill_price),
                    "start_ts": int(act.start_at.timestamp()),
                    "end_ts": int(act.end_at.timestamp()),
                    "total_stock": act.total_stock,
                },
            )

            # 库存
            redis_client.set(stock_key(act.id), act.remaining_stock)

            if reset_users:
                redis_client.delete(user_set_key(act.id))

            print(
                f"活动 {act.id}: 库存 {act.remaining_stock} 已预热"
                + ("，一人一单记录已清空" if reset_users else "")
            )

    print("预热完成。")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset-users", action="store_true", help="清空一人一单记录")
    args = parser.parse_args()
    warmup(reset_users=args.reset_users)


if __name__ == "__main__":
    main()
