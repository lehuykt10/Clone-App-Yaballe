import random
from datetime import timedelta
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from api.deps import Db, Me, ok, owned
from errors import AppError
from models import EbayAccount, Event, Listing, Order, Variant, now
from security import decrypt
from services import pricing
from services.orders import place_source_order, push_tracking, store_order, sync_account, sync_tracking

router = APIRouter(prefix="/api", tags=["orders"])
PAGE = 50


def view(o: Order, prefs: dict[str, Any], source_ids: dict[str, str]) -> dict[str, Any]:
    source = source_ids.get(o.variant.listing_id) if o.variant else None
    return {
        "id": o.id, "ebay_order_id": o.ebay_order_id, "title": o.title, "options": o.options,
        "quantity": o.quantity, "sale_total": o.sale_total, "currency": o.currency, "status": o.status,
        "error": o.error, "source_order_id": o.source_order_id, "source_cost": o.source_cost,
        "profit": pricing.net_profit(o.sale_total, o.source_cost, prefs) if o.source_cost is not None else None,
        "tracking_number": o.tracking_number, "ship_to": decrypt(o.ship_to) if o.ship_to else None,
        "listing_id": o.variant.listing_id if o.variant else None, "account": o.account.username,
        "source_url": f"https://www.aliexpress.com/item/{source}.html" if source and o.account.mode != "demo" else None,
        "created_at": o.created_at,
    }


@router.get("/orders")
async def index(user: Me, db: Db, status: str = "", page: int = 1):
    where = [Order.user_id == user.id] + ([Order.status == status] if status else [])
    total = await db.scalar(select(func.count()).select_from(Order).where(*where))
    rows = list(await db.scalars(select(Order).where(*where).order_by(Order.created_at.desc(), Order.id)
                                 .limit(PAGE).offset((max(page, 1) - 1) * PAGE)))
    listing_ids = {o.variant.listing_id for o in rows if o.variant}
    sources = dict((await db.execute(select(Listing.id, Listing.source_id)
                                     .where(Listing.id.in_(listing_ids)))).all())
    return ok([view(o, user.prefs, sources) for o in rows], total=total, page=page, pages=max(1, -(-total // PAGE)))


@router.post("/orders/sync")
async def sync(user: Me, db: Db):
    new = 0
    accounts = list(await db.scalars(select(EbayAccount).where(EbayAccount.user_id == user.id)))
    for account in accounts:
        new += await sync_account(db, user, account)
    return ok({"new": new})


class PlaceBody(BaseModel):
    accept_loss: bool = False


@router.post("/orders/{order_id}/place")
async def place(order_id: str, body: PlaceBody, user: Me, db: Db):
    order = await owned(db, Order, order_id, user)
    await place_source_order(db, user, order, body.accept_loss)
    return ok()


class ManualBody(BaseModel):
    source_order_id: str = Field(pattern=r"^\d{8,30}$")
    source_cost: float = Field(ge=0, le=100000)


@router.post("/orders/{order_id}/manual")
async def manual(order_id: str, body: ManualBody, user: Me, db: Db):
    """The user ordered on AliExpress by hand."""
    order = await owned(db, Order, order_id, user)
    if order.status not in ("pending", "check"):
        raise AppError("Đơn này đã được xử lý.", 409)
    order.status, order.error, order.ordered_at = "ordered", None, now()
    order.source_order_id, order.source_cost = body.source_order_id, body.source_cost
    await db.commit()
    return ok()


@router.post("/orders/{order_id}/reset")
async def reset(order_id: str, user: Me, db: Db):
    """The user confirmed that no AliExpress order exists after an unclear result."""
    order = await owned(db, Order, order_id, user)
    stuck = order.status == "ordering" and order.created_at < now() - timedelta(minutes=10)
    if order.status != "check" and not stuck:
        raise AppError("Đơn này không cần đặt lại.", 409)
    order.status, order.error = "pending", None
    await db.commit()
    return ok()


class TrackingBody(BaseModel):
    number: str = Field(default="", max_length=60)  # empty = ask AliExpress


@router.post("/orders/{order_id}/tracking")
async def tracking(order_id: str, body: TrackingBody, user: Me, db: Db):
    order = await owned(db, Order, order_id, user)
    if order.status != "ordered":
        raise AppError("Chỉ cập nhật tracking cho đơn đã đặt hàng.", 409)
    if body.number:
        await push_tracking(db, user, order, body.number)
    elif not order.source_order_id:
        raise AppError("Đơn chưa có mã đơn AliExpress.")
    elif not await sync_tracking(db, user, order):
        raise AppError(order.error or "AliExpress chưa có mã tracking cho đơn này.", 404)
    return ok()


@router.post("/orders/demo")
async def demo_order(user: Me, db: Db):
    """Simulate a sale on the demo account."""
    variant = await db.scalar(select(Variant).join(Listing).join(EbayAccount).where(
        Listing.user_id == user.id, EbayAccount.mode == "demo", Listing.status == "active",
        Variant.quantity > 0, Variant.enabled).order_by(func.random()).limit(1))
    if not variant:
        raise AppError("Cần có ít nhất 1 sản phẩm demo đang bán và còn hàng.")
    listing = await db.get(Listing, variant.listing_id)
    n = random.randint(10**9, 10**10)
    await store_order(db, user, listing.account, {
        "orderId": f"DEMO-{n}", "orderPaymentStatus": "PAID", "buyer": {"username": "demo-buyer"},
        "lineItems": [{"lineItemId": str(n), "sku": variant.sku, "title": listing.title, "quantity": 1,
                       "lineItemCost": {"value": str(variant.price), "currency": "USD"}}],
        "fulfillmentStartInstructions": [{"shippingStep": {"shipTo": {
            "fullName": "Demo Buyer", "primaryPhone": {"phoneNumber": "2025550123"},
            "contactAddress": {"addressLine1": "1 Example Street", "city": "Springfield", "stateOrProvince": "IL",
                               "postalCode": "62701", "countryCode": "US"}}}}],
    })
    await db.commit()
    return ok()


@router.get("/dashboard")
async def dashboard(user: Me, db: Db):
    prefs = user.prefs
    counts = dict((await db.execute(select(Listing.status, func.count()).where(Listing.user_id == user.id)
                                    .group_by(Listing.status))).all())
    order_counts = dict((await db.execute(select(Order.status, func.count()).where(Order.user_id == user.id)
                                          .group_by(Order.status))).all())
    recent = await db.scalars(select(Order).where(
        Order.user_id == user.id, Order.status != "cancelled", Order.created_at > now() - timedelta(days=30)))
    totals: dict[str, dict[str, Any]] = {}  # currencies are never added together
    for o in recent:
        t = totals.setdefault(o.currency, {"currency": o.currency, "orders": 0, "revenue": 0, "profit": 0,
                                           "without_cost": 0})
        t["orders"] += 1
        t["revenue"] += o.sale_total
        if o.source_cost is None:
            t["without_cost"] += 1
        else:
            t["profit"] += pricing.net_profit(o.sale_total, o.source_cost, prefs)
    events = await db.scalars(select(Event).where(Event.user_id == user.id).order_by(Event.created_at.desc()).limit(12))
    return ok({"listings": counts, "orders": order_counts, "last_30_days": list(totals.values()),
               "events": [_event(e) for e in events]})


def _event(e: Event) -> dict[str, Any]:
    return {"id": e.id, "kind": e.kind, "message": e.message, "listing_id": e.listing_id, "created_at": e.created_at}


@router.get("/events")
async def events(user: Me, db: Db, kind: str = "", page: int = 1):
    where = [Event.user_id == user.id] + ([Event.kind == kind] if kind else [])
    total = await db.scalar(select(func.count()).select_from(Event).where(*where))
    rows = await db.scalars(select(Event).where(*where).order_by(Event.created_at.desc())
                            .limit(PAGE).offset((max(page, 1) - 1) * PAGE))
    return ok([_event(e) for e in rows], total=total, page=page, pages=max(1, -(-total // PAGE)))
