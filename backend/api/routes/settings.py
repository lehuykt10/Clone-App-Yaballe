from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator

from api.deps import Db, Me, ok
from services import pricing

router = APIRouter(prefix="/api/settings", tags=["settings"])

Pct = Annotated[float, Field(ge=0, le=1000)]
Amount = Annotated[float, Field(ge=0, le=100000)]


class Tier(BaseModel):
    min: Amount
    max: Amount
    profit_percent: Pct
    profit_fixed: Amount


class Prefs(BaseModel):
    profit_percent: Pct
    profit_fixed: Amount
    fee_percent: Annotated[float, Field(ge=0, le=50)]
    fee_fixed: Annotated[float, Field(ge=0, le=10)]
    ad_percent: Annotated[float, Field(ge=0, le=40)]
    price_ending: Annotated[float, Field(ge=0, lt=1)] | None
    price_tiers: Annotated[list[Tier], Field(max_length=20)]
    quantity: Annotated[int, Field(ge=1, le=100)]
    min_source_stock: Annotated[int, Field(ge=1, le=10000)]
    monitor_minutes: Annotated[int, Field(ge=15, le=1440)]
    blocked_words: Annotated[list[Annotated[str, Field(max_length=80)]], Field(max_length=2000)]
    telegram_chat_id: Annotated[str, Field(max_length=40, pattern=r"^-?\d*$")]

    @model_validator(mode="after")
    def _tiers(self):
        for tier in self.price_tiers:
            if tier.min >= tier.max:
                raise ValueError("Khoảng giá: 'từ' phải nhỏ hơn 'đến'")
        return self


def _view(prefs: dict) -> dict:
    preview = []
    for cost in (3, 10, 25, 60):
        price = pricing.sell_price(Decimal(cost), prefs)
        preview.append({"cost": cost, "price": float(price),
                        "profit": float(pricing.net_profit(price, Decimal(cost), prefs))})
    return {"prefs": prefs, "preview": preview}


@router.get("")
async def read(user: Me):
    return ok(_view(user.prefs))


@router.put("")
async def write(body: Prefs, user: Me, db: Db):
    user.settings = body.model_dump()
    await db.commit()
    return ok(_view(user.prefs))
