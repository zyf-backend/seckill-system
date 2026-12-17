"""请求 / 响应模型。"""
from decimal import Decimal

from pydantic import BaseModel, Field


class ProductOut(BaseModel):
    id: int
    name: str
    price: Decimal
    stock: int

    model_config = {"from_attributes": True}


class ActivityOut(BaseModel):
    id: int
    product_id: int
    seckill_price: Decimal
    total_stock: int
    remaining_stock: int

    model_config = {"from_attributes": True}


class SeckillRequest(BaseModel):
    user_id: int = Field(gt=0, description="用户 ID，用来做一人一单校验")
    request_id: str | None = Field(
        default=None,
        description="幂等键。客户端超时重试时传同一个值；不传则服务端生成",
    )


class SeckillResponse(BaseModel):
    success: bool
    order_no: str | None = None
    message: str


class AsyncSeckillResponse(BaseModel):
    """W3 异步下单：立即返回'排队中'，真正的订单由消费者落库。"""

    success: bool
    request_id: str
    order_no: str
    message: str = "排队中"


class OrderResultResponse(BaseModel):
    status: str  # PENDING 排队中 / CREATED 已创建
    order_no: str
    request_id: str | None = None
    message: str
