from __future__ import annotations

from pydantic import BaseModel, Field


class CreateItemBody(BaseModel):
    sku: str = Field(..., min_length=2, max_length=64, examples=["NV-DOCK-PRO"])
    name: str = Field(..., min_length=2, max_length=200, examples=["NovaDock Pro Thunderbolt 4"])
    category: str = Field(..., min_length=2, max_length=64, examples=["Accessories"])
    unit_price: float = Field(..., ge=0, examples=[229.99])
    stock_quantity: int = Field(..., ge=0, examples=[20])
    reorder_threshold: int = Field(..., ge=0, examples=[5])


class AdjustStockBody(BaseModel):
    delta: int = Field(..., description="Positive for restock, negative for sale/deduction", examples=[15])
    reason: str = Field(default="ADJUSTMENT", examples=["RESTOCK"])


class OrderItemBody(BaseModel):
    item_sku: str = Field(..., min_length=2, max_length=64, examples=["NV-HUB-USBC9"])
    quantity: int = Field(..., gt=0, examples=[2])
    unit_price: float | None = Field(
        default=None,
        ge=0,
        description="Optional; if omitted when deduct_stock=true, unit_price is looked up from spring-inventory.",
    )


class CreateOrderBody(BaseModel):
    customer_id: int = Field(..., gt=0, examples=[1])
    items: list[OrderItemBody] = Field(..., min_length=1)


class ChaosToggleBody(BaseModel):
    enabled: bool = Field(..., description="True to simulate an outage for this service, False to restore it")


class ChatMessage(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    content: str = Field(..., min_length=1)


class ChatRequestBody(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000, examples=["Which low-stock items are top sellers, and what is our VIP stockout policy?"])
    history: list[ChatMessage] = Field(default_factory=list)
