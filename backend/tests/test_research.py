import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from main import app
from research import sources, store
from research.normalize import SELLER_RE, caption_matches, normalize_ad, product_handle, to_int, tokens

NOW = datetime.now(timezone.utc)
API = "/api/research"


def ago(days):
    return (NOW - timedelta(days=days)).isoformat()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_DB", str(tmp_path / "t.db"))
    for k in ("APIFY_TOKEN", "TRENDTRACK_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    return TestClient(app)


def products(client):
    return client.get(f"{API}/products").json()["data"]["products"]


def reel(n, plays, caption="Pet hair remover, link in bio", days=5, account=None):
    return {"url": f"https://www.instagram.com/reel/{n}/", "ownerUsername": account or f"a{n}", "caption": caption,
            "videoPlayCount": plays, "timestamp": ago(days)}


@pytest.mark.parametrize("raw,want", [("1.2M", 1200000), ("15K", 15000), ("1,234", 1234), ("1.234.567", 1234567),
                                      (-1, None), ("", None), ("n/a", None), (0, 0)])
def test_to_int(raw, want):
    assert to_int(raw) == want


def test_apify_ad_shape():
    ad = normalize_ad({"adArchiveID": "1234567890123", "pageId": "9", "collationCount": 4, "isActive": True,
                       "startDateFormatted": ago(40), "snapshot": {"pageName": "Paws", "title": None, "body": {"text": "hi"},
                       "cards": [{"linkUrl": "https://x.com/products/pet-hair-remover?a=1"}]}}, "apify", NOW)
    assert (ad["page_name"], ad["days_running"], ad["variants"]) == ("Paws", 40, 4)
    assert product_handle(ad["landing_url"]) == "pet hair remover"
    assert ad["url"].endswith("id=1234567890123")


def test_stopped_ad_without_end_date_has_unknown_age():
    assert normalize_ad({"brand": "x", "startDate": ago(400), "status": "inactive"}, "csv", NOW)["days_running"] is None


def test_caption_matching():
    t = tokens("pet hair remover")
    assert caption_matches(t, "omg #pethairremover")
    assert not caption_matches(t, "my pet is cute")
    assert not caption_matches(tokens("travel sling bag 2.0"), "comment BAG for the link #travel")
    assert not caption_matches(tokens("mat"), "new yoga mat")


def test_similar_landing_pages_become_one_product(client):
    store.ingest("ads", [{"id": str(i), "brand": f"b{i}", "landing page": f"https://s{i}.com/products/{h}"}
                         for i, h in enumerate(["pet-hair-remover", "pet-hair-remover-roller", "dog-paw-washer"])], "csv")
    assert sorted(p["advertisers"] for p in products(client)) == [1, 2]


def test_unknown_saturation_is_not_untapped_and_full_data_gives_test(client):
    store.ingest("ads", [{"id": "1", "brand": "b", "landing page": "https://s.com/products/pet-hair-remover", "days running": 40}], "csv")
    store.ingest("reels", [reel(1, 2_000_000)], "csv")
    p = products(client)[0]
    assert (p["saturation"], p["verdict"]) == ("unknown", "watch")
    good = {"viral": 5, "convert": 4, "price": 29.95, "landed_cost": 11, "ship_days": 10, "supplier_video": True, "seller_accounts": 1}
    assert client.patch(f"{API}/products/{p['id']}", json=good).status_code == 200
    p = products(client)[0]
    assert (p["verdict"], p["missing"], p["margin"]) == ("test", [], 60)
    for bad in ({"viral": 3, "convert": 3}, {"seller_accounts": 11}, {"landed_cost": 15}, {"ship_days": 20}, {"supplier_video": False}):
        client.patch(f"{API}/products/{p['id']}", json={**good, **bad})
        assert products(client)[0]["verdict"] == "reject", bad


def test_old_reels_are_not_proof(client):
    pid = client.post(f"{API}/products", json={"name": "pet hair remover"}).json()["data"]["id"]
    store.ingest("reels", [reel(1, 9_000_000, days=90)], "csv")
    p = products(client)[0]
    assert p["id"] == pid and len(p["reels"]) == 1 and p["best_views"] == 0


def test_risky_product_needs_confirmation(client):
    client.post(f"{API}/products", json={"name": "Rechargeable hand warmer"})
    p = products(client)[0]
    assert p["risks"] and any("rủi ro" in m for m in p["missing"])


def test_csv_import_semicolon_and_unreadable(client):
    r = client.post(f"{API}/import", json={"kind": "reels", "text": "\ufeffurl;views;caption\nhttps://i.com/r/1;1.5M;hello\n"}).json()
    assert r["data"]["saved"] == 1
    r = client.post(f"{API}/import", json={"kind": "reels", "text": "foo,bar\n1,2\n"}).json()
    assert r["data"]["saved"] == 0 and r["data"]["columns"] == ["bar", "foo"]


def test_reel_becomes_product_and_export(client):
    store.ingest("reels", [reel(1, 5_000_000, caption="wait for it")], "csv")
    rid = client.get(f"{API}/products").json()["data"]["loose_reels"][0]["id"]
    client.post(f"{API}/products", json={"name": "=cmd gadget", "reel_id": rid})
    assert len(products(client)[0]["reels"]) == 1
    assert "'=cmd gadget" in client.get(f"{API}/export.csv").text


def test_missing_key_is_a_clear_error(client):
    r = client.post(f"{API}/search", json={"source": "apify_ads", "query": "pet hair"})
    assert r.status_code == 502 and "APIFY_TOKEN" in r.json()["error"]


def test_saturation_check_counts_only_big_sellers(client, monkeypatch):
    client.post(f"{API}/products", json={"name": "pet hair remover"})
    client.patch(f"{API}/products/1", json={"seller_accounts": 50})

    small = [reel(1, 500_000), reel(2, 200_000, account="a1"), reel(3, 5_000), reel(4, 900_000, caption="pet hair remover fun")]

    async def fake(_c, _q, _l):
        return small
    monkeypatch.setattr(sources, "apify_reels", fake)
    r = client.post(f"{API}/products/1/saturation")
    assert r.status_code == 409 and products(client)[0]["sellers"] == 50  # 4 reels prove nothing
    small.extend(reel(i, 5_000) for i in range(10, 20))
    assert client.post(f"{API}/products/1/saturation").status_code == 200
    assert (products(client)[0]["sellers"], products(client)[0]["saturation"]) == (1, "untapped")


def test_apify_and_trendtrack_requests(monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "tok")
    monkeypatch.setenv("TRENDTRACK_API_KEY", "tt")
    seen = []

    def handler(req):
        seen.append(req)
        if req.url.path.endswith("/items"):
            return httpx.Response(200, json=[{"a": 1}])
        if req.url.host == "api.trendtrack.io":
            return httpx.Response(200, json={"data": [{"b": 2}]})
        status = "RUNNING" if req.method == "POST" else "SUCCEEDED"
        return httpx.Response(200, json={"data": {"id": "r", "status": status, "defaultDatasetId": "d"}})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            assert await sources.apify_ads(c, "pet hair", 5) == [{"a": 1}]
            assert await sources.trendtrack_ads(c, "pet hair", 5) == [{"b": 2}]
    asyncio.run(go())
    assert seen[0].url.params["maxTotalChargeUsd"] == "1.0" and "tok" not in str(seen[0].url)
    assert "country=US" in json.loads(seen[0].content)["startUrls"][0]["url"]
    assert json.loads(seen[-1].content)["adCountries"] == ["US"]


@pytest.mark.parametrize("caption,want", [("If you like this, comment “111” below", True), ("Comment For Link", True),
                                          ("Tap the link", True), ("comment what you think", False)])
def test_seller_captions(caption, want):
    assert bool(SELLER_RE.search(caption)) is want


def test_funnel_ads_are_listed_named_and_remembered(client):
    ad = lambda i: {"id": f"f{i}", "brand": "Uproot", "landing page": f"https://cc.u.com/main/phr?ad={i}", "days running": 60 + i}
    store.ingest("ads", [ad(1), ad(2)], "csv")
    group, = client.get(f"{API}/products").json()["data"]["loose_ads"]
    assert (group["count"], group["days_running"]) == (2, 62)
    for _ in range(2):  # naming twice must not duplicate the product
        client.post(f"{API}/products", json={"name": "lint cleaner", "ad_id": group["ad_id"]})
    store.ingest("ads", [ad(3)], "csv")
    p, = products(client)
    assert len(p["ads"]) == 3 and p["ad_days"] == 63


def test_promo_scan_keeps_good_phrases_when_one_fails(client, monkeypatch):
    async def fake(_c, _actor, body):
        url = body["startUrls"][0]["url"]
        assert "keyword_exact_phrase" in url and body["onlyAdsOlderThan"] == "14 days"
        if "bad" in url:
            raise sources.SourceError("Apify 402")
        return [{"adArchiveID": "1234567890", "pageName": "P", "linkUrl": "https://s.com/products/dog-seat-dock"}]
    monkeypatch.setattr(sources, "_run_actor", fake)
    r = client.post(f"{API}/scan", json={"phrases": ["free shipping", "bad phrase"]}).json()
    assert r["data"]["saved"] == 1 and r["data"]["errors"] == ["bad phrase: Apify 402"]
    assert client.post(f"{API}/scan", json={"phrases": ["bad phrase"]}).status_code == 502


def test_top_reels_have_rates_and_playbook_opens(client):
    store.ingest("reels", [{**reel(1, 2_000_000), "likesCount": 40_000, "commentsCount": 1000}, reel(2, 999_999)], "csv")
    top, = client.get(f"{API}/products").json()["data"]["top_reels"]
    assert (top["like_pct"], top["comments_per_1k"]) == (2.0, 0.5)
    assert "10 hook" in client.get("/playbook").text
