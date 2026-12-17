"""读取环境变量配置。"""
import os

from dotenv import load_dotenv

load_dotenv()


class Settings:
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "mysql+pymysql://seckill:seckill123@127.0.0.1:3306/seckill?charset=utf8mb4",
    )
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    RABBITMQ_URL: str = os.getenv("RABBITMQ_URL", "amqp://seckill:seckill123@127.0.0.1:5672/")


settings = Settings()
