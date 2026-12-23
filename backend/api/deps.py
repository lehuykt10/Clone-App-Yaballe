from datetime import timedelta
from typing import Annotated, Any

from fastapi import Cookie, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_session
from errors import AppError
from models import User, now
from security import read_token

Db = Annotated[AsyncSession, Depends(get_session)]
COOKIE = "dp_session"


def ok(data: Any = None, **meta: Any) -> dict[str, Any]:
    return {"success": True, "data": data, "error": None, "meta": {"timestamp": now().isoformat(), **meta}}


async def current_user(db: Db, dp_session: Annotated[str | None, Cookie()] = None) -> User:
    claims = read_token(dp_session, "session") if dp_session else None
    user = await db.get(User, claims["sub"]) if claims else None
    if not user:
        raise AppError("Bạn cần đăng nhập.", 401)
    return user


Me = Annotated[User, Depends(current_user)]
STATE_TTL = timedelta(minutes=15)


async def owned(db: AsyncSession, model: Any, item_id: str, user: User) -> Any:
    """Load a row only if it belongs to this user."""
    row = await db.get(model, item_id)
    if not row or row.user_id != user.id:
        raise AppError("Không tìm thấy.", 404)
    return row
