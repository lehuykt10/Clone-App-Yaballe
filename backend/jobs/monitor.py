"""Inventory monitor + repricer: AliExpress price/stock -> eBay."""
import asyncio
from datetime import timedelta
from decimal import Decimal

import structlog
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.aliexpress.client import supplier_for
from api.ebay.client import MARKETPLACES, ebay_for
from db import Session
from errors import UpstreamError
from models import Listing, User, now
from services import pricing
from services.events import log_event
from services.listings import friendly_error, target_quantity

logger = structlog.get_logger()

LIVE = ("active", "out_of_stock")
CONCURRENCY = 5
BATCH = 100
# A sudden fall this deep is far more likely bad data than a sale; following it sells at a loss.
SUSPICIOUS_DROP = Decimal("0.5")
FAILURES_BEFORE_ALERT = 3


async def check_listing(db: AsyncSession, user: User, listing: Listing) -> list[str]:
    """Compare with the source and push differences to eBay. Returns readable changes.

    The database keeps what eBay shows, and changes only after eBay accepts the update,
    so anything that fails is simply retried on the next cycle.
    """
    prefs, site = user.prefs, MARKETPLACES[listing.account.marketplace]
    supplier = await supplier_for(user, demo=listing.is_demo)
    product = await supplier.fetch(listing.source_id, site["country"], site["currency"])
    source = {v.sku_id: v for v in product.variants} if product.available else {}
    any_stock = any(v.stock > 0 for v in source.values())
    if any_stock:  # freight is only quoted while something is in stock
        listing.shipping_cost = product.shipping_cost
        listing.shipping_service = product.shipping_service
        listing.shipping_days = product.shipping_days

    rows, changes = [], []
    for v in listing.variants:
        if not v.enabled or not v.offer_id:
            continue
        src = source.get(v.source_sku_id)
        label = " / ".join(v.options.values()) or "Sản phẩm"
        price = v.price
        quantity = target_quantity(src.stock, prefs) if src else 0
        v.source_stock = src.stock if src else 0
        if src and any_stock:
            if src.price < v.source_price * SUSPICIOUS_DROP:
                await log_event(db, user, "suspicious_price", f"{listing.title} – {label}: giá nguồn giảm bất thường "
                                f"{v.source_price} → {src.price}, giữ nguyên giá bán. Hãy kiểm tra.",
                                listing.id, once=True, notify=True)
            else:
                v.source_price = src.price
                cost = src.price + listing.shipping_cost
                if not v.price_locked:
                    price = pricing.sell_price(cost, prefs)
                elif pricing.net_profit(v.price, cost, prefs) < 0:
                    await log_event(db, user, "loss", f"{listing.title} – {label}: giá khoá {v.price} đang LỖ "
                                    f"(giá vốn {cost}).", listing.id, once=True, notify=True)
        if price == v.price and quantity == v.quantity:
            continue
        rows.append({"sku": v.sku, "offer_id": v.offer_id, "price": price, "quantity": quantity})
        if price != v.price:
            changes.append((v.sku, f"{label}: giá {v.price} → {price}"))
        if quantity != v.quantity:
            changes.append((v.sku, f"{label}: tồn kho {v.quantity} → {quantity}"))

    failed: dict[str, str] = {}
    if rows:
        failed = await (await ebay_for(listing.account)).update_price_quantity(rows)
        accepted = {r["sku"]: r for r in rows if r["sku"] not in failed}
        for v in listing.variants:
            if v.sku in accepted:
                v.price, v.quantity = accepted[v.sku]["price"], accepted[v.sku]["quantity"]

    was = listing.status
    listing.status = "active" if any(v.quantity > 0 for v in listing.variants if v.enabled) else "out_of_stock"
    if was != listing.status:
        text = "HẾT HÀNG, đã về 0 trên eBay" if listing.status == "out_of_stock" else "đã CÓ HÀNG lại"
        await log_event(db, user, listing.status, f"{listing.title}: {text}", listing.id, notify=True)
    done = [text for sku, text in changes if sku not in failed]
    if done:
        await log_event(db, user, "updated", f"{listing.title} – " + "; ".join(done), listing.id)
    listing.last_checked_at = now()
    if failed:
        raise UpstreamError("eBay từ chối cập nhật: " + "; ".join(sorted(set(failed.values()))))
    listing.check_failures, listing.error = 0, None
    return done


async def run_check(listing_id: str) -> None:
    async with Session() as db:
        listing = await db.get(Listing, listing_id)
        if not listing or listing.status not in LIVE:
            return
        user = await db.get(User, listing.user_id)
        try:
            await check_listing(db, user, listing)
        except Exception as exc:  # job boundary: one bad listing must not stop the batch
            listing.check_failures += 1
            listing.error = await friendly_error(exc, "monitor_failed", listing_id=listing_id)
            if listing.check_failures == FAILURES_BEFORE_ALERT:
                await log_event(db, user, "monitor_error", f"Không kiểm tra được {listing.title} "
                                f"{FAILURES_BEFORE_ALERT} lần liên tiếp: {listing.error}", listing.id, notify=True)
        await db.commit()


async def monitor_due() -> int:
    """Check every listing whose interval has passed. Returns how many were checked."""
    due: list[str] = []
    async with Session() as db:
        for user in await db.scalars(select(User)):
            cutoff = now() - timedelta(minutes=user.prefs["monitor_minutes"])
            due += await db.scalars(select(Listing.id).where(
                Listing.user_id == user.id, Listing.status.in_(LIVE), Listing.monitor_enabled,
                or_(Listing.last_checked_at.is_(None), Listing.last_checked_at < cutoff),
            ).order_by(Listing.last_checked_at).limit(BATCH))
        # Stamp first: a listing that keeps failing waits its interval instead of looping.
        if due:
            await db.execute(update(Listing).where(Listing.id.in_(due)).values(last_checked_at=now()))
            await db.commit()
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(listing_id: str) -> None:
        async with gate:
            await run_check(listing_id)

    await asyncio.gather(*(one(i) for i in due))
    return len(due)
