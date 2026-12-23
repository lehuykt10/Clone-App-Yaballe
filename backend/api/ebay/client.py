"""eBay REST client (Inventory, Account, Taxonomy, Fulfillment) and a fake one for demo mode."""
import base64
import random
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from urllib.parse import quote, urlencode

from config import get_config
from errors import AppError, UpstreamError, UpstreamUnknown
from security import decrypt, encrypt
from services import http

SERVICE = "eBay"
# Sites whose listings are in English; country = ship-to used for AliExpress price and freight.
MARKETPLACES = {
    "EBAY_US": {"country": "US", "currency": "USD", "lang": "en-US", "site": "US"},
    "EBAY_GB": {"country": "GB", "currency": "GBP", "lang": "en-GB", "site": "UK"},
    "EBAY_AU": {"country": "AU", "currency": "AUD", "lang": "en-AU", "site": "Australia"},
    "EBAY_CA": {"country": "CA", "currency": "CAD", "lang": "en-CA", "site": "Canada"},
}
_SCOPE = "https://api.ebay.com/oauth/api_scope"
SCOPES = " ".join([
    _SCOPE, f"{_SCOPE}/sell.inventory", f"{_SCOPE}/sell.account",
    f"{_SCOPE}/sell.fulfillment", f"{_SCOPE}/commerce.identity.readonly",
])


def _host(kind: str = "api") -> str:
    return f"https://{kind}.sandbox.ebay.com" if get_config().ebay_sandbox else f"https://{kind}.ebay.com"


# ---------------------------------------------------------------- OAuth
def authorize_url(state: str) -> str:
    cfg = get_config()
    return f"{_host('auth')}/oauth2/authorize?" + urlencode({
        "client_id": cfg.ebay_app_id, "redirect_uri": cfg.ebay_runame,
        "response_type": "code", "scope": SCOPES, "state": state,
    })


async def _token_call(form: dict[str, str]) -> dict[str, Any]:
    cfg = get_config()
    basic = base64.b64encode(f"{cfg.ebay_app_id}:{cfg.ebay_cert_id}".encode()).decode()
    response = await http.send(SERVICE, "POST", f"{_host()}/identity/v1/oauth2/token",
                               headers={"Authorization": f"Basic {basic}"}, data=form)
    data = response.json()
    if response.status_code != 200:
        raise UpstreamError(f"eBay từ chối đăng nhập: {data.get('error_description') or data.get('error')}", "auth")
    out = {"access_token": data["access_token"], "expires_at": time.time() + int(data["expires_in"])}
    if data.get("refresh_token"):
        out["refresh_token"] = data["refresh_token"]
    return out


async def exchange_code(code: str) -> dict[str, Any]:
    return await _token_call({
        "grant_type": "authorization_code", "code": code, "redirect_uri": get_config().ebay_runame,
    })


_app_token: dict[str, Any] = {}


async def app_token() -> str:
    if _app_token.get("expires_at", 0) < time.time() + 120:
        _app_token.update(await _token_call({"grant_type": "client_credentials", "scope": _SCOPE}))
    return _app_token["access_token"]


async def public_key(kid: str) -> str:
    response = await http.send(SERVICE, "GET", f"{_host()}/commerce/notification/v1/public_key/{kid}",
                               headers={"Authorization": f"Bearer {await app_token()}"})
    if response.status_code != 200:
        raise UpstreamError("Không lấy được khoá công khai của eBay.")
    return response.json()["key"]


def _error_text(data: Any, status: int) -> tuple[str, str]:
    errors = (data or {}).get("errors") or []
    if not errors:
        return f"HTTP {status}", str(status)
    text = "; ".join(e.get("longMessage") or e.get("message") or "" for e in errors)
    return text, str(errors[0].get("errorId", status))


# ---------------------------------------------------------------- Live client
class EbayClient:
    def __init__(self, access_token: str, marketplace: str):
        self._token = access_token
        self.marketplace = marketplace
        self.site = MARKETPLACES[marketplace]

    async def _call(self, method: str, path: str, *, host: str = "api", token: str | None = None, **kw: Any) -> Any:
        headers = {
            "Authorization": f"Bearer {token or self._token}",
            "Accept": "application/json",
            "Accept-Language": self.site["lang"],
            "Content-Language": self.site["lang"],
            "X-EBAY-C-MARKETPLACE-ID": self.marketplace,
        }
        response = await http.send(SERVICE, method, _host(host) + path, headers=headers, **kw)
        try:
            data = response.json() if response.content else {}
        except ValueError:
            data = {}
        if response.status_code >= 400:
            text, code = _error_text(data, response.status_code)
            raise UpstreamError(f"eBay báo lỗi: {text}", code)
        return data

    async def username(self) -> str:
        data = await self._call("GET", "/commerce/identity/v1/user/", host="apiz")
        return data["username"]

    # --- account setup
    async def policies(self) -> dict[str, list[dict[str, str]]]:
        out = {}
        for kind, key in (("payment", "paymentPolicies"), ("return", "returnPolicies"),
                          ("fulfillment", "fulfillmentPolicies")):
            data = await self._call("GET", f"/sell/account/v1/{kind}_policy",
                                    params={"marketplace_id": self.marketplace})
            out[kind] = [{"id": p[f"{kind}PolicyId"], "name": p["name"]} for p in data.get(key, [])]
        return out

    async def create_location(self, key: str, address: dict[str, str]) -> None:
        try:
            await self._call("POST", f"/sell/inventory/v1/location/{quote(key, safe='')}", json={
                "location": {"address": address}, "name": key,
                "merchantLocationStatus": "ENABLED", "locationTypes": ["WAREHOUSE"],
            })
        except UpstreamError as exc:
            if exc.code != "25803":  # already exists
                raise

    # --- taxonomy
    async def _tree(self) -> str:
        data = await self._call("GET", "/commerce/taxonomy/v1/get_default_category_tree_id",
                                token=await app_token(), params={"marketplace_id": self.marketplace})
        return data["categoryTreeId"]

    async def suggest_categories(self, query: str) -> list[dict[str, str]]:
        data = await self._call("GET", f"/commerce/taxonomy/v1/category_tree/{await self._tree()}/get_category_suggestions",
                                token=await app_token(), params={"q": query})
        out = []
        for item in data.get("categorySuggestions", []):
            parents = [a["categoryName"] for a in reversed(item.get("categoryTreeNodeAncestors", []))]
            cat = item["category"]
            out.append({"id": cat["categoryId"], "name": " > ".join([*parents, cat["categoryName"]])})
        return out

    async def required_aspects(self, category_id: str) -> list[str]:
        data = await self._call("GET", f"/commerce/taxonomy/v1/category_tree/{await self._tree()}/get_item_aspects_for_category",
                                token=await app_token(), params={"category_id": category_id})
        return [a["localizedAspectName"] for a in data.get("aspects", [])
                if a.get("aspectConstraint", {}).get("aspectRequired")]

    # --- listing
    async def put_item(self, sku: str, body: dict[str, Any]) -> None:
        await self._call("PUT", f"/sell/inventory/v1/inventory_item/{quote(sku, safe='')}", json=body)

    async def put_group(self, key: str, body: dict[str, Any]) -> None:
        await self._call("PUT", f"/sell/inventory/v1/inventory_item_group/{quote(key, safe='')}", json=body)

    async def save_offer(self, offer_id: str | None, body: dict[str, Any]) -> str:
        """Create the offer, or update it when an earlier attempt already created one."""
        if not offer_id:
            try:
                return (await self._call("POST", "/sell/inventory/v1/offer", json=body))["offerId"]
            except UpstreamError as exc:
                # The SKU may already have an offer from an attempt whose answer was lost. eBay does not
                # document an error code for that, so look it up and keep the original error otherwise.
                try:
                    data = await self._call("GET", "/sell/inventory/v1/offer",
                                            params={"sku": body["sku"], "marketplace_id": self.marketplace})
                except UpstreamError:
                    data = {}
                if not data.get("offers"):
                    raise exc
                offer_id = data["offers"][0]["offerId"]
        await self._call("PUT", f"/sell/inventory/v1/offer/{offer_id}", json=body)
        return offer_id

    async def publish(self, offer_id: str) -> str:
        return (await self._call("POST", f"/sell/inventory/v1/offer/{offer_id}/publish"))["listingId"]

    async def publish_group(self, key: str) -> str:
        data = await self._call("POST", "/sell/inventory/v1/offer/publish_by_inventory_item_group",
                                json={"inventoryItemGroupKey": key, "marketplaceId": self.marketplace})
        return data["listingId"]

    async def withdraw(self, offer_id: str) -> None:
        await self._call("POST", f"/sell/inventory/v1/offer/{offer_id}/withdraw")

    async def withdraw_group(self, key: str) -> None:
        await self._call("POST", "/sell/inventory/v1/offer/withdraw_by_inventory_item_group",
                         json={"inventoryItemGroupKey": key, "marketplaceId": self.marketplace})

    async def update_price_quantity(self, rows: list[dict[str, Any]]) -> dict[str, str]:
        """rows: {sku, offer_id, price, quantity}. Returns {sku: error} for the rows eBay refused."""
        failed: dict[str, str] = {}
        for start in range(0, len(rows), 25):
            chunk = rows[start:start + 25]
            data = await self._call("POST", "/sell/inventory/v1/bulk_update_price_quantity", json={"requests": [{
                "sku": r["sku"],
                "shipToLocationAvailability": {"quantity": r["quantity"]},
                "offers": [{
                    "offerId": r["offer_id"], "availableQuantity": r["quantity"],
                    "price": {"value": f"{r['price']:.2f}", "currency": self.site["currency"]},
                }],
            } for r in chunk]})
            by_offer = {r["offer_id"]: r["sku"] for r in chunk}
            for res in data.get("responses", []):
                if int(res.get("statusCode", 200)) >= 400:
                    sku = res.get("sku") or by_offer.get(res.get("offerId"), "")
                    failed[sku] = _error_text(res, res["statusCode"])[0]
        return failed

    # --- orders
    async def open_orders(self) -> list[dict[str, Any]]:
        since = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        orders: list[dict[str, Any]] = []
        while True:
            data = await self._call("GET", "/sell/fulfillment/v1/order", params={
                "filter": f"creationdate:[{since}..],orderfulfillmentstatus:{{NOT_STARTED|IN_PROGRESS}}",
                "limit": "200", "offset": str(len(orders)),
            })
            page = data.get("orders", [])
            orders += page
            if not page or len(orders) >= int(data.get("total", 0)):
                return orders

    async def get_order(self, order_id: str) -> dict[str, Any]:
        return await self._call("GET", f"/sell/fulfillment/v1/order/{quote(order_id, safe='')}")

    async def add_tracking(self, order_id: str, line_item_id: str, quantity: int, number: str, carrier: str) -> None:
        await self._call("POST", f"/sell/fulfillment/v1/order/{quote(order_id, safe='')}/shipping_fulfillment", json={
            "lineItems": [{"lineItemId": line_item_id, "quantity": quantity}],
            "shippedDate": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            "shippingCarrierCode": carrier, "trackingNumber": number,
        }, retry=False)


# ---------------------------------------------------------------- Demo client
class DemoEbay:
    """Same interface as EbayClient; accepts everything and talks to nobody."""

    def __init__(self, marketplace: str):
        self.marketplace = marketplace
        self.site = MARKETPLACES[marketplace]

    async def policies(self):
        return {k: [{"id": f"demo-{k}", "name": "Demo policy"}] for k in ("payment", "return", "fulfillment")}

    async def create_location(self, key, address): ...

    async def suggest_categories(self, query):
        return [{"id": "20625", "name": "Home & Garden > Household Supplies > Other (demo)"}]

    async def required_aspects(self, category_id):
        return ["Brand", "Type"]

    async def put_item(self, sku, body): ...
    async def put_group(self, key, body): ...

    async def save_offer(self, offer_id, body):
        return offer_id or f"demo{random.randint(10**8, 10**9)}"

    async def publish(self, offer_id):
        return f"DEMO{random.randint(10**9, 10**10)}"

    publish_group = publish

    async def withdraw(self, offer_id): ...
    async def withdraw_group(self, key): ...

    async def update_price_quantity(self, rows):
        return {}

    async def open_orders(self):
        return []

    async def get_order(self, order_id):
        return {"orderPaymentStatus": "PAID", "cancelStatus": {"cancelState": "NONE_REQUESTED"}}

    async def add_tracking(self, order_id, line_item_id, quantity, number, carrier): ...


async def ebay_for(account: Any) -> EbayClient | DemoEbay:
    """Client for a connected account. Refreshes the token (the caller's commit saves it)."""
    if account.mode == "demo":
        return DemoEbay(account.marketplace)
    if not account.tokens:
        raise AppError("Tài khoản eBay chưa được kết nối.")
    tokens = decrypt(account.tokens)
    if tokens["expires_at"] < time.time() + 300:
        try:
            tokens |= await _token_call({
                "grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "scope": SCOPES,
            })
        except UpstreamUnknown:
            raise
        except UpstreamError as exc:
            raise UpstreamError(f"Kết nối eBay của {account.username} đã hết hạn, hãy kết nối lại.", "auth") from exc
        account.tokens = encrypt(tokens)
    return EbayClient(tokens["access_token"], account.marketplace)


def money(node: dict[str, Any] | None) -> Decimal:
    return Decimal(str((node or {}).get("value", "0")))
