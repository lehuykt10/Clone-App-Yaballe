"""Turn rows from any source (Trendtrack, Apify, CSV) into one ad / reel shape.

Sources name their columns differently, so fields are found through aliases.
Unknown values stay None; they are never replaced by 0.
"""

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set
from urllib.parse import unquote, urlparse

AD_ALIASES: Dict[str, List[str]] = {
    "id": ["adArchiveID", "ad_archive_id", "adId", "libraryId", "id"],
    "page_name": ["pageName", "snapshot.pageName", "advertiserName", "advertiser.name", "brandName",
                  "brand.name", "advertiser", "brand", "page", "shop"],
    "title": ["snapshot.title", "title", "headline", "productName"],
    "body": ["snapshot.body.text", "body.text", "body", "adCopy", "copy", "primaryText", "text", "description"],
    "landing_url": ["snapshot.linkUrl", "linkUrl", "link_url", "landingPageUrl", "landingPage.url",
                    "landingPage", "landingUrl", "destinationUrl", "productUrl", "website"],
    "url": ["adLibraryURL", "adLibraryUrl", "adUrl", "libraryUrl", "url"],
    "start": ["startDateFormatted", "startDate", "firstSeen", "firstSeenAt", "startedAt", "launchDate",
              "adDeliveryStartTime"],
    "end": ["endDateFormatted", "endDate", "lastSeen", "lastSeenAt", "endedAt", "adDeliveryStopTime"],
    "days_running": ["daysRunning", "daysActive", "runningDays", "lifetimeDays", "lifetime", "days"],
    "active": ["isActive", "active", "status", "adStatus"],
    "variants": ["collationCount", "variants", "duplicates", "adsUsingCreative", "similarAdsCount"],
}
REEL_ALIASES: Dict[str, List[str]] = {
    "url": ["url", "videoUrlPost", "postUrl", "reelUrl", "link", "webVideoUrl"],
    "account": ["ownerUsername", "username", "account", "author", "owner.username", "authorMeta.name", "channel"],
    "caption": ["caption", "text", "description", "title"],
    "plays": ["videoPlayCount", "playCount", "plays", "views", "videoViewCount", "viewCount", "view"],
    "likes": ["likesCount", "likes", "likeCount", "diggCount"],
    "comments": ["commentsCount", "comments", "commentCount"],
    "posted": ["timestamp", "postedAt", "publishedAt", "date", "createTimeISO", "takenAt"],
}
SELLER_RE = re.compile(
    r"link in (my |our |the )?bio|tap the link|shop (now|link|at)|shop:|order (now|yours|here)|\d+% off|free shipping|"
    r"\bcomment (['\"“‘]?\w+['\"”’]? (for|to|and)|for (the )?link|['\"“‘]\w+)|\bdm (us|me)\b|get yours|\.com\b", re.I)
BUY_RE = re.compile(
    r"\blink\b|where (can|do|did|to|you).{0,20}(buy|get|find)|need (this|one|it)|want (this|one)|"
    r"how much|take my money|\bprice\b", re.I)
STOP: Set[str] = set(
    "the a an of for with and or in on to your our my by from new best original official pro plus max mini "
    "set pack pcs pc piece buy get free sale off copy usa us bundle offer deal shop product 1 2 3 4 5 0".split())


def _norm(key: str) -> str:
    return re.sub(r"[^a-z0-9.]", "", key.lower())


def _flatten(value: Any, prefix: str = "") -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if isinstance(value, dict):
        for k, v in value.items():
            out.update(_flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(value, list):
        if value:  # the first card/creative is enough to identify the product
            out.update(_flatten(value[0], prefix))
    elif value not in (None, ""):
        out[_norm(prefix)] = value
    return out


def pick(row: Dict[str, Any], aliases: Dict[str, List[str]]) -> Dict[str, Any]:
    flat = _flatten(row)
    leaves: Dict[str, Any] = {}
    for path in sorted(flat, key=lambda p: p.count(".")):
        leaves.setdefault(path.rsplit(".", 1)[-1], flat[path])
    found: Dict[str, Any] = {}
    for field, names in aliases.items():
        keys = [_norm(n) for n in names]
        # An exact path always wins over a same-named field buried deeper.
        hit = next((flat[k] for k in keys if k in flat), None)
        if hit is None:
            hit = next((leaves[k] for k in keys if k in leaves and k not in ("id", "name", "url")), None)
        found[field] = hit
    return found


def to_int(value: Any) -> Optional[int]:
    """Parse 1200, '1,200', '1.2M', '15K'. Negative counts mean 'hidden' on Instagram."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value) if value >= 0 else None
    m = re.fullmatch(r"\s*([\d.,]+)\s*([kmb]?)\+?\s*(?:views|days?)?\s*", str(value), re.I)
    if not m:
        return None
    num, unit = m.group(1), m.group(2).lower()
    if unit:
        num = num.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}([.,]\d{3})+", num):
        num = re.sub(r"[.,]", "", num)
    try:
        return round(float(num) * {"": 1, "k": 1e3, "m": 1e6, "b": 1e9}[unit])
    except ValueError:
        return None


def to_date(value: Any) -> Optional[datetime]:
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, (int, float)) or re.fullmatch(r"\d{10}|\d{13}", str(value).strip()):
            ts = float(value)
            return datetime.fromtimestamp(ts / 1000 if ts > 1e11 else ts, timezone.utc)
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def to_active(value: Any) -> Optional[bool]:
    if value is None or isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("active", "true", "1", "yes", "running"):
        return True
    if text in ("inactive", "false", "0", "no", "stopped", "ended"):
        return False
    return None


def safe_url(value: Any) -> Optional[str]:
    text = str(value or "").strip()
    if re.match(r"https?://", text, re.I):
        return text
    if re.match(r"[\w-]+(\.[\w-]+)+(/|$)", text):
        return "https://" + text
    return None


def tokens(text: str) -> Set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    out = {w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words}
    return {w for w in out if w not in STOP and len(w) > 1}


def product_handle(url: Optional[str]) -> Optional[str]:
    """Shopify landing pages carry the product name: /products/pet-hair-remover."""
    m = re.search(r"/products?/([^/?#]+)", urlparse(url or "").path, re.I)
    if not m:
        return None
    name = re.sub(r"[-_]+", " ", unquote(m.group(1))).strip()
    return name if tokens(name) else None


def landing_page(url: Optional[str]) -> str:
    """Landing URL without tracking parameters, so ads for one funnel group together."""
    parts = urlparse(url or "")
    return f"{parts.netloc.lower()}{parts.path.rstrip('/')}"


def normalize_ad(row: Dict[str, Any], source: str, now: datetime) -> Optional[Dict[str, Any]]:
    f = pick(row, AD_ALIASES)
    landing = safe_url(f["landing_url"])
    if not landing and not f["page_name"]:
        return None
    start, days = to_date(f["start"]), to_int(f["days_running"])
    active, end = to_active(f["active"]), to_date(f["end"])
    if days is None and start:
        if active is False:
            days = (end - start).days if end else None
        else:
            days = (now - start).days
    ident = str(f["id"] or hashlib.sha1(f"{landing}|{f['page_name']}|{f['title']}|{f['body']}".encode()).hexdigest()[:16])
    library = f"https://www.facebook.com/ads/library/?id={ident}" if ident.isdigit() and len(ident) > 9 else None
    return {
        "id": ident, "source": source, "page_name": str(f["page_name"] or urlparse(landing or "").netloc),
        "title": str(f["title"] or ""), "body": str(f["body"] or "")[:1000], "landing_url": landing,
        "url": library or safe_url(f["url"]), "days_running": None if days is None else max(days, 0),
        "active": active, "variants": to_int(f["variants"]), "fetched_at": now.isoformat(),
    }


def normalize_reel(row: Dict[str, Any], source: str, now: datetime) -> Optional[Dict[str, Any]]:
    f = pick(row, REEL_ALIASES)
    url, plays = safe_url(f["url"]), to_int(f["plays"])
    if not url or plays is None:
        return None
    caption = str(f["caption"] or "")
    latest = row.get("latestComments")
    texts = [str(c.get("text", "")) for c in latest if isinstance(c, dict)] if isinstance(latest, list) else []
    posted = to_date(f["posted"])
    return {
        "id": url.split("?")[0].rstrip("/"), "source": source, "url": url,
        "account": str(f["account"] or "").lstrip("@").lower(), "caption": caption[:1000], "plays": plays,
        "likes": to_int(f["likes"]), "comments": to_int(f["comments"]),
        "posted_at": posted.isoformat() if posted else None,
        "buy_comments": sum(bool(BUY_RE.search(t)) for t in texts) if texts else None,
        "is_seller": bool(SELLER_RE.search(caption)), "fetched_at": now.isoformat(),
    }


def same_product(a: Set[str], b: Set[str]) -> bool:
    shared = len(a & b)
    return a == b or (shared >= 2 and shared / len(a | b) >= 0.6)


def caption_matches(product: Set[str], caption: str) -> bool:
    if not product:
        return False
    words = tokens(caption)
    # Hashtags glue words together (#pethairremover), so look inside them.
    tags = " ".join(re.findall(r"#(\w+)", caption.lower()))
    hits = sum(1 for t in product if t in words or (len(t) > 2 and t in tags))
    if len(product) == 1:  # "mat" alone would match everything
        return hits == 1 and len(next(iter(product))) >= 6
    # Loose matching once credited a sling bag with a jewelry-bag reel, so short names need every word.
    return hits == len(product) if len(product) <= 3 else hits / len(product) >= 0.75
