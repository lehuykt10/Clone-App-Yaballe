import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from db import Base


def new_id() -> str:
    return str(uuid.uuid4())


def now() -> datetime:
    return datetime.now(timezone.utc)


class Money(TypeDecorator):
    """Exact decimal stored as integer cents (SQLite has no decimal type)."""

    impl = Integer
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else int((Decimal(value) * 100).to_integral_value())

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(value) / 100


class UTCDateTime(TypeDecorator):
    """Always returns aware UTC datetimes (SQLite drops the timezone)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


DEFAULT_SETTINGS: dict[str, Any] = {
    "profit_percent": 30.0,
    "profit_fixed": 1.0,
    "fee_percent": 13.6,
    "fee_fixed": 0.4,
    "ad_percent": 0.0,
    "price_ending": 0.99,  # null = no rounding
    "price_tiers": [],  # [{min, max, profit_percent, profit_fixed}] on source cost
    "quantity": 2,
    "min_source_stock": 5,
    "monitor_minutes": 60,
    "blocked_words": [],
    "telegram_chat_id": "",
}


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(100))
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    # Encrypted {access_token, refresh_token, expires_at, refresh_expires_at, account}
    aliexpress: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)

    @property
    def prefs(self) -> dict[str, Any]:
        return {**DEFAULT_SETTINGS, **(self.settings or {})}


class EbayAccount(Base):
    __tablename__ = "ebay_accounts"
    __table_args__ = (UniqueConstraint("user_id", "username", "marketplace"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    username: Mapped[str] = mapped_column(String(120))
    mode: Mapped[str] = mapped_column(String(10))  # api | demo
    marketplace: Mapped[str] = mapped_column(String(20), default="EBAY_US")
    tokens: Mapped[str | None] = mapped_column(Text)  # encrypted
    # {payment_policy_id, return_policy_id, fulfillment_policy_id, location_key}
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    orders_synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)


class Listing(Base):
    __tablename__ = "listings"
    __table_args__ = (UniqueConstraint("account_id", "source_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("ebay_accounts.id"), index=True)
    source_id: Mapped[str] = mapped_column(String(30))
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)  # product data is fake

    # importing | draft | publishing | active | out_of_stock | ended | error
    status: Mapped[str] = mapped_column(String(20), default="importing", index=True)
    error: Mapped[str | None] = mapped_column(Text)

    source_title: Mapped[str] = mapped_column(Text, default="")
    title: Mapped[str] = mapped_column(String(80), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    images: Mapped[list] = mapped_column(JSON, default=list)
    aspects: Mapped[dict] = mapped_column(JSON, default=dict)  # name -> [values]
    category_id: Mapped[str] = mapped_column(String(20), default="")
    category_name: Mapped[str] = mapped_column(String(300), default="")
    vero_hits: Mapped[list] = mapped_column(JSON, default=list)
    vero_ack: Mapped[bool] = mapped_column(Boolean, default=False)

    shipping_cost: Mapped[Decimal] = mapped_column(Money, default=Decimal(0))
    shipping_service: Mapped[str] = mapped_column(String(100), default="")
    shipping_days: Mapped[int | None] = mapped_column(Integer)

    ebay_item_id: Mapped[str | None] = mapped_column(String(30))
    monitor_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    check_failures: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)

    account: Mapped[EbayAccount] = relationship(lazy="selectin")
    variants: Mapped[list["Variant"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="Variant.position"
    )

    @property
    def source_url(self) -> str:
        return f"https://www.aliexpress.com/item/{self.source_id}.html"

    @property
    def group_key(self) -> str:
        return f"DP-{self.id[:13]}"


class Variant(Base):
    __tablename__ = "variants"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    listing_id: Mapped[str] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    sku: Mapped[str] = mapped_column(String(50), unique=True)  # eBay SKU
    source_sku_id: Mapped[str] = mapped_column(String(50))
    source_sku_attr: Mapped[str] = mapped_column(Text, default="")
    options: Mapped[dict] = mapped_column(JSON, default=dict)  # {"Color": "Red"}
    image: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    source_price: Mapped[Decimal] = mapped_column(Money)
    source_stock: Mapped[int] = mapped_column(Integer, default=0)
    # What eBay currently shows (once published)
    price: Mapped[Decimal] = mapped_column(Money)
    quantity: Mapped[int] = mapped_column(Integer, default=0)
    price_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    offer_id: Mapped[str | None] = mapped_column(String(30))


class Event(Base):
    """History log + user alerts (price, stock, order, errors)."""

    __tablename__ = "events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    listing_id: Mapped[str | None] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now, index=True)


class Order(Base):
    """One row per eBay order line item; each maps to one AliExpress order."""

    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("account_id", "line_item_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("ebay_accounts.id"))
    variant_id: Mapped[str | None] = mapped_column(ForeignKey("variants.id", ondelete="SET NULL"))
    ebay_order_id: Mapped[str] = mapped_column(String(50), index=True)
    line_item_id: Mapped[str] = mapped_column(String(50))
    title: Mapped[str] = mapped_column(Text, default="")
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    sale_total: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    buyer_username: Mapped[str] = mapped_column(String(100), default="", index=True)
    ship_to: Mapped[str | None] = mapped_column(Text)  # encrypted address
    # pending | ordering | check | ordered | shipped | cancelled
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    error: Mapped[str | None] = mapped_column(Text)
    source_order_id: Mapped[str | None] = mapped_column(String(50))
    source_cost: Mapped[Decimal | None] = mapped_column(Money)
    tracking_number: Mapped[str | None] = mapped_column(String(100))
    ordered_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=now)

    account: Mapped[EbayAccount] = relationship(lazy="selectin")
    variant: Mapped[Variant | None] = relationship(lazy="selectin")
