"""eBay orders -> AliExpress orders -> tracking back to eBay."""
import re
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.aliexpress.client import supplier_for
from api.ebay.client import MARKETPLACES, ebay_for, money
from errors import AppError, UpstreamError, UpstreamUnknown
from models import EbayAccount, Listing, Order, User, Variant, now
from security import decrypt, encrypt
from services import pricing
from services.events import log_event

logger = structlog.get_logger()


def parse_address(order: dict[str, Any]) -> dict[str, str]:
    steps = order.get("fulfillmentStartInstructions") or [{}]
    to = (steps[0].get("shippingStep") or {}).get("shipTo") or {}
    addr = to.get("contactAddress") or {}
    return {
        "name": to.get("fullName", ""), "line1": addr.get("addressLine1", ""), "line2": addr.get("addressLine2", ""),
        "city": addr.get("city", ""), "state": addr.get("stateOrProvince", ""), "zip": addr.get("postalCode", ""),
        "country": addr.get("countryCode", ""), "phone": (to.get("primaryPhone") or {}).get("phoneNumber", ""),
    }


def _is_cancelled(order: dict[str, Any]) -> bool:
    state = (order.get("cancelStatus") or {}).get("cancelState", "NONE_REQUESTED")
    return state != "NONE_REQUESTED" or order.get("orderPaymentStatus") in ("FULLY_REFUNDED", "FAILED")


async def store_order(db: AsyncSession, user: User, account: EbayAccount, data: dict[str, Any]) -> int:
    """Save new line items of one eBay order. Returns how many were new."""
    new = 0
    for item in data.get("lineItems", []):
        known = await db.scalar(select(Order).where(
            Order.account_id == account.id, Order.line_item_id == item["lineItemId"]))
        if known:
            if _is_cancelled(data) and known.status in ("pending", "ordered", "check"):
                if known.status != "pending":
                    await log_event(db, user, "order_cancelled", f"Khách đã huỷ đơn {known.ebay_order_id} nhưng đơn "
                                    f"AliExpress {known.source_order_id or ''} đã đặt. Hãy huỷ thủ công.", notify=True)
                known.status = "cancelled"
            continue
        if _is_cancelled(data) or data.get("orderPaymentStatus") != "PAID":
            continue
        variant = await db.scalar(select(Variant).join(Listing).where(
            Variant.sku == (item.get("sku") or ""), Listing.user_id == user.id))
        quantity = int(item.get("quantity", 1))
        total = money(item.get("lineItemCost")) + money((item.get("deliveryCost") or {}).get("shippingCost"))
        order = Order(
            user_id=user.id, account_id=account.id, variant_id=variant.id if variant else None,
            ebay_order_id=data["orderId"], line_item_id=item["lineItemId"], title=item.get("title", ""),
            options=variant.options if variant else {}, quantity=quantity, sale_total=total,
            currency=(item.get("lineItemCost") or {}).get("currency", MARKETPLACES[account.marketplace]["currency"]),
            buyer_username=(data.get("buyer") or {}).get("username", ""), ship_to=encrypt(parse_address(data)),
        )
        if data.get("creationDate"):
            order.created_at = datetime.fromisoformat(data["creationDate"].replace("Z", "+00:00"))
        db.add(order)
        if variant:
            # eBay already lowered its quantity; mirror that so the monitor tops it up again.
            variant.quantity = max(0, variant.quantity - quantity)
        new += 1
        await log_event(db, user, "order", f"Đơn mới {data['orderId']}: {item.get('title', '')} – "
                        f"{total} {order.currency}", variant.listing_id if variant else None, notify=True)
    return new


async def sync_account(db: AsyncSession, user: User, account: EbayAccount) -> int:
    client = await ebay_for(account)
    new = sum([await store_order(db, user, account, o) for o in await client.open_orders()])
    account.orders_synced_at = now()
    await db.commit()
    return new


def build_address(ship_to: dict[str, str]) -> dict[str, str]:
    missing = [k for k in ("name", "line1", "city", "zip", "country") if not ship_to.get(k)]
    if missing:
        raise AppError("Địa chỉ người mua thiếu: " + ", ".join(missing) + ". Hãy đặt hàng thủ công.")
    digits = re.sub(r"\D", "", ship_to["phone"])
    dial = {"US": "1", "CA": "1", "GB": "44", "AU": "61"}.get(ship_to["country"], "")
    if dial and digits.startswith(dial) and len(digits) > 10:
        digits = digits[len(dial):]
    if not digits:
        raise AppError("Đơn không có số điện thoại, AliExpress bắt buộc phải có. Hãy đặt hàng thủ công.")
    return {
        "contact_person": ship_to["name"], "full_name": ship_to["name"], "address": ship_to["line1"],
        "address2": ship_to["line2"], "city": ship_to["city"], "province": ship_to["state"] or ship_to["city"],
        "zip": ship_to["zip"], "country": ship_to["country"], "mobile_no": digits, "phone_country": dial,
        "locale": "en_US",
    }


async def place_source_order(db: AsyncSession, user: User, order: Order, accept_loss: bool) -> None:
    """Create the AliExpress order. The user still pays for it on AliExpress."""
    if not order.variant:
        raise AppError("Đơn này không khớp với listing nào trong hệ thống. Hãy đặt thủ công và nhập mã đơn.")
    listing = await db.get(Listing, order.variant.listing_id)
    address = build_address(decrypt(order.ship_to)) if order.ship_to else None
    if not address:
        raise AppError("Dữ liệu người mua đã bị xoá.")

    live = await (await ebay_for(order.account)).get_order(order.ebay_order_id)
    if _is_cancelled(live):
        order.status = "cancelled"
        await db.commit()
        raise AppError("Khách đã yêu cầu huỷ hoặc đơn đã hoàn tiền trên eBay, không đặt hàng.", 409)

    supplier = await supplier_for(user, demo=listing.is_demo)
    site = MARKETPLACES[order.account.marketplace]
    product = await supplier.fetch(listing.source_id, site["country"], site["currency"])
    src = next((v for v in product.variants if v.sku_id == order.variant.source_sku_id), None)
    if not product.available or not src or src.stock < order.quantity:
        raise AppError("Nguồn AliExpress không còn đủ hàng cho đơn này.", 409)
    # Upper estimate: some sellers charge less than one freight fee per extra unit.
    cost = (src.price + product.shipping_cost) * order.quantity
    profit = pricing.net_profit(order.sale_total, cost, user.prefs)
    if profit < 0 and not accept_loss:
        raise AppError(f"Đơn này đang lỗ khoảng {-profit} {order.currency} (giá vốn hiện tại {cost}).", 422)

    # Atomic claim: two clicks can never create two AliExpress orders.
    claimed = await db.execute(update(Order).where(Order.id == order.id, Order.status == "pending")
                               .values(status="ordering", error=None))
    await db.commit()
    if claimed.rowcount != 1:
        raise AppError("Đơn này đang được đặt hoặc đã đặt rồi.", 409)
    try:
        source_id = await supplier.place_order([{
            "product_id": int(listing.source_id), "sku_attr": src.sku_attr, "product_count": order.quantity,
            "logistics_service_name": product.shipping_service,
        }], address)
        if not source_id:
            raise UpstreamUnknown("AliExpress không trả về mã đơn.")
    except UpstreamUnknown as exc:
        order.status = "check"
        order.error = f"{exc.message} Đơn CÓ THỂ đã được tạo: kiểm tra trên AliExpress trước khi đặt lại."
    except UpstreamError as exc:
        order.status, order.error = "pending", exc.message
    except BaseException:
        order.status, order.error = "check", "Bị gián đoạn khi đặt. Kiểm tra trên AliExpress trước khi đặt lại."
        await db.commit()
        raise
    else:
        order.status, order.error = "ordered", None
        order.source_order_id, order.source_cost, order.ordered_at = source_id, cost, now()
        await log_event(db, user, "source_order", f"Đã tạo đơn AliExpress {source_id} cho đơn eBay "
                        f"{order.ebay_order_id}. Hãy thanh toán trên AliExpress.", listing.id)
    await db.commit()
    if order.status != "ordered":
        raise AppError(order.error, 502)


def carrier_for(number: str, service: str) -> str:
    if re.fullmatch(r"9[2-5]\d{18,24}", number):
        return "USPS"
    if re.fullmatch(r"1Z[0-9A-Z]{16}", number):
        return "UPS"
    return "Other"


async def push_tracking(db: AsyncSession, user: User, order: Order, number: str, service: str = "") -> None:
    number = re.sub(r"[^0-9A-Za-z]", "", number)  # eBay accepts letters and digits only
    if not number:
        raise AppError("Mã tracking không hợp lệ.")
    client = await ebay_for(order.account)
    # An earlier attempt may have reached eBay without us hearing back.
    if (await client.get_order(order.ebay_order_id)).get("orderFulfillmentStatus") != "FULFILLED":
        await client.add_tracking(order.ebay_order_id, order.line_item_id, order.quantity, number,
                                  carrier_for(number, service))
    order.tracking_number, order.status, order.error = number, "shipped", None
    await log_event(db, user, "tracking", f"Đã cập nhật tracking {number} cho đơn {order.ebay_order_id}", notify=True)
    await db.commit()


async def sync_tracking(db: AsyncSession, user: User, order: Order) -> bool:
    supplier = await supplier_for(user, demo=(order.source_order_id or "").startswith("DEMO"))
    # An AliExpress checkout can be split into several orders; the first with tracking is used.
    for source_id in (order.source_order_id or "").split(","):
        info = await supplier.get_order(source_id)
        if info.tracking:
            await push_tracking(db, user, order, *info.tracking[0])
            return True
        if info.cancelled:
            order.error = f"Đơn AliExpress {source_id} đã bị huỷ."
            await log_event(db, user, "source_cancelled", f"{order.error} (đơn eBay {order.ebay_order_id})", notify=True)
            order.status, order.source_order_id = "pending", None
            await db.commit()
            return False
    return False
