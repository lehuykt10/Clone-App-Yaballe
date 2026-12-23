from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import update

from api.routes import auth, connections, listings, orders, settings
from db import Session, init_db
from errors import AppError
from models import Listing, now

logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    # Background imports/publishes live in this process, so any still marked as running were cut off.
    async with Session() as db:
        await db.execute(update(Listing).where(Listing.status.in_(["importing", "publishing"]))
                         .values(status="error", error="Bị gián đoạn do máy chủ khởi động lại, hãy thử lại."))
        await db.commit()
    yield


app = FastAPI(title="DropShip Pro", lifespan=lifespan)
for module in (auth, settings, connections, listings, orders):
    app.include_router(module.router)


def _fail(message: str, status: int) -> JSONResponse:
    return JSONResponse({"success": False, "data": None, "error": message,
                         "meta": {"timestamp": now().isoformat()}}, status_code=status)


@app.exception_handler(AppError)
async def app_error(_: Request, exc: AppError):
    return _fail(exc.message, exc.status)


@app.exception_handler(RequestValidationError)
async def bad_request(_: Request, exc: RequestValidationError):
    fields = ", ".join(dict.fromkeys(".".join(str(p) for p in e["loc"][1:]) or "body" for e in exc.errors()))
    return _fail(f"Dữ liệu không hợp lệ: {fields}", 422)


@app.exception_handler(Exception)
async def crash(_: Request, exc: Exception):
    logger.exception("unhandled", error=type(exc).__name__, exc_info=exc)
    return _fail("Lỗi hệ thống, hãy thử lại.", 500)


@app.get("/api/health")
async def health():
    return {"ok": True}
