"""SQLite storage, and the logic that links ads and reels to products."""

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from .normalize import (caption_matches, landing_page, normalize_ad, normalize_reel, product_handle, same_product, tokens)
from .scoring import evaluate

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, keywords TEXT NOT NULL, url TEXT,
  viral INTEGER, convert INTEGER, price REAL, landed_cost REAL, ship_days INTEGER,
  supplier_video INTEGER, seller_accounts INTEGER, saturation_checked_at TEXT,
  risk_cleared INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ads (
  id TEXT PRIMARY KEY, source TEXT, page_name TEXT, title TEXT, body TEXT, landing_url TEXT, url TEXT,
  days_running INTEGER, active INTEGER, variants INTEGER, fetched_at TEXT,
  product_id INTEGER REFERENCES products(id) ON DELETE SET NULL);
CREATE TABLE IF NOT EXISTS reels (
  id TEXT PRIMARY KEY, source TEXT, url TEXT, account TEXT, caption TEXT, plays INTEGER, likes INTEGER,
  comments INTEGER, posted_at TEXT, buy_comments INTEGER, is_seller INTEGER, fetched_at TEXT,
  product_id INTEGER REFERENCES products(id) ON DELETE SET NULL);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = Path(os.getenv("RESEARCH_DB") or Path(__file__).parent.parent / "data" / "research.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(SCHEMA)
        with db:
            yield db
    finally:
        db.close()


def _upsert(db: sqlite3.Connection, table: str, row: Dict[str, Any]) -> None:
    cols = list(row)
    updates = ", ".join(f"{c}=COALESCE(excluded.{c}, {table}.{c})" for c in cols if c != "id")
    db.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
               f"ON CONFLICT(id) DO UPDATE SET {updates}", list(row.values()))


def create_product(db: sqlite3.Connection, name: str, url: Optional[str] = None) -> int:
    cur = db.execute("INSERT INTO products (name, keywords, url, created_at) VALUES (?,?,?,?)",
                     (name, name.lower(), url, utcnow().isoformat()))
    return int(cur.lastrowid or 0)


def link_unassigned(db: sqlite3.Connection) -> int:
    """Attach loose ads/reels to products. Ads may open a new product; reels never do."""
    known = [(p["id"], tokens(p["keywords"])) for p in db.execute("SELECT id, keywords FROM products ORDER BY id")]
    # Funnels the user already named. A bare homepage may sell many things, so it is skipped.
    funnels = {landing_page(a["landing_url"]): a["product_id"] for a in db.execute(
        "SELECT landing_url, product_id FROM ads WHERE product_id IS NOT NULL AND landing_url IS NOT NULL")}
    created = 0
    for ad in db.execute("SELECT id, landing_url FROM ads WHERE product_id IS NULL").fetchall():
        page = landing_page(ad["landing_url"])
        if "/" in page and page in funnels:
            db.execute("UPDATE ads SET product_id=? WHERE id=?", (funnels[page], ad["id"]))
            continue
        name = product_handle(ad["landing_url"])
        if not name:
            continue
        toks = tokens(name)
        pid = next((i for i, t in known if same_product(t, toks)), None)
        if pid is None:
            pid = create_product(db, name.title(), ad["landing_url"])
            known.append((pid, toks))
            created += 1
        db.execute("UPDATE ads SET product_id=? WHERE id=?", (pid, ad["id"]))
    for reel in db.execute("SELECT id, caption FROM reels WHERE product_id IS NULL").fetchall():
        fits = [(len(t), i) for i, t in known if caption_matches(t, reel["caption"])]
        if fits:  # the most specific product wins
            db.execute("UPDATE reels SET product_id=? WHERE id=?", (max(fits)[1], reel["id"]))
    return created


def ingest(kind: str, rows: List[Dict[str, Any]], source: str) -> Dict[str, Any]:
    normalize = normalize_ad if kind == "ads" else normalize_reel
    now = utcnow()
    clean = [r for r in (normalize(row, source, now) for row in rows) if r]
    with connect() as db:
        for row in clean:
            _upsert(db, kind, row)
        created = link_unassigned(db)
        ids = [r["id"] for r in clean]
        loose = sum(db.execute(f"SELECT product_id IS NULL FROM {kind} WHERE id=?", (i,)).fetchone()[0] for i in ids)
    return {"rows": len(rows), "saved": len(clean), "skipped": len(rows) - len(clean), "new_products": created,
            "unlinked": loose, "columns": sorted(map(str, rows[0])) if rows and not clean else []}


def list_products() -> List[Dict[str, Any]]:
    now = utcnow()
    with connect() as db:
        ads: Dict[int, List[Dict[str, Any]]] = {}
        reels: Dict[int, List[Dict[str, Any]]] = {}
        for bucket, table, order in ((ads, "ads", "days_running"), (reels, "reels", "plays")):
            for r in db.execute(f"SELECT * FROM {table} WHERE product_id IS NOT NULL ORDER BY {order} DESC"):
                bucket.setdefault(r["product_id"], []).append(dict(r))
        out = []
        for row in db.execute("SELECT * FROM products"):
            p = dict(row)
            a, r = ads.get(p["id"], []), reels.get(p["id"], [])
            out.append({**p, **evaluate(p, a, r, now), "ads": a, "reels": r})
    rank = {"test": 0, "watch": 1, "reject": 2}
    return sorted(out, key=lambda p: (rank[p["verdict"]], -p["score"]))


def loose_reels(limit: int = 100) -> List[Dict[str, Any]]:
    """Recent reels first: old hits are ideas, not current proof."""
    since = (utcnow() - timedelta(days=30)).isoformat()
    with connect() as db:
        return [{**dict(r), "recent": bool(r["posted_at"] and r["posted_at"] >= since)} for r in db.execute(
            "SELECT * FROM reels WHERE product_id IS NULL "
            "ORDER BY COALESCE(posted_at, '') >= ? DESC, plays DESC LIMIT ?", (since, limit))]


def top_reels(min_plays: int = 1_000_000) -> List[Dict[str, Any]]:
    """Hits worth studying, with like and comment rates."""
    with connect() as db:
        rows = db.execute("SELECT r.*, p.name AS product FROM reels r LEFT JOIN products p ON p.id=r.product_id "
                          "WHERE r.plays>=? ORDER BY r.plays DESC LIMIT 100", (min_plays,)).fetchall()
    return [{**dict(r), "like_pct": None if r["likes"] is None else round(r["likes"] / r["plays"] * 100, 2),
             "comments_per_1k": None if r["comments"] is None else round(r["comments"] / r["plays"] * 1000, 2)}
            for r in rows]


def loose_ads() -> List[Dict[str, Any]]:
    """Unlinked ads, one row per landing page."""
    groups: Dict[str, Dict[str, Any]] = {}
    with connect() as db:
        for a in db.execute("SELECT * FROM ads WHERE product_id IS NULL ORDER BY days_running DESC"):
            page = landing_page(a["landing_url"]) or a["id"]
            g = groups.setdefault(page, {"page": page, "ad_id": a["id"], "page_name": a["page_name"], "count": 0,
                                         "days_running": a["days_running"], "url": a["url"],
                                         "landing_url": a["landing_url"], "text": a["title"] or a["body"]})
            g["count"] += 1
    return sorted(groups.values(), key=lambda g: -(g["days_running"] or 0))


def assign_ad_group(db: sqlite3.Connection, pid: int, ad_id: str) -> None:
    ads = db.execute("SELECT id, landing_url FROM ads WHERE product_id IS NULL").fetchall()
    page = next((landing_page(a["landing_url"]) for a in ads if a["id"] == ad_id), "")
    for a in ads:
        if a["id"] == ad_id or (page and landing_page(a["landing_url"]) == page):
            db.execute("UPDATE ads SET product_id=? WHERE id=?", (pid, a["id"]))
