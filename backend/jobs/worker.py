"""Background worker: python -m jobs.worker  (run exactly one)."""
import asyncio
from collections.abc import Awaitable, Callable

import structlog

from db import init_db
from jobs.monitor import monitor_due
from jobs.orders import sync_all_orders, sync_all_tracking

logger = structlog.get_logger()


async def every(seconds: int, job: Callable[[], Awaitable[object]]) -> None:
    while True:
        try:
            await job()
        except Exception:
            logger.exception("job_crashed", job=job.__name__)
        await asyncio.sleep(seconds)


async def main() -> None:
    await init_db()
    logger.info("worker_started")
    await asyncio.gather(
        every(60, monitor_due),
        every(600, sync_all_orders),
        every(3600, sync_all_tracking),
    )


if __name__ == "__main__":
    asyncio.run(main())
