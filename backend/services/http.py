import asyncio
import random
from typing import Any

import httpx
import structlog

from errors import UpstreamError, UpstreamUnknown

logger = structlog.get_logger()

# Tests replace this with a MockTransport.
transport: httpx.AsyncBaseTransport | None = None


async def send(service: str, method: str, url: str, *, retry: bool = True, **kw: Any) -> httpx.Response:
    """HTTP with exponential backoff on 429/5xx/network errors.

    Pass retry=False for calls that must not run twice (placing an order): an unclear
    outcome then raises UpstreamUnknown at once. Bodies and headers are never logged.
    """
    attempts = 4 if retry else 1
    async with httpx.AsyncClient(timeout=40, transport=transport) as client:
        for attempt in range(1, attempts + 1):
            try:
                response = await client.request(method, url, **kw)
                problem = f"HTTP {response.status_code}"
                if response.status_code != 429 and response.status_code < 500:
                    return response
            except httpx.TransportError as exc:
                problem = type(exc).__name__
            logger.warning("upstream_retry", service=service, problem=problem, attempt=attempt)
            if attempt < attempts:
                await asyncio.sleep(2 ** (attempt - 1) + random.random())
    if problem == "HTTP 429":
        raise UpstreamError(f"{service} đang giới hạn số lượt gọi, hãy thử lại sau.", "429")
    raise UpstreamUnknown(f"{service} không phản hồi ({problem}).")
