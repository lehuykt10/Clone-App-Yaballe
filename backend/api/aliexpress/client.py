"""AliExpress Open Platform (Dropshipping API) client, plus a fake supplier for demo mode."""
import hashlib
import hmac
import json
import random
import re
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol
from urllib.parse import urlencode

from config import get_config
from errors import AppError, UpstreamError
from services import http

TOP_URL = "https://api-sg.aliexpress.com/sync"
REST_URL = "https://api-sg.aliexpress.com/rest"
AUTHORIZE_URL = "https://api-sg.aliexpress.com/oauth/authorize"
SERVICE = "AliExpress"


@dataclass
class SourceVariant:
    sku_id: str
    sku_attr: str
    options: dict[str, str]
    price: Decimal
    stock: int
    image: str | None = None


@dataclass
class SourceProduct:
    id: str
    title: str
    images: list[str]
    properties: dict[str, list[str]]
    variants: list[SourceVariant]
    available: bool = True
    shipping_cost: Decimal = Decimal(0)
    shipping_service: str = ""
    shipping_days: int | None = None
    is_demo: bool = False


@dataclass
class SourceOrder:
    status: str
    cancelled: bool = False
    cost: Decimal | None = None
    tracking: list[tuple[str, str]] = field(default_factory=list)  # (number, service)


class Supplier(Protocol):
    async def fetch(self, product_id: str, country: str, currency: str) -> SourceProduct: ...
    async def place_order(self, items: list[dict[str, Any]], address: dict[str, str]) -> str: ...
    async def get_order(self, order_id: str) -> SourceOrder: ...


def parse_product_id(text: str) -> str | None:
    text = text.strip()
    if re.fullmatch(r"\d{8,20}", text):
        return text
    match = re.search(r"aliexpress\.[a-z.]+/(?:[^\s?#]*/)?(?:item|i)/(?:[^/?#\s]*/)?(\d{8,20})", text, re.I)
    return match.group(1) if match else None


def sign(params: dict[str, str], secret: str, path: str = "") -> str:
    base = path + "".join(f"{k}{params[k]}" for k in sorted(params))
    return hmac.new(secret.encode(), base.encode(), hashlib.sha256).hexdigest().upper()


def _items(node: Any) -> list[Any]:
    """Lists arrive either bare or wrapped as {"some_dto_name": [...]}."""
    if isinstance(node, dict):
        node = next((v for v in node.values() if isinstance(v, list)), [])
    return node or []


def _money(text: Any) -> Decimal | None:
    match = re.search(r"\d[\d,]*(?:\.\d+)?", str(text or ""))
    try:
        return Decimal(match.group().replace(",", "")) if match else None
    except InvalidOperation:
        return None


def _raise_api_error(data: dict[str, Any]) -> None:
    error = data.get("error_response")
    if error is None and str(data.get("code", "0")) != "0":
        error = data
    if error:
        code = str(error.get("code", ""))
        text = error.get("sub_msg") or error.get("msg") or error.get("message") or code
        raise UpstreamError(f"AliExpress báo lỗi: {text}", code)


# ---------------------------------------------------------------- OAuth
def authorize_url(state: str) -> str:
    cfg = get_config()
    return AUTHORIZE_URL + "?" + urlencode({
        "response_type": "code",
        "force_auth": "true",
        "client_id": cfg.aliexpress_app_key,
        "redirect_uri": f"{cfg.frontend_url}/api/aliexpress/callback",
        "state": state,
    })


async def _token_call(path: str, params: dict[str, str]) -> dict[str, Any]:
    cfg = get_config()
    params = {
        **params,
        "app_key": cfg.aliexpress_app_key,
        "sign_method": "sha256",
        "timestamp": str(int(time.time() * 1000)),
    }
    params["sign"] = sign(params, cfg.aliexpress_app_secret, path)
    response = await http.send(SERVICE, "POST", REST_URL + path, data=params, retry=False)
    data = response.json()
    _raise_api_error(data)
    if not data.get("access_token"):
        raise UpstreamError("AliExpress không trả về access token.")
    return {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token", ""),
        "expires_at": time.time() + int(data.get("expires_in", 86400)),
        "account": data.get("account") or data.get("user_nick") or "",
    }


async def exchange_code(code: str) -> dict[str, Any]:
    return await _token_call("/auth/token/create", {"code": code})


async def refresh(refresh_token: str) -> dict[str, Any]:
    return await _token_call("/auth/token/refresh", {"refresh_token": refresh_token})


# ---------------------------------------------------------------- Live client
class AliExpressClient:
    def __init__(self, access_token: str):
        self._token = access_token

    async def _call(self, method: str, params: dict[str, Any], retry: bool = True) -> dict[str, Any]:
        cfg = get_config()
        body = {
            **{k: str(v) for k, v in params.items()},
            "method": method,
            "app_key": cfg.aliexpress_app_key,
            "session": self._token,
            "sign_method": "sha256",
            "simplify": "true",
            "timestamp": str(int(time.time() * 1000)),
        }
        body["sign"] = sign(body, cfg.aliexpress_app_secret)
        response = await http.send(SERVICE, "POST", TOP_URL, data=body, retry=retry)
        try:
            data = response.json()
        except ValueError as exc:
            raise UpstreamError("AliExpress trả về dữ liệu không hợp lệ.") from exc
        _raise_api_error(data)
        inner = data.get(method.replace(".", "_") + "_response", data)
        _raise_api_error(inner)
        return inner

    async def fetch(self, product_id: str, country: str, currency: str) -> SourceProduct:
        data = await self._call("aliexpress.ds.product.get", {
            "product_id": product_id,
            "ship_to_country": country,
            "target_currency": currency,
            "target_language": "EN",
        })
        result = data.get("result")
        if not result or not result.get("ae_item_base_info_dto"):
            raise UpstreamError(f"AliExpress: {data.get('rsp_msg') or 'không tìm thấy sản phẩm'}",
                                str(data.get("rsp_code", "")))
        product = parse_product(product_id, result, country, currency)
        in_stock = next((v for v in product.variants if v.stock > 0), None)
        if product.available and in_stock:
            await self._add_freight(product, in_stock.sku_id, country, currency)
        return product

    async def _add_freight(self, product: SourceProduct, sku_id: str, country: str, currency: str) -> None:
        data = await self._call("aliexpress.ds.freight.query", {
            "queryDeliveryReq": json.dumps({
                "quantity": 1, "shipToCountry": country, "productId": int(product.id),
                "selectedSkuId": sku_id, "language": "en_US", "currency": currency, "locale": "en_US",
            })
        })
        result = data.get("result") or {}
        options = []
        for opt in _items(result.get("delivery_options")):
            free = str(opt.get("free_shipping", "")).lower() == "true"
            # The formatted amount is read because "*_cent" is not consistently in cents.
            cost = Decimal(0) if free else _money(opt.get("shipping_fee_format"))
            if cost is not None:
                options.append((str(opt.get("tracking", "")).lower() != "true", cost, opt))
        if not options:
            # Never assume free shipping: that would list the item below cost.
            raise UpstreamError(f"AliExpress không có giá vận chuyển tới {country} cho sản phẩm này.", "no_freight")
        _, cost, best = min(options, key=lambda o: o[:2])  # tracked first, then cheapest
        product.shipping_cost = cost
        product.shipping_service = str(best.get("code") or "")
        days = best.get("max_delivery_days")
        product.shipping_days = int(days) if str(days or "").isdigit() else None

    async def place_order(self, items: list[dict[str, Any]], address: dict[str, str]) -> str:
        payload = {"logistics_address": address, "product_items": items}
        data = await self._call(
            "aliexpress.ds.order.create",
            {"param_place_order_request4_open_api_d_t_o": json.dumps(payload)},
            retry=False,
        )
        result = data.get("result") or {}
        if str(result.get("is_success", "")).lower() != "true":
            code = str(result.get("error_code", ""))
            raise UpstreamError(f"AliExpress từ chối đơn: {result.get('error_msg') or code or 'không rõ lý do'}", code)
        return ",".join(str(i) for i in _items(result.get("order_list")))

    async def get_order(self, order_id: str) -> SourceOrder:
        data = await self._call("aliexpress.trade.ds.order.get", {
            "single_order_query": json.dumps({"order_id": int(order_id)}),
        })
        result = data.get("result") or {}
        logistics = _items(result.get("logistics_info_list"))
        status = str(result.get("order_status", ""))
        return SourceOrder(
            status=status,
            cancelled=status == "IN_CANCEL" or str(result.get("logistics_status")) == "CANCELLED",
            cost=_money((result.get("order_amount") or {}).get("amount")),
            tracking=[(str(i["logistics_no"]), str(i.get("logistics_service", "")))
                      for i in logistics if i.get("logistics_no")],
        )


def parse_product(product_id: str, result: dict[str, Any], country: str, currency: str) -> SourceProduct:
    base = result["ae_item_base_info_dto"]
    rows = []
    for sku in _items(result.get("ae_item_sku_info_dtos")):
        price = _money(sku.get("offer_sale_price")) or _money(sku.get("sku_price"))
        if not price:
            continue
        got = sku.get("currency_code")
        if got and got != currency:
            raise UpstreamError(f"AliExpress trả giá bằng {got} thay vì {currency}.", "currency")
        stock = next((sku[k] for k in ("sku_available_stock", "s_k_u_available_stock", "ipm_sku_stock")
                      if sku.get(k) is not None), 0)
        if str(sku.get("sku_stock", "true")).lower() == "false":
            stock = 0
        options, image, ships_from = {}, None, ""
        for prop in _items(sku.get("ae_sku_property_dtos") or sku.get("aeop_s_k_u_propertys")):
            name = str(prop.get("sku_property_name") or "Option").strip()
            value = str(prop.get("property_value_definition_name") or prop.get("sku_property_value") or "").strip()
            if name.lower() in ("ships from", "ship from"):
                ships_from = value  # a warehouse, not something an eBay buyer picks
                continue
            options[name] = value
            image = image or prop.get("sku_image")
        rows.append((ships_from, SourceVariant(
            sku_id=str(sku.get("sku_id") or sku.get("id") or ""),
            sku_attr=str(sku.get("sku_attr") or sku.get("id") or ""),
            options=options, price=price, stock=int(stock), image=image,
        )))

    # Keep one warehouse only: the buyer's country if offered, else China, else the first.
    warehouses = list(dict.fromkeys(w for w, _ in rows))
    names = {"US": "united states", "GB": "united kingdom", "AU": "australia", "CA": "canada"}
    keep = next((w for w in warehouses if w.lower() == names.get(country)), None) \
        or next((w for w in warehouses if "china" in w.lower() or w.upper() == "CN"), None) \
        or (warehouses[0] if warehouses else "")

    properties: dict[str, list[str]] = {}
    for attr in _items(result.get("ae_item_properties")):
        name, value = str(attr.get("attr_name") or "").strip(), str(attr.get("attr_value") or "").strip()
        if name and value and value.lower() not in ("none", "no", "n/a"):
            properties.setdefault(name, []).append(value)

    media = result.get("ae_multimedia_info_dto") or {}
    status = str(base.get("product_status_type") or "onSelling")
    return SourceProduct(
        id=product_id,
        title=str(base.get("subject") or ""),
        images=[u for u in str(media.get("image_urls") or "").split(";") if u],
        properties=properties,
        variants=[v for w, v in rows if w == keep],
        available=status.lower() == "onselling",
    )


# ---------------------------------------------------------------- Demo supplier
_DEMO_PRODUCTS = [
    ("2026 New Pet Hair Remover Roller Reusable Lint Remover Hot Sale Free Shipping Dog Cat Hair Cleaner for Sofa Bed", "Pet Supplies"),
    ("LED Motion Sensor Night Light USB Rechargeable Wireless Cabinet Light Kitchen Closet Stairs High Quality", "Lighting"),
    ("Kitchen Vegetable Chopper Multifunctional Slicer Onion Dicer with Container Wholesale Dropshipping", "Kitchen"),
    ("Magnetic Phone Holder for Car Air Vent 360 Rotation Universal Mount Stand Best Seller", "Car Accessories"),
    ("Portable Neck Fan Bladeless Rechargeable Hanging Fan 3 Speed Silent Outdoor Travel New Arrival", "Home Appliance"),
]


class DemoSupplier:
    """Deterministic fake products; prices and stock drift every few minutes to exercise the monitor."""

    async def fetch(self, product_id: str, country: str, currency: str) -> SourceProduct:
        fixed = random.Random(product_id)
        drift = random.Random(f"{product_id}:{int(time.time() // 120)}")
        title, kind = fixed.choice(_DEMO_PRODUCTS)
        base = Decimal(fixed.randint(300, 2500)) / 100
        variants = []
        for i, color in enumerate(fixed.sample(["Black", "White", "Pink", "Blue", "Green"], 3)):
            price = (base + i) * Decimal(drift.randint(92, 110)) / 100
            variants.append(SourceVariant(
                sku_id=f"{product_id}{i}", sku_attr=f"14:{i}#{color}", options={"Color": color},
                price=price.quantize(Decimal("0.01")), stock=0 if drift.random() < 0.15 else drift.randint(20, 900),
            ))
        return SourceProduct(
            id=product_id, title=title, images=[],
            properties={"Type": [kind], "Material": ["ABS"], "Origin": ["Mainland China"]},
            variants=variants, shipping_cost=Decimal("1.99"), shipping_service="DEMO_STANDARD",
            shipping_days=12, is_demo=True,
        )

    async def place_order(self, items: list[dict[str, Any]], address: dict[str, str]) -> str:
        return f"DEMO{random.randint(10**9, 10**10)}"

    async def get_order(self, order_id: str) -> SourceOrder:
        return SourceOrder("WAIT_BUYER_ACCEPT_GOODS", tracking=[(f"DEMOTRK{order_id[-8:]}", "DEMO")])


async def supplier_for(user: Any, *, demo: bool) -> Supplier:
    """Client for this user's AliExpress account. Refreshes the token when close to expiry
    (the caller's commit saves it)."""
    from security import decrypt, encrypt

    if demo:
        if not get_config().demo_mode:
            raise AppError("Chế độ demo đã tắt.")
        return DemoSupplier()
    if not user.aliexpress:
        raise AppError("Chưa kết nối AliExpress. Vào Cài đặt → Kết nối AliExpress.")
    tokens = decrypt(user.aliexpress)
    if tokens["expires_at"] < time.time() + 3600:
        try:
            fresh = await refresh(tokens["refresh_token"])
        except UpstreamError as exc:
            if tokens["expires_at"] < time.time():
                raise UpstreamError("Kết nối AliExpress đã hết hạn, hãy kết nối lại trong Cài đặt.", "auth") from exc
        else:
            tokens = {**tokens, **fresh, "account": fresh["account"] or tokens.get("account", "")}
            user.aliexpress = encrypt(tokens)
    return AliExpressClient(tokens["access_token"])
