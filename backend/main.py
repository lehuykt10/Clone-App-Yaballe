from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from research.api import router
from research.store import utcnow

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env")
app = FastAPI(title="DropShip Pro")
app.include_router(router)


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"success": False, "data": None, "error": message,
                         "meta": {"timestamp": utcnow().isoformat(), "source": "api"}}, status)


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
    return _error(exc.status_code, str(exc.detail))


@app.exception_handler(RequestValidationError)
async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
    fields = ", ".join(str(e["loc"][-1]) for e in exc.errors())
    return _error(422, f"Dữ liệu không hợp lệ: {fields}")


@app.get("/")
async def home() -> FileResponse:
    return FileResponse(ROOT / "static" / "research.html")


@app.get("/playbook")
async def playbook() -> FileResponse:
    return FileResponse(ROOT / "static" / "playbook.html")
