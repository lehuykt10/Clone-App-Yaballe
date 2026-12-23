import time
from datetime import timedelta

from fastapi import APIRouter, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from api.deps import COOKIE, Db, Me, ok
from config import get_config
from errors import AppError
from models import User
from security import SESSION_DAYS, hash_password, make_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

_DUMMY_HASH = hash_password("timing-equaliser")
_failures: dict[str, list[float]] = {}
MAX_FAILURES, WINDOW = 10, 900


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)


def _login(response: Response, user: User) -> dict:
    ttl = timedelta(days=SESSION_DAYS)
    response.set_cookie(COOKIE, make_token(user.id, "session", ttl), max_age=int(ttl.total_seconds()),
                        httponly=True, samesite="lax", secure=get_config().frontend_url.startswith("https"))
    return ok({"email": user.email})


@router.post("/register")
async def register(body: Credentials, response: Response, db: Db):
    user = User(email=body.email.lower(), password_hash=hash_password(body.password))
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        raise AppError("Email này đã được đăng ký.", 409) from exc
    return _login(response, user)


@router.post("/login")
async def login(body: Credentials, response: Response, db: Db):
    email = body.email.lower()
    recent = [t for t in _failures.get(email, []) if t > time.time() - WINDOW]
    if len(recent) >= MAX_FAILURES:
        raise AppError("Sai mật khẩu quá nhiều lần, hãy thử lại sau 15 phút.", 429)
    user = await db.scalar(select(User).where(User.email == email))
    if not verify_password(body.password, user.password_hash if user else _DUMMY_HASH) or not user:
        _failures[email] = [*recent, time.time()]
        raise AppError("Email hoặc mật khẩu không đúng.", 401)
    _failures.pop(email, None)
    return _login(response, user)


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie(COOKIE)
    return ok()


@router.get("/me")
async def me(user: Me):
    return ok({"email": user.email})
