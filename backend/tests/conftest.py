import json
import os
import re
import tempfile
from urllib.parse import parse_qs

os.environ.update({
    "SECRET_KEY": "test-secret-" + "x" * 32,
    "DATABASE_URL": f"sqlite+aiosqlite:///{tempfile.mkdtemp()}/test.db",
    "DEMO_MODE": "true", "FRONTEND_URL": "http://localhost:3000",
    "EBAY_APP_ID": "app", "EBAY_CERT_ID": "cert", "EBAY_RUNAME": "ru", "EBAY_SANDBOX": "true",
    "EBAY_VERIFICATION_TOKEN": "verify-me",
    "ALIEXPRESS_APP_KEY": "123", "ALIEXPRESS_APP_SECRET": "secret",
    "ANTHROPIC_API_KEY": "", "TELEGRAM_BOT_TOKEN": "",
})

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from services import http  # noqa: E402


class FakeWorld:
    """AliExpress + eBay at the HTTP level, so real request bodies are exercised."""

    def __init__(self):
        self.calls: list[tuple[str, str, object]] = []
        self.skus = [self.sku("1", "Red", "10.00", 100), self.sku("2", "Blue", "12.00", 50)]
        self.freight = [{"code": "CAINIAO", "tracking": True, "free_shipping": False,
                         "shipping_fee_format": "US $2.00", "max_delivery_days": 12}]
        self.place_result: object = {"is_success": True, "order_list": [8001]}
        self.ebay_orders: list[dict] = []
        self.logistics: list[dict] = []
        self.reject_skus: set[str] = set()
        self.public_key = ""
        self.offer_error = False
        self.existing_offers: list[dict] = []

    @staticmethod
    def sku(sku_id, color, price, stock, ship_from="CHINA"):
        return {"sku_id": sku_id, "sku_attr": f"14:{sku_id}#{color}", "offer_sale_price": price,
                "currency_code": "USD", "sku_available_stock": stock,
                "ae_sku_property_dtos": [
                    {"sku_property_name": "Color", "sku_property_value": color, "sku_image": f"https://i.test/{color}.jpg"},
                    {"sku_property_name": "Ships From", "sku_property_value": ship_from}]}

    def sent(self, pattern):
        return [b for m, p, b in self.calls if re.search(pattern, f"{m} {p}")]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        raw = request.content.decode()
        if host == "api-sg.aliexpress.com":
            form = {k: v[0] for k, v in parse_qs(raw).items()}
            return self.aliexpress(path, form)
        body = json.loads(raw) if raw.startswith("{") else raw
        self.calls.append((request.method, path, body))
        return self.ebay(request.method, path, body)

    def aliexpress(self, path, form):
        if path == "/rest/auth/token/create":
            return httpx.Response(200, json={"code": "0", "access_token": "AT", "refresh_token": "RT",
                                             "expires_in": 86400 * 30, "account": "buyer@ali"})
        method = form["method"]
        self.calls.append(("ALI", method, form))
        key = method.replace(".", "_") + "_response"
        if method == "aliexpress.ds.product.get":
            result = {
                "ae_item_base_info_dto": {"subject": "Hot Sale Cat Brush Cat Brush Free Shipping Tool",
                                          "product_status_type": "onSelling"},
                "ae_item_sku_info_dtos": self.skus,
                "ae_item_properties": [{"attr_name": "Material", "attr_value": "Steel"}],
                "ae_multimedia_info_dto": {"image_urls": "https://i.test/1.jpg;https://i.test/2.jpg"},
            }
        elif method == "aliexpress.ds.freight.query":
            result = {"success": True, "delivery_options": self.freight}
        elif method == "aliexpress.ds.order.create":
            if isinstance(self.place_result, Exception):
                raise self.place_result
            result = self.place_result
        elif method == "aliexpress.trade.ds.order.get":
            result = {"order_status": "WAIT_BUYER_ACCEPT_GOODS", "logistics_info_list": self.logistics}
        return httpx.Response(200, json={key: {"result": result, "rsp_code": "200"}})

    def ebay(self, method, path, body):
        def reply(data=None, status=200):
            return httpx.Response(status, json=data if data is not None else {})
        if path.endswith("/oauth2/token"):
            return reply({"access_token": "tok", "expires_in": 7200, "refresh_token": "ref"})
        if path.endswith("/user/"):
            return reply({"username": "seller1"})
        if "public_key" in path:
            return reply({"key": self.public_key})
        if path.endswith("get_default_category_tree_id"):
            return reply({"categoryTreeId": "0"})
        if path.endswith("get_category_suggestions"):
            return reply({"categorySuggestions": [{"category": {"categoryId": "777", "categoryName": "Brushes"}}]})
        if path.endswith("get_item_aspects_for_category"):
            return reply({"aspects": [{"localizedAspectName": n, "aspectConstraint": {"aspectRequired": True}}
                                      for n in ("Brand", "Color")]})
        if method == "POST" and path.endswith("/offer") and self.offer_error:
            return reply({"errors": [{"errorId": 1, "message": "offer refused"}]}, 400)
        if method == "GET" and path.endswith("/offer"):
            return reply({"offers": self.existing_offers}) if self.existing_offers else reply(status=404)
        if method == "POST" and path.endswith("/offer"):
            return reply({"offerId": f"offer-{body['sku'][-1]}"}, 201)
        if path.endswith("publish_by_inventory_item_group") or path.endswith("/publish"):
            return reply({"listingId": "1100"})
        if path.endswith("bulk_update_price_quantity"):
            return reply({"responses": [
                {"sku": r["sku"], "statusCode": 400, "errors": [{"errorId": 1, "message": "nope"}]}
                if r["sku"] in self.reject_skus else {"sku": r["sku"], "statusCode": 200} for r in body["requests"]]})
        if path.endswith("/fulfillment/v1/order"):
            return reply({"orders": self.ebay_orders, "total": len(self.ebay_orders)})
        if "/fulfillment/v1/order/" in path and method == "GET":
            wanted = path.rsplit("/", 1)[1]
            return reply(next(o for o in self.ebay_orders if o["orderId"] == wanted))
        return reply(status=200)


@pytest.fixture
def world(monkeypatch):
    fake = FakeWorld()
    monkeypatch.setattr(http, "transport", httpx.MockTransport(fake))

    async def no_sleep(_):
        return None
    monkeypatch.setattr(http.asyncio, "sleep", no_sleep)
    return fake


_n = 0


@pytest.fixture
def client(world):
    import main
    global _n
    _n += 1
    with TestClient(main.app) as c:
        r = c.post("/api/auth/register", json={"email": f"u{_n}@example.com", "password": "password123"})
        assert r.status_code == 200, r.text
        yield c


def connect(c):
    """Connect real-mode AliExpress and eBay through their OAuth callbacks. Returns the account id."""
    for name in ("aliexpress", "ebay"):
        url = httpx.URL(c.get(f"/api/{name}/connect").json()["data"]["url"])
        r = c.get(f"/api/{name}/callback", params={"code": "x", "state": url.params["state"]}, follow_redirects=False)
        assert "connected" in r.headers["location"], r.headers["location"]
    account = c.get("/api/connections").json()["data"]["ebay_accounts"][0]
    r = c.put(f"/api/ebay/{account['id']}/config", json={
        "payment_policy_id": "p", "return_policy_id": "r", "fulfillment_policy_id": "f",
        "city": "Shenzhen", "state": "Guangdong", "country": "CN"})
    assert r.status_code == 200, r.text
    return account["id"]


def publish(c, pid="1005001234567890"):
    account = connect(c)
    r = c.post("/api/listings/import", json={"account_id": account, "text": f"https://www.aliexpress.com/item/{pid}.html"})
    lid = r.json()["data"]["created"][0]
    assert c.post("/api/listings/publish", json={"ids": [lid]}).status_code == 200
    return lid, c.get(f"/api/listings/{lid}").json()["data"]
