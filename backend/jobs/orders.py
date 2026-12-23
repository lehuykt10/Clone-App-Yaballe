import structlog
from sqlalchemy import select

from db import Session
from models import EbayAccount, Order, User
from services.events import log_event
from services.listings import friendly_error
from services.orders import sync_account, sync_tracking

logger = structlog.get_logger()


async def sync_all_orders() -> None:
    async with Session() as db:
        ids = list(await db.scalars(select(EbayAccount.id).where(EbayAccount.mode == "api")))
    for account_id in ids:
        async with Session() as db:
            account = await db.get(EbayAccount, account_id)
            user = await db.get(User, account.user_id)
            try:
                await sync_account(db, user, account)
            except Exception as exc:  # job boundary
                message = await friendly_error(exc, "order_sync_failed", account_id=account_id)
                await db.rollback()
                user = await db.get(User, user.id, populate_existing=True)
                await log_event(db, user, "order_sync_error", f"Không đồng bộ được đơn hàng eBay: {message}",
                                once=True, notify=True)
                await db.commit()


async def sync_all_tracking() -> None:
    async with Session() as db:
        ids = list(await db.scalars(select(Order.id).where(
            Order.status == "ordered", Order.source_order_id.is_not(None))))
    for order_id in ids:
        async with Session() as db:
            order = await db.get(Order, order_id)
            user = await db.get(User, order.user_id)
            try:
                await sync_tracking(db, user, order)
            except Exception as exc:  # job boundary
                message = await friendly_error(exc, "tracking_failed", order_id=order_id)
                await db.rollback()
                order = await db.get(Order, order_id, populate_existing=True)
                order.error = message
                await db.commit()
