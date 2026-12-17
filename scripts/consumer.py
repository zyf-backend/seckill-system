"""W3 消费者：从 RabbitMQ 取消息，幂等写订单。

启动方式（另开一个终端）：
    python scripts/consumer.py
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pika  # noqa: E402

from app.config import settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.mq import ORDER_QUEUE  # noqa: E402
from app.order_service import create_order_once  # noqa: E402


def handle_message(body: bytes) -> str:
    """返回处理结果描述，供日志/测试使用。"""
    message = json.loads(body)
    with SessionLocal() as db:
        order, created = create_order_once(db, message)

    if created:
        return f"新建订单 {order.order_no}"
    if order is not None:
        return f"重复消息（request_id={message.get('request_id')}），已忽略"
    return f"重复用户（user_id={message.get('user_id')}），已忽略"


def main() -> None:
    params = pika.URLParameters(settings.RABBITMQ_URL)
    params.heartbeat = 30

    while True:
        try:
            connection = pika.BlockingConnection(params)
            channel = connection.channel()
            channel.queue_declare(queue=ORDER_QUEUE, durable=True)
            # 一次只取一条，公平分发；避免把连接池压满
            channel.basic_qos(prefetch_count=1)

            def callback(ch, method, properties, body):
                try:
                    result = handle_message(body)
                except Exception as exc:
                    # 处理失败重新入队（at-least-once），让别的消费者再试
                    print(f"[consumer] 处理失败，重新入队：{exc}", flush=True)
                    ch.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
                    return
                print(f"[consumer] {result}", flush=True)
                ch.basic_ack(delivery_tag=method.delivery_tag)

            channel.basic_consume(queue=ORDER_QUEUE, on_message_callback=callback)
            print(f"[consumer] 已连接，等待 {ORDER_QUEUE} 的消息...", flush=True)
            channel.start_consuming()
        except KeyboardInterrupt:
            print("[consumer] 已停止", flush=True)
            break
        except Exception as exc:
            print(f"[consumer] 连接异常，3 秒后重连：{exc}", flush=True)
            time.sleep(3)


if __name__ == "__main__":
    main()
