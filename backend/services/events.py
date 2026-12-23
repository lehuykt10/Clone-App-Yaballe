import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import get_config
from errors import AppError
from models import Event, User
from services import http

logger = structlog.get_logger()


async def log_event(db: AsyncSession, user: User, kind: str, message: str,
                    listing_id: str | None = None, *, once: bool = False, notify: bool = False) -> None:
    """Record history. once=True skips a repeat of the listing's latest event of this kind."""
    if once:
        last = await db.scalar(select(Event.message).where(
            Event.user_id == user.id, Event.kind == kind, Event.listing_id == listing_id,
        ).order_by(Event.created_at.desc()).limit(1))
        if last == message:
            return
    db.add(Event(user_id=user.id, listing_id=listing_id, kind=kind, message=message))
    token, chat = get_config().telegram_bot_token, user.prefs["telegram_chat_id"]
    if notify and token and chat:
        try:
            await http.send("Telegram", "POST", f"https://api.telegram.org/bot{token}/sendMessage",
                            json={"chat_id": chat, "text": message}, retry=False)
        except AppError as exc:
            logger.warning("telegram_failed", error=exc.message)
