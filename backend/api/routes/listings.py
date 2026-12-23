from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from api.aliexpress.client import parse_product_id
from api.deps import Db, Me, ok, owned
from api.ebay.client import MARKETPLACES, ebay_for
from errors import AppError
from jobs.monitor import LIVE, run_check
from models import EbayAccount, Event, Listing, Variant
from services import content, pricing
from services.csv_export import export
from services.events import log_event
from services.listings import claim_for_publish, end_listing, import_listing, publish_listing

router = APIRouter(prefix="/api/listings", tags=["listings"])

BULK_MAX = 100
PAGE = 50


def summary(item: Listing, prefs: dict[str, Any]) -> dict[str, Any]:
    variants = [v for v in item.variants if v.enabled]
    prices = [v.price for v in variants]
    profits = [pricing.net_profit(v.price, v.source_price + item.shipping_cost, prefs) for v in variants]
    live_host = "https://www.ebay.com/itm/"
    return {
        "id": item.id, "source_id": item.source_id, "source_url": item.source_url, "is_demo": item.is_demo,
        "title": item.title or f"AliExpress #{item.source_id}", "image": item.images[0] if item.images else None,
        "status": item.status, "error": item.error, "vero_hits": item.vero_hits,
        "currency": MARKETPLACES[item.account.marketplace]["currency"], "account": item.account.username,
        "variant_count": len(variants), "quantity": sum(v.quantity for v in variants),
        "price_min": min(prices, default=None), "price_max": max(prices, default=None),
        "profit_min": min(profits, default=None),
        "ebay_item_id": item.ebay_item_id,
        "ebay_url": live_host + item.ebay_item_id if item.ebay_item_id and not item.is_demo else None,
        "last_checked_at": item.last_checked_at, "monitor_enabled": item.monitor_enabled,
    }


def detail(item: Listing, prefs: dict[str, Any]) -> dict[str, Any]:
    return {
        **summary(item, prefs),
        "source_title": item.source_title, "ebay_title": item.title, "description": item.description,
        "images": item.images, "aspects": item.aspects, "category_id": item.category_id,
        "category_name": item.category_name, "vero_ack": item.vero_ack, "shipping_cost": item.shipping_cost,
        "shipping_service": item.shipping_service, "shipping_days": item.shipping_days, "account_id": item.account_id,
        "variants": [{
            "id": v.id, "options": v.options, "image": v.image, "enabled": v.enabled, "source_price": v.source_price,
            "source_stock": v.source_stock, "price": v.price, "quantity": v.quantity, "price_locked": v.price_locked,
            "profit": pricing.net_profit(v.price, v.source_price + item.shipping_cost, prefs),
        } for v in item.variants],
    }


class ImportBody(BaseModel):
    account_id: str
    text: str = Field(max_length=50_000)  # URLs or IDs separated by whitespace, commas or lines


@router.post("/import")
async def import_products(body: ImportBody, user: Me, db: Db, tasks: BackgroundTasks):
    account = await owned(db, EbayAccount, body.account_id, user)
    tokens = [t for t in body.text.replace(",", " ").replace(";", " ").replace('"', " ").split() if t]
    ids, invalid = [], []
    for token in tokens:
        pid = parse_product_id(token)
        (ids if pid else invalid).append(pid or token)
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise AppError("Không tìm thấy link hoặc mã sản phẩm AliExpress nào. Link rút gọn (a.aliexpress.com) "
                       "cần được mở ra và chép lại link đầy đủ.")
    if len(ids) > BULK_MAX:
        raise AppError(f"Mỗi lần chỉ import tối đa {BULK_MAX} sản phẩm.")
    existing = set(await db.scalars(select(Listing.source_id).where(
        Listing.account_id == account.id, Listing.source_id.in_(ids))))
    rows = [Listing(user_id=user.id, account_id=account.id, source_id=i) for i in ids if i not in existing]
    db.add_all(rows)
    await db.commit()
    for row in rows:  # sequential: stays inside AliExpress rate limits
        tasks.add_task(import_listing, row.id)
    return ok({"created": [r.id for r in rows], "duplicates": sorted(existing), "invalid": invalid[:20]})


@router.get("")
async def index(user: Me, db: Db, status: str = "", q: str = "", page: Annotated[int, Field(ge=1)] = 1):
    where = [Listing.user_id == user.id]
    if status:
        where.append(Listing.status == status)
    if q:
        where.append(Listing.title.icontains(q, autoescape=True) | (Listing.source_id == q)
                     | (Listing.ebay_item_id == q))
    total = await db.scalar(select(func.count()).select_from(Listing).where(*where))
    rows = await db.scalars(select(Listing).where(*where).order_by(Listing.created_at.desc(), Listing.id)
                            .limit(PAGE).offset((page - 1) * PAGE))
    prefs = user.prefs
    return ok([summary(r, prefs) for r in rows], total=total, page=page, pages=max(1, -(-total // PAGE)))


class Ids(BaseModel):
    ids: Annotated[list[str], Field(min_length=1, max_length=BULK_MAX)]


@router.post("/publish")
async def publish(body: Ids, user: Me, db: Db, tasks: BackgroundTasks):
    started = 0
    for listing_id in dict.fromkeys(body.ids):
        if await claim_for_publish(db, user.id, listing_id):
            tasks.add_task(publish_listing, listing_id)
            started += 1
    if not started:
        raise AppError("Không có sản phẩm nào ở trạng thái có thể đăng.")
    return ok({"started": started})


@router.post("/export")
async def export_csv(body: Ids, user: Me, db: Db):
    rows = list(await db.scalars(select(Listing).where(
        Listing.user_id == user.id, Listing.id.in_(body.ids), Listing.title != "")))
    if not rows:
        raise AppError("Chưa có sản phẩm nào để xuất.")
    if any(r.is_demo for r in rows):
        raise AppError("Không xuất sản phẩm demo.")
    if len({r.account.marketplace for r in rows}) > 1:
        raise AppError("Chỉ xuất được các sản phẩm cùng một site eBay.")
    for r in rows:
        if r.vero_hits and not r.vero_ack:
            raise AppError(f"“{r.title}” có từ khoá rủi ro VeRO, hãy xem lại và xác nhận trước.")
    return Response("\ufeff" + export(rows), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=ebay-upload.csv"})


@router.get("/{listing_id}")
async def show(listing_id: str, user: Me, db: Db):
    item = await owned(db, Listing, listing_id, user)
    events = await db.scalars(select(Event).where(Event.listing_id == item.id)
                              .order_by(Event.created_at.desc()).limit(30))
    return ok({**detail(item, user.prefs), "events": [
        {"kind": e.kind, "message": e.message, "created_at": e.created_at} for e in events]})


class VariantEdit(BaseModel):
    id: str
    enabled: bool
    price: Annotated[Decimal, Field(gt=0, le=100000, decimal_places=2)]
    price_locked: bool


class ListingEdit(BaseModel):
    title: Annotated[str, Field(max_length=content.TITLE_MAX)]
    description: Annotated[str, Field(max_length=100_000)]
    images: Annotated[list[Annotated[str, Field(pattern=r"^https://", max_length=1000)]], Field(max_length=24)]
    aspects: dict[Annotated[str, Field(max_length=40)], list[Annotated[str, Field(max_length=65)]]]
    category_id: Annotated[str, Field(pattern=r"^\d*$", max_length=20)]
    category_name: Annotated[str, Field(max_length=300)]
    vero_ack: bool
    monitor_enabled: bool
    variants: list[VariantEdit]


@router.put("/{listing_id}")
async def edit(listing_id: str, body: ListingEdit, user: Me, db: Db):
    item = await owned(db, Listing, listing_id, user)
    if item.status in ("importing", "publishing") or not item.variants:
        raise AppError("Sản phẩm đang được xử lý, hãy thử lại sau.", 409)
    live = item.status in LIVE
    edits = {v.id: v for v in body.variants}
    prefs = user.prefs

    def wanted(v: Variant) -> Decimal:
        e = edits[v.id]
        return e.price if e.price_locked else pricing.sell_price(v.source_price + item.shipping_cost, prefs)

    chosen = [v for v in item.variants if v.id in edits]
    if live:  # content of a live listing is edited on eBay; here only price, lock and monitoring
        changed = [v for v in chosen if v.enabled and v.offer_id and wanted(v) != v.price]
        if changed:
            failed = await (await ebay_for(item.account)).update_price_quantity([
                {"sku": v.sku, "offer_id": v.offer_id, "price": wanted(v), "quantity": v.quantity} for v in changed])
            if failed:
                raise AppError("eBay từ chối cập nhật: " + "; ".join(sorted(set(failed.values()))), 502)
    else:
        item.title, item.description = " ".join(body.title.split()), body.description
        item.images = body.images
        item.aspects = {k.strip(): [x.strip() for x in v if x.strip()] for k, v in body.aspects.items() if k.strip()}
        item.category_id, item.category_name = body.category_id, body.category_name
        hits = content.vero_scan(f"{item.source_title} {item.title}", prefs["blocked_words"])
        # An acknowledgement covers only the hits that were on screen.
        item.vero_ack = body.vero_ack and set(hits) <= set(item.vero_hits)
        item.vero_hits = hits
        for v in chosen:
            v.enabled = edits[v.id].enabled
    for v in chosen:
        new = wanted(v)
        if live and new != v.price:
            await log_event(db, user, "updated", f"{item.title}: sửa giá {v.price} → {new}", item.id)
        v.price, v.price_locked = new, edits[v.id].price_locked
    item.monitor_enabled = body.monitor_enabled
    await db.commit()
    return ok(detail(item, prefs))


@router.get("/{listing_id}/categories")
async def categories(listing_id: str, q: str, user: Me, db: Db):
    item = await owned(db, Listing, listing_id, user)
    data = await (await ebay_for(item.account)).suggest_categories(q)
    await db.commit()
    return ok(data)


@router.get("/{listing_id}/required-aspects")
async def required(listing_id: str, category_id: str, user: Me, db: Db):
    item = await owned(db, Listing, listing_id, user)
    data = await (await ebay_for(item.account)).required_aspects(category_id)
    await db.commit()
    return ok(data)


@router.post("/{listing_id}/check")
async def check_now(listing_id: str, user: Me, db: Db):
    item = await owned(db, Listing, listing_id, user)
    if item.status not in LIVE:
        raise AppError("Chỉ kiểm tra được sản phẩm đang bán.")
    await run_check(item.id)
    await db.refresh(item)
    if item.error:
        raise AppError(item.error, 502)
    return ok()


@router.post("/{listing_id}/retry-import")
async def retry_import(listing_id: str, user: Me, db: Db, tasks: BackgroundTasks):
    item = await owned(db, Listing, listing_id, user)
    if item.status != "error" or item.title:
        raise AppError("Sản phẩm này không cần import lại.")
    item.status, item.error = "importing", None
    await db.commit()
    tasks.add_task(import_listing, item.id)
    return ok()


@router.post("/{listing_id}/end")
async def end(listing_id: str, user: Me, db: Db):
    item = await owned(db, Listing, listing_id, user)
    if item.status not in LIVE:
        raise AppError("Sản phẩm này không đang bán.")
    await end_listing(db, user, item)
    return ok()


@router.delete("/{listing_id}")
async def delete(listing_id: str, user: Me, db: Db):
    item = await owned(db, Listing, listing_id, user)
    if item.status in (*LIVE, "publishing"):
        raise AppError("Hãy gỡ sản phẩm khỏi eBay trước khi xoá.")
    await db.delete(item)
    await db.commit()
    return ok()
