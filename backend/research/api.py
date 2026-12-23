import csv
import io
import os
from datetime import timedelta
from typing import Annotated, Any, Dict, List, Literal, Optional

import httpx
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from . import sources, store
from .scoring import SELLER_VIEWS

MIN_RECENT_REELS = 10

router = APIRouter(prefix="/api/research")


def ok(data: Any, source: str = "research") -> Dict[str, Any]:
    return {"success": True, "data": data, "error": None,
            "meta": {"timestamp": store.utcnow().isoformat(), "source": source}}


class CsvImport(BaseModel):
    kind: Literal["ads", "reels"]
    text: str = Field(max_length=20_000_000)
    source: str = "csv"


class Search(BaseModel):
    source: Literal["trendtrack_ads", "apify_ads", "apify_reels"]
    query: str = Field(min_length=2, max_length=100)
    limit: int = Field(50, ge=1, le=200)


class Scan(BaseModel):
    phrases: List[Annotated[str, Field(min_length=3, max_length=100)]] = Field(min_length=1, max_length=8)
    limit: int = Field(30, ge=5, le=50)


class NewProduct(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    reel_id: Optional[str] = None
    ad_id: Optional[str] = None


class ProductPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=200)
    keywords: Optional[str] = Field(None, min_length=2, max_length=200)
    viral: Optional[int] = Field(None, ge=1, le=5)
    convert: Optional[int] = Field(None, ge=1, le=5)
    price: Optional[float] = Field(None, gt=0)
    landed_cost: Optional[float] = Field(None, ge=0)
    ship_days: Optional[int] = Field(None, ge=0)
    supplier_video: Optional[bool] = None
    seller_accounts: Optional[int] = Field(None, ge=0)
    risk_cleared: bool = False
    note: str = ""


@router.get("/status")
async def status() -> Dict[str, Any]:
    return ok({"trendtrack": bool(os.getenv("TRENDTRACK_API_KEY")), "apify": bool(os.getenv("APIFY_TOKEN")),
               "max_usd": os.getenv("APIFY_MAX_USD_PER_RUN", "1.0")})


@router.get("/products")
async def products() -> Dict[str, Any]:
    return ok({"products": store.list_products(), "loose_reels": store.loose_reels(),
               "loose_ads": store.loose_ads(), "top_reels": store.top_reels()})


@router.post("/import")
async def import_csv(body: CsvImport) -> Dict[str, Any]:
    text = body.text.lstrip("\ufeff")
    try:
        dialect: Any = csv.Sniffer().sniff(text.split("\n", 1)[0], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = [{k: v for k, v in r.items() if k} for r in csv.DictReader(io.StringIO(text), dialect=dialect)]
    if not rows:
        raise HTTPException(400, "File CSV không có dòng dữ liệu nào")
    return ok(store.ingest(body.kind, rows, body.source), "csv")


async def _fetch(source: str, query: str, limit: int) -> List[Dict[str, Any]]:
    fetch = {"trendtrack_ads": sources.trendtrack_ads, "apify_ads": sources.apify_ads,
             "apify_reels": sources.apify_reels}[source]
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            return await fetch(client, query, limit)
    except sources.SourceError as e:
        raise HTTPException(502, str(e)) from e


@router.post("/search")
async def search(body: Search) -> Dict[str, Any]:
    rows = await _fetch(body.source, body.query.strip(), body.limit)
    return ok(store.ingest("reels" if body.source == "apify_reels" else "ads", rows, body.source), body.source)


@router.post("/scan")
async def scan(body: Scan) -> Dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            rows, errors = await sources.promo_ads(client, body.phrases, body.limit)
    except sources.SourceError as e:
        raise HTTPException(502, str(e)) from e
    return ok({**store.ingest("ads", rows, "promo_scan"), "errors": errors}, "promo_scan")


@router.post("/products")
async def add_product(body: NewProduct) -> Dict[str, Any]:
    with store.connect() as db:
        name = body.name.strip()
        same = db.execute("SELECT id FROM products WHERE lower(name)=lower(?)", (name,)).fetchone()
        pid = same["id"] if same else store.create_product(db, name)
        if body.ad_id:
            store.assign_ad_group(db, pid, body.ad_id)
        if body.reel_id:
            db.execute("UPDATE reels SET product_id=? WHERE id=?", (pid, body.reel_id))
        store.link_unassigned(db)
    return ok({"id": pid})


@router.patch("/products/{pid}")
async def edit_product(pid: int, body: ProductPatch) -> Dict[str, Any]:
    changes = body.model_dump(exclude_unset=True)
    if any(k in changes and changes[k] is None for k in ("name", "keywords")):
        raise HTTPException(400, "Tên và từ khoá không được để trống")
    with store.connect() as db:
        if not db.execute("SELECT 1 FROM products WHERE id=?", (pid,)).fetchone():
            raise HTTPException(404, "Không tìm thấy sản phẩm")
        if changes:  # column names come from the model above, never from the client
            db.execute(f"UPDATE products SET {', '.join(f'{k}=?' for k in changes)} WHERE id=?",
                       [*changes.values(), pid])
        if "keywords" in changes:
            store.link_unassigned(db)
    return ok({"id": pid})


@router.delete("/products/{pid}")
async def delete_product(pid: int) -> Dict[str, Any]:
    with store.connect() as db:
        # Drop its ads too, otherwise the next import would recreate the product.
        db.execute("DELETE FROM ads WHERE product_id=?", (pid,))
        db.execute("DELETE FROM products WHERE id=?", (pid,))
    return ok({"id": pid})


@router.post("/products/{pid}/reels")
async def find_reels(pid: int) -> Dict[str, Any]:
    """Cheap first look at organic proof. It does not decide saturation."""
    with store.connect() as db:
        row = db.execute("SELECT keywords FROM products WHERE id=?", (pid,)).fetchone()
    if not row:
        raise HTTPException(404, "Không tìm thấy sản phẩm")
    rows = await _fetch("apify_reels", row["keywords"], 15)
    return ok(store.ingest("reels", rows, "apify_reels"), "apify_reels")


@router.post("/products/{pid}/saturation")
async def check_saturation(pid: int) -> Dict[str, Any]:
    with store.connect() as db:
        row = db.execute("SELECT keywords FROM products WHERE id=?", (pid,)).fetchone()
    if not row:
        raise HTTPException(404, "Không tìm thấy sản phẩm")
    rows = await _fetch("apify_reels", row["keywords"], 100)
    result = store.ingest("reels", rows, "apify_reels")
    if not result["saved"]:
        raise HTTPException(502, "Instagram không trả về reel nào, chưa thể kết luận độ bão hoà")
    since = (store.utcnow() - timedelta(days=30)).isoformat()
    with store.connect() as db:
        recent = db.execute("SELECT account, plays, is_seller FROM reels WHERE product_id=? AND posted_at>=?",
                            (pid, since)).fetchall()
        sellers = {r["account"] for r in recent if r["is_seller"] and r["plays"] >= SELLER_VIEWS}
        # Keyword search mostly returns old hits. Too few recent reels proves nothing.
        if len(sellers) < 3 and len(recent) < MIN_RECENT_REELS:
            raise HTTPException(409, f"Chỉ tìm được {len(recent)} reel trong 30 ngày, chưa đủ để kết luận còn trống. "
                                     "Hãy xem TikTok/Instagram rồi nhập số tài khoản bằng tay.")
        db.execute("UPDATE products SET saturation_checked_at=?, seller_accounts=NULL WHERE id=?", (store.utcnow().isoformat(), pid))
    return ok(result, "apify_reels")


@router.get("/export.csv")
async def export() -> Response:
    cols = ["name", "verdict", "score", "best_views", "sellers", "ad_days", "advertisers", "viral", "convert",
            "price", "landed_cost", "margin", "ship_days", "url", "note"]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(cols + ["missing", "fails"])
    for p in store.list_products():
        cells = [p[c] for c in cols] + ["; ".join(p["missing"]), "; ".join(p["fails"])]
        # Scraped text starting with = + - @ would run as a formula in Excel.
        writer.writerow(["'" + c if isinstance(c, str) and c[:1] in "=+-@\t" and c else c for c in cells])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=winning-products.csv"})
