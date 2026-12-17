"""RabbitMQ 发布器（同步 pika）。

为什么用 thread-local channel：
    pika 的 BlockingConnection/Channel 不是线程安全的，
    而 FastAPI 的同步接口跑在线程池里。给每个线程一个 channel，
    既避免加锁，又能复用连接。

消息持久化：delivery_mode=2 + queue durable，RabbitMQ 重启也不丢消息。
"""
import json
import threading

import pika

from app.config import settings

ORDER_QUEUE = "seckill.orders"

_local = threading.local()


def _get_channel():
    """每个线程一个 channel，断了就重连。"""
    channel = getattr(_local, "channel", None)
    if channel is not None and channel.is_open:
        return channel

    params = pika.URLParameters(settings.RABBITMQ_URL)
    params.heartbeat = 30
    params.blocked_connection_timeout = 30

    connection = pika.BlockingConnection(params)
    channel = connection.channel()
    # durable=True：队列持久化，Broker 重启后队列还在
    channel.queue_declare(queue=ORDER_QUEUE, durable=True)

    _local.connection = connection
    _local.channel = channel
    return channel


def publish_order_message(message: dict) -> None:
    """把下单请求丢进队列。失败会抛异常，调用方负责回滚 Redis 名额。"""
    channel = _get_channel()
    channel.basic_publish(
        exchange="",
        routing_key=ORDER_QUEUE,
        body=json.dumps(message, ensure_ascii=False).encode("utf-8"),
        properties=pika.BasicProperties(
            delivery_mode=2,          # 消息持久化
            content_type="application/json",
        ),
    )
