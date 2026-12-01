import asyncio
import logging
from collections.abc import Callable
from typing import Any

import flet as ft

logger = logging.getLogger(__name__)


def run_in_background(
    page: ft.Page,
    work: Callable[[], Any],
    on_done: Callable[[Any], None] | None = None,
    on_error: Callable[[Exception], None] | None = None,
) -> None:
    """Run blocking work (network, SQLite) in a worker thread, then call on_done/on_error
    back on the event-loop thread - the only thread where Flet controls may be updated."""

    async def runner() -> None:
        try:
            result = await asyncio.to_thread(work)
        except Exception as exc:
            if on_error is None:
                logger.error("Background work failed", exc_info=exc)
            else:
                on_error(exc)
        else:
            if on_done is not None:
                on_done(result)

    page.run_task(runner)
