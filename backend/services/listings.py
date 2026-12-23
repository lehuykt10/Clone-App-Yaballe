"""Import from AliExpress, publish to eBay, end listings."""
import re
from typing import Any

import structlog
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from api.aliexpress.client import SourceProduct, SourceVariant, supplier_for
from api.ebay.client import MARKETPLACES, ebay_for
from db import Session
from errors import AppError
from models import Listing, User, Variant, now
from services import content, pricing
from services.events import log_event

logger = structlog.get_logger()

MAX_VARIANTS = 250  # eBay limit
VALUE_MAX = 50  # eBay limit for a variation value
ASPECT_MAX = 65


def target_quantity(stock: int, prefs: dict[str, Any]) -> int:
    if stock <= 0 or stock < prefs["min_source_stock"]:
        return 0
    return min(prefs["quantity"], stock)


async def friendly_error(exc: Exception, where: str, **ctx: Any) -> str:
    if isinstance(exc, AppError):
        return exc.message
    logger.exception(where, **ctx)
    return "Lỗi hệ thống, hãy thử lại."


# ---------------------------------------------------------------- import
def _unique_options(variants: list[SourceVariant]) -> list[dict[str, str]]:
    """Trim option values to eBay's limit while keeping every combination distinct."""
    names = [n for n in dict.fromkeys(n for v in variants for n in v.options)
             if len({v.options.get(n) for v in variants}) > 1]
    if not names and len(variants) > 1:  # the source gives no way to tell them apart
        return [{"Style": f"Style {i}"} for i in range(1, len(variants) + 1)]
    seen: set[tuple] = set()
    out = []
    for v in variants:
        opts = {n: (v.options.get(n) or "Default")[:VALUE_MAX] for n in names}
        n = 2
        while names and tuple(opts.values()) in seen:
            suffix = f" ({n})"
            first = names[0]
            opts[first] = (v.options.get(first) or "Default")[:VALUE_MAX - len(suffix)] + suffix
            n += 1
        seen.add(tuple(opts.values()))
        out.append(opts)
    return out


async def fill_listing(listing: Listing, product: SourceProduct, prefs: dict[str, Any]) -> None:
    if not product.available:
        raise AppError("Sản phẩm này đã ngừng bán trên AliExpress.")
    if not product.variants:
        raise AppError("Không đọc được giá/phân loại của sản phẩm.")
    if len(product.variants) > MAX_VARIANTS:
        raise AppError(f"Sản phẩm có {len(product.variants)} phân loại, eBay cho tối đa {MAX_VARIANTS}.")

    listing.is_demo = product.is_demo
    listing.source_title = product.title
    listing.title = await content.ai_title(product.title) or content.clean_title(product.title)
    listing.images = product.images[:24]
    listing.shipping_cost = product.shipping_cost
    listing.shipping_service = product.shipping_service
    listing.shipping_days = product.shipping_days

    options = _unique_options(product.variants)
    varying = {n.lower() for n in options[0]} if options else set()
    aspects = {k[:40]: list(dict.fromkeys(x[:ASPECT_MAX] for x in v)) for k, v in product.properties.items()
               if k.lower() not in varying and k.lower() not in ("brand name", "brand", "origin", "choice", "cn")}
    # Options with a single value are not variations, but eBay may still require them (e.g. Color).
    for name, value in product.variants[0].options.items():
        if name.lower() not in varying and value and name.lower() not in {k.lower() for k in aspects}:
            aspects[name[:40]] = [value[:ASPECT_MAX]]
    brand = next((v[0] for k, v in product.properties.items() if k.lower() in ("brand name", "brand")), "")
    aspects["Brand"] = ["Unbranded"]
    listing.aspects = aspects
    listing.vero_hits = content.vero_scan(f"{product.title} {brand}", prefs["blocked_words"])
    listing.description = content.build_description(
        listing.title, {k: v for k, v in aspects.items() if k != "Brand"})

    listing.variants = [Variant(
        position=i, sku=f"{listing.group_key}-{i}", source_sku_id=v.sku_id, source_sku_attr=v.sku_attr,
        options=opts, image=v.image, source_price=v.price, source_stock=v.stock,
        price=pricing.sell_price(v.price + product.shipping_cost, prefs),
        quantity=target_quantity(v.stock, prefs),
    ) for i, (v, opts) in enumerate(zip(product.variants, options))]


async def import_listing(listing_id: str) -> None:
    """Background job: fill a row that was created with status 'importing'."""
    async with Session() as db:
        listing = await db.get(Listing, listing_id)
        if not listing or listing.status != "importing":
            return
        user = await db.get(User, listing.user_id)
        try:
            site = MARKETPLACES[listing.account.marketplace]
            supplier = await supplier_for(user, demo=listing.account.mode == "demo" and not user.aliexpress)
            product = await supplier.fetch(listing.source_id, site["country"], site["currency"])
            await fill_listing(listing, product, user.prefs)
            listing.status, listing.error, listing.last_checked_at = "draft", None, now()
        except Exception as exc:  # background boundary: every failure must reach the user
            listing.status = "error"
            listing.error = await friendly_error(exc, "import_failed", listing_id=listing_id)
            await db.commit()
            return
        try:  # a suggestion only; the user can search manually
            suggestions = await (await ebay_for(listing.account)).suggest_categories(listing.title)
            if suggestions:
                listing.category_id, listing.category_name = suggestions[0]["id"], suggestions[0]["name"]
        except AppError as exc:
            logger.info("category_suggestion_failed", error=exc.message)
        await db.commit()


# ---------------------------------------------------------------- publish
async def refresh_source(listing: Listing, user: User) -> None:
    """A draft may be days old: publish with today's cost and stock, not the imported ones."""
    site = MARKETPLACES[listing.account.marketplace]
    supplier = await supplier_for(user, demo=listing.is_demo)
    product = await supplier.fetch(listing.source_id, site["country"], site["currency"])
    source = {v.sku_id: v for v in product.variants} if product.available else {}
    if any(v.stock > 0 for v in source.values()):
        listing.shipping_cost = product.shipping_cost
        listing.shipping_service = product.shipping_service
        listing.shipping_days = product.shipping_days
    for v in listing.variants:
        src = source.get(v.source_sku_id)
        v.source_stock = src.stock if src else 0
        v.quantity = target_quantity(v.source_stock, user.prefs)
        if src:
            v.source_price = src.price
            if not v.price_locked:
                v.price = pricing.sell_price(src.price + listing.shipping_cost, user.prefs)
    listing.last_checked_at = now()


def check_publishable(listing: Listing, required: list[str]) -> list[Variant]:
    """Everything eBay (or our safety rules) would reject, reported at once."""
    cfg, variants = listing.account.config or {}, [v for v in listing.variants if v.enabled]
    problems = []
    if listing.is_demo and listing.account.mode != "demo":
        problems.append("Sản phẩm demo không thể đăng lên tài khoản eBay thật.")
    if not all(cfg.get(k) for k in ("payment_policy_id", "return_policy_id", "fulfillment_policy_id", "location_key")):
        problems.append("Chưa chọn chính sách bán hàng và kho cho tài khoản eBay (Cài đặt → Tài khoản eBay).")
    if listing.vero_hits and not listing.vero_ack:
        problems.append("Có từ khoá rủi ro VeRO: " + ", ".join(listing.vero_hits) + ". Hãy xem lại và xác nhận.")
    if not listing.title:
        problems.append("Thiếu tiêu đề.")
    if not listing.category_id:
        problems.append("Chưa chọn danh mục eBay.")
    if not listing.images and not listing.is_demo:
        problems.append("Cần ít nhất 1 ảnh.")
    if not variants:
        problems.append("Chưa chọn phân loại nào để bán.")
    elif all(v.quantity == 0 for v in variants):
        problems.append("Tất cả phân loại đều hết hàng ở nguồn.")
    have = {k.lower() for k, v in listing.aspects.items() if any(v)}
    have |= {k.lower() for v in variants for k in v.options}
    missing = [a for a in required if a.lower() not in have]
    if missing:
        problems.append("Thiếu thông số bắt buộc của danh mục: " + ", ".join(missing))
    if problems:
        raise AppError(" ".join(problems))
    return variants


async def _push(listing: Listing, db: AsyncSession) -> str:
    client = await ebay_for(listing.account)
    variants = check_publishable(listing, await client.required_aspects(listing.category_id))
    cfg = listing.account.config
    grouped = len(variants) > 1
    # A name cannot be both an item specific and a variation.
    option_names = {n.lower() for v in variants for n in v.options} if grouped else set()
    aspects = {k: v for k, v in listing.aspects.items() if k.lower() not in option_names}

    for v in variants:
        own = {k: [x] for k, x in v.options.items()}
        images = ([v.image] if v.image else []) + [i for i in listing.images if i != v.image]
        await client.put_item(v.sku, {
            "availability": {"shipToLocationAvailability": {"quantity": v.quantity}},
            "condition": "NEW",
            "product": {
                # In a variation listing the title belongs to the group only (eBay docs).
                **({} if grouped else {"title": listing.title}), "description": listing.description,
                "aspects": {**aspects, **own}, "imageUrls": images[:24],
            },
        })
        v.offer_id = await client.save_offer(v.offer_id, {
            "sku": v.sku, "marketplaceId": client.marketplace, "format": "FIXED_PRICE",
            "availableQuantity": v.quantity, "categoryId": listing.category_id,
            "listingDescription": listing.description,
            "listingPolicies": {
                "paymentPolicyId": cfg["payment_policy_id"], "returnPolicyId": cfg["return_policy_id"],
                "fulfillmentPolicyId": cfg["fulfillment_policy_id"],
            },
            "merchantLocationKey": cfg["location_key"],
            "pricingSummary": {"price": {"value": f"{v.price:.2f}", "currency": client.site["currency"]}},
        })
        await db.commit()  # keep offer ids so a retry updates instead of duplicating

    if not grouped:
        return await client.publish(variants[0].offer_id)
    specs: dict[str, list[str]] = {}
    for v in variants:
        for name, value in v.options.items():
            if value not in specs.setdefault(name, []):
                specs[name].append(value)
    with_image = next((n for n in specs if re.search("colou?r", n, re.I)), next(iter(specs)))
    await client.put_group(listing.group_key, {
        "title": listing.title, "description": listing.description, "aspects": aspects,
        "imageUrls": listing.images[:24], "variantSKUs": [v.sku for v in variants],
        "variesBy": {
            "aspectsImageVariesBy": [with_image] if any(v.image for v in variants) else [],
            "specifications": [{"name": n, "values": vals} for n, vals in specs.items()],
        },
    })
    return await client.publish_group(listing.group_key)


async def claim_for_publish(db: AsyncSession, user_id: str, listing_id: str) -> bool:
    """Atomically move to 'publishing' so a double click cannot publish twice."""
    result = await db.execute(update(Listing).where(
        Listing.id == listing_id, Listing.user_id == user_id, Listing.status.in_(["draft", "error", "ended"]),
        Listing.title != "",
    ).values(status="publishing", error=None))
    await db.commit()
    return result.rowcount == 1


async def publish_listing(listing_id: str) -> None:
    """Background job for a listing already claimed as 'publishing'."""
    async with Session() as db:
        listing = await db.get(Listing, listing_id)
        if not listing or listing.status != "publishing":
            return
        user = await db.get(User, listing.user_id)
        try:
            await refresh_source(listing, user)
            listing.ebay_item_id = await _push(listing, db)
            listing.status, listing.error = "active", None
            await log_event(db, user, "published", f"Đã đăng: {listing.title} (#{listing.ebay_item_id})", listing.id)
        except Exception as exc:  # background boundary
            listing.status = "error"
            listing.error = await friendly_error(exc, "publish_failed", listing_id=listing_id)
        await db.commit()


async def end_listing(db: AsyncSession, user: User, listing: Listing) -> None:
    client = await ebay_for(listing.account)
    offers = [v for v in listing.variants if v.enabled and v.offer_id]
    if len(offers) > 1:
        await client.withdraw_group(listing.group_key)
    elif offers:
        await client.withdraw(offers[0].offer_id)
    listing.status = "ended"
    await log_event(db, user, "ended", f"Đã gỡ khỏi eBay: {listing.title}", listing.id)
    await db.commit()
