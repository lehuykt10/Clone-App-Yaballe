import base64
import hashlib
import json
from typing import Any

import structlog
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from api.aliexpress import client as ali
from api.deps import STATE_TTL, Db, Me, ok, owned
from api.ebay import client as ebay
from config import get_config
from errors import AppError
from models import EbayAccount, Listing, Order
from security import decrypt, encrypt, make_token, read_token

router = APIRouter(prefix="/api", tags=["connections"])
logger = structlog.get_logger()


def _done(query: str) -> RedirectResponse:
    return RedirectResponse(f"{get_config().frontend_url}/settings?{query}", status_code=303)


def _check_state(state: str, purpose: str, user_id: str) -> dict[str, Any]:
    claims = read_token(state, purpose)
    if not claims or claims["sub"] != user_id:
        raise AppError("Phiên kết nối đã hết hạn, hãy thử lại.")
    return claims


@router.get("/connections")
async def overview(user: Me, db: Db):
    cfg = get_config()
    accounts = await db.scalars(select(EbayAccount).where(EbayAccount.user_id == user.id)
                                .order_by(EbayAccount.created_at))
    return ok({
        "demo_mode": cfg.demo_mode, "ebay_ready": cfg.ebay_ready, "ebay_sandbox": cfg.ebay_sandbox,
        "aliexpress_ready": cfg.aliexpress_ready, "telegram_ready": bool(cfg.telegram_bot_token),
        "marketplaces": list(ebay.MARKETPLACES),
        "aliexpress": {"account": decrypt(user.aliexpress).get("account", "")} if user.aliexpress else None,
        "ebay_accounts": [{
            "id": a.id, "username": a.username, "mode": a.mode, "marketplace": a.marketplace,
            "currency": ebay.MARKETPLACES[a.marketplace]["currency"], "config": a.config or {},
        } for a in accounts],
    })


# ---------------------------------------------------------------- AliExpress
@router.get("/aliexpress/connect")
async def ali_connect(user: Me):
    if not get_config().aliexpress_ready:
        raise AppError("Máy chủ chưa có ALIEXPRESS_APP_KEY / ALIEXPRESS_APP_SECRET.")
    return ok({"url": ali.authorize_url(make_token(user.id, "aliexpress", STATE_TTL))})


@router.get("/aliexpress/callback")
async def ali_callback(user: Me, db: Db, code: str = "", state: str = ""):
    try:
        _check_state(state, "aliexpress", user.id)
        user.aliexpress = encrypt(await ali.exchange_code(code))
    except AppError as exc:
        logger.warning("aliexpress_connect_failed", error=exc.message)
        return _done("error=aliexpress")
    await db.commit()
    return _done("connected=aliexpress")


@router.delete("/aliexpress")
async def ali_disconnect(user: Me, db: Db):
    user.aliexpress = None
    await db.commit()
    return ok()


# ---------------------------------------------------------------- eBay
@router.get("/ebay/connect")
async def ebay_connect(user: Me, marketplace: str = "EBAY_US"):
    if marketplace not in ebay.MARKETPLACES:
        raise AppError("Site eBay không hỗ trợ.")
    if not get_config().ebay_ready:
        raise AppError("Máy chủ chưa có EBAY_APP_ID / EBAY_CERT_ID / EBAY_RUNAME.")
    return ok({"url": ebay.authorize_url(make_token(user.id, "ebay", STATE_TTL, mk=marketplace))})


@router.get("/ebay/callback")
async def ebay_callback(user: Me, db: Db, code: str = "", state: str = ""):
    try:
        marketplace = _check_state(state, "ebay", user.id)["mk"]
        tokens = await ebay.exchange_code(code)
        username = await ebay.EbayClient(tokens["access_token"], marketplace).username()
    except AppError as exc:
        logger.warning("ebay_connect_failed", error=exc.message)
        return _done("error=ebay")
    account = await db.scalar(select(EbayAccount).where(
        EbayAccount.user_id == user.id, EbayAccount.username == username, EbayAccount.marketplace == marketplace))
    if not account:
        account = EbayAccount(user_id=user.id, username=username, marketplace=marketplace, mode="api", config={})
        db.add(account)
    account.tokens = encrypt(tokens)
    await db.commit()
    return _done("connected=ebay")


@router.post("/ebay/demo")
async def ebay_demo(user: Me, db: Db):
    if not get_config().demo_mode:
        raise AppError("Chế độ demo đã tắt.")
    exists = await db.scalar(select(EbayAccount.id).where(EbayAccount.user_id == user.id, EbayAccount.mode == "demo"))
    if not exists:
        db.add(EbayAccount(user_id=user.id, username="demo-seller", mode="demo", config={
            "payment_policy_id": "demo", "return_policy_id": "demo", "fulfillment_policy_id": "demo",
            "location_key": "demo"}))
        await db.commit()
    return ok()


@router.get("/ebay/{account_id}/policies")
async def policies(account_id: str, user: Me, db: Db):
    account = await owned(db, EbayAccount, account_id, user)
    data = await (await ebay.ebay_for(account)).policies()
    await db.commit()
    return ok(data)


class AccountConfig(BaseModel):
    payment_policy_id: str = Field(min_length=1, max_length=40)
    return_policy_id: str = Field(min_length=1, max_length=40)
    fulfillment_policy_id: str = Field(min_length=1, max_length=40)
    # Where items ship from; shown to buyers as the item location.
    city: str = Field(min_length=1, max_length=80)
    state: str = Field(default="", max_length=80)
    country: str = Field(pattern=r"^[A-Z]{2}$")


@router.put("/ebay/{account_id}/config")
async def save_config(account_id: str, body: AccountConfig, user: Me, db: Db):
    account = await owned(db, EbayAccount, account_id, user)
    # A location's address cannot be edited freely on eBay, so each address gets its own key.
    place = f"{body.country}|{body.state}|{body.city}".lower()
    key = "dp-" + hashlib.sha256(place.encode()).hexdigest()[:12]
    address = {"city": body.city, "country": body.country}
    if body.state:
        address["stateOrProvince"] = body.state
    elif body.country == "CN":
        address["stateOrProvince"] = body.city
    await (await ebay.ebay_for(account)).create_location(key, address)
    account.config = {**body.model_dump(), "location_key": key}
    await db.commit()
    return ok(account.config)


@router.delete("/ebay/{account_id}")
async def disconnect(account_id: str, user: Me, db: Db):
    account = await owned(db, EbayAccount, account_id, user)
    used = await db.scalar(select(func.count()).select_from(Listing).where(Listing.account_id == account.id))
    used += await db.scalar(select(func.count()).select_from(Order).where(Order.account_id == account.id))
    if used:
        raise AppError("Tài khoản còn listing hoặc đơn hàng nên không thể xoá.")
    await db.delete(account)
    await db.commit()
    return ok()


# ---------------------------------------------------------------- eBay account-deletion notifications
def _deletion_endpoint() -> str:
    return f"{get_config().frontend_url}/api/ebay/account-deletion"


@router.get("/ebay/account-deletion")
async def deletion_challenge(challenge_code: str):
    text = challenge_code + get_config().ebay_verification_token + _deletion_endpoint()
    return {"challengeResponse": hashlib.sha256(text.encode()).hexdigest()}


async def verify_ebay_signature(header: str, body: bytes) -> bool:
    try:
        info = json.loads(base64.b64decode(header))
        kid, signature = str(info["kid"]), base64.b64decode(info["signature"])
    except (ValueError, KeyError, TypeError):
        return False
    if not kid.replace("-", "").isalnum():
        return False
    try:
        key_text = await ebay.public_key(kid)
        body_b64 = key_text.replace("-----BEGIN PUBLIC KEY-----", "").replace("-----END PUBLIC KEY-----", "")
        key = serialization.load_der_public_key(base64.b64decode(body_b64))
        key.verify(signature, body, ec.ECDSA(hashes.SHA1()))  # eBay signs with ECDSA/SHA1
    except (InvalidSignature, ValueError, AttributeError, TypeError, AppError):
        return False
    return True


@router.post("/ebay/account-deletion")
async def deletion_notice(request: Request, db: Db):
    """An eBay user closed their account: erase their personal data from our orders."""
    body = await request.body()
    if not await verify_ebay_signature(request.headers.get("x-ebay-signature", ""), body):
        raise AppError("Chữ ký không hợp lệ.", 412)
    username = json.loads(body).get("notification", {}).get("data", {}).get("username")
    if username:
        await db.execute(update(Order).where(Order.buyer_username == username)
                         .values(buyer_username="", ship_to=None))
        await db.commit()
    return ok()
