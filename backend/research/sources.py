"""Live data sources. Meta's official ads_archive API is not used on purpose: outside the
EU/UK it only returns political and social-issue ads, so US product ads are missing."""

import asyncio
import os
from typing import Any, Dict, List, Tuple
from urllib.parse import urlencode

import httpx
import structlog

logger = structlog.get_logger()
APIFY = "https://api.apify.com/v2"
TRENDTRACK = "https://api.trendtrack.io/v1/ads/query"
POLLS = 10  # x 60 seconds


class SourceError(Exception):
    """Message is shown to the user as is; it must never contain a key."""


def _key(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SourceError(f"Chưa có {name} trong file backend/.env")
    return value


def ad_library_url(query: str, exact: bool = False) -> str:
    return "https://www.facebook.com/ads/library/?" + urlencode({
        "active_status": "active", "ad_type": "all", "country": "US", "q": query,
        "search_type": "keyword_exact_phrase" if exact else "keyword_unordered", "media_type": "video",
        "content_languages[0]": "en"})


async def _call(client: httpx.AsyncClient, method: str, url: str, who: str, **kw: Any) -> Any:
    try:
        res = await client.request(method, url, **kw)
        res.raise_for_status()
        return res.json()
    except httpx.HTTPStatusError as e:
        code = e.response.status_code
        logger.error("source_http_error", source=who, status_code=code)
        hint = {401: "key sai hoặc hết hạn", 402: "hết credit", 403: "gói của bạn không có quyền này",
                429: "gọi quá nhanh, thử lại sau"}.get(code, e.response.text[:200])
        raise SourceError(f"{who} báo lỗi {code}: {hint}") from e
    except (httpx.TransportError, ValueError) as e:
        logger.error("source_unreachable", source=who, error=type(e).__name__)
        raise SourceError(f"Không đọc được dữ liệu từ {who}") from e


async def _run_actor(client: httpx.AsyncClient, actor: str, body: Dict[str, Any]) -> List[Dict[str, Any]]:
    headers = {"Authorization": f"Bearer {_key('APIFY_TOKEN')}"}
    cap = os.getenv("APIFY_MAX_USD_PER_RUN", "1.0")
    run = (await _call(client, "POST", f"{APIFY}/acts/{actor}/runs", "Apify", headers=headers, json=body,
                       params={"waitForFinish": 60, "maxTotalChargeUsd": cap}))["data"]
    for _ in range(POLLS):
        if run["status"] not in ("READY", "RUNNING"):
            break
        run = (await _call(client, "GET", f"{APIFY}/actor-runs/{run['id']}", "Apify", headers=headers,
                           params={"waitForFinish": 60}))["data"]
    if run["status"] in ("READY", "RUNNING"):  # stop it, otherwise it keeps costing money
        await _call(client, "POST", f"{APIFY}/actor-runs/{run['id']}/abort", "Apify", headers=headers)
    items = await _call(client, "GET", f"{APIFY}/datasets/{run['defaultDatasetId']}/items", "Apify",
                        headers=headers, params={"clean": "true"})
    logger.info("apify_done", actor=actor, status=run["status"], rows=len(items))
    if run["status"] != "SUCCEEDED" and not items:
        raise SourceError(f"Apify chạy không thành công (trạng thái {run['status']})")
    return items


async def apify_ads(client: httpx.AsyncClient, query: str, limit: int) -> List[Dict[str, Any]]:
    return await _run_actor(client, os.getenv("APIFY_ADS_ACTOR") or "apify~facebook-ads-scraper", {
        "startUrls": [{"url": ad_library_url(query)}], "resultsLimit": limit, "activeStatus": "active"})


async def promo_ads(client: httpx.AsyncClient, phrases: List[str],
                    limit: int) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Scan sale phrases for English US video ads that started 14+ days ago, most-shown first.

    One failed phrase must not lose the others, which are already paid for.
    """
    actor = os.getenv("APIFY_ADS_ACTOR") or "apify~facebook-ads-scraper"
    slots = asyncio.Semaphore(3)  # with 6 parallel runs Apify refused one with 402

    async def one(phrase: str) -> List[Dict[str, Any]]:
        async with slots:
            return await _run_actor(client, actor, {
                "startUrls": [{"url": ad_library_url(phrase, exact=True)}], "resultsLimit": limit,
                "activeStatus": "active", "sorting": "total_impressions", "onlyAdsOlderThan": "14 days"})

    results = await asyncio.gather(*(one(p) for p in phrases), return_exceptions=True)
    rows: List[Dict[str, Any]] = []
    errors: List[str] = []
    for phrase, result in zip(phrases, results):
        if isinstance(result, SourceError):
            errors.append(f"{phrase}: {result}")
        elif isinstance(result, BaseException):
            raise result
        else:
            rows.extend(result)
    if errors and not rows:
        raise SourceError(errors[0])
    return rows, errors


async def apify_reels(client: httpx.AsyncClient, query: str, limit: int) -> List[Dict[str, Any]]:
    # Apify itself warns that hashtag reels are unreliable, so always search by keyword.
    return await _run_actor(client, os.getenv("APIFY_REELS_ACTOR") or "apify~instagram-hashtag-scraper", {
        "hashtags": [query], "resultsType": "reels", "resultsLimit": limit, "keywordSearch": True})


async def trendtrack_ads(client: httpx.AsyncClient, query: str, limit: int) -> List[Dict[str, Any]]:
    data = await _call(client, "POST", TRENDTRACK, "Trendtrack",
                       headers={"Authorization": f"Bearer {_key('TRENDTRACK_API_KEY')}"},
                       json={"search": query, "adCountries": ["US"], "minDaysRunning": 7, "limit": limit})
    rows = data.get("data") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise SourceError("Trendtrack trả về định dạng lạ, cần cập nhật code")
    return rows
