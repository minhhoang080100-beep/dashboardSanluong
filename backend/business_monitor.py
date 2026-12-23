"""Keep the active Bravo report current on startup and while the dashboard runs."""
import asyncio
from contextlib import asynccontextmanager
import logging
import os

if __package__:
    from . import business_refresh as refresh
else:
    import business_refresh as refresh

log = logging.getLogger(__name__)


def enabled(app):
    return bool(os.getenv("DASHBOARD_STATE_PATH") and not hasattr(app.state, "control_store")
                and os.getenv("DASHBOARD_BRAVO_BACKGROUND", "1").strip() == "1"
                and refresh._history_enabled(refresh.report_path()))


def check():
    # The same interval, file lock, year safeguards and retry window apply to
    # on-demand reads. Never use a timer to reopen a closed accounting year.
    try:
        _, status = refresh.refresh_if_due(refresh._existing())
    except Exception as exc:
        log.warning("Bravo automatic check interrupted (%s)", type(exc).__name__)
        return "failed"
    if status == "updated":
        log.info("Bravo active year refreshed")
    return status


async def watch():
    failures = 0
    while True:
        status = await asyncio.to_thread(check)
        failures = min(failures + 1, 4) if status == "failed" else 0
        await asyncio.sleep(60 * (2 ** max(0, failures - 1)))


@asynccontextmanager
async def lifespan(app):
    worker = asyncio.create_task(watch()) if enabled(app) else None
    try:
        yield
    finally:
        if worker is not None:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
