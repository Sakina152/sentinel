"""Run async entry points with an event loop that works on every OS.

psycopg's async driver can't use Windows' default ProactorEventLoop, so on
Windows we use the SelectorEventLoop instead. Linux/macOS are unaffected.
"""

from __future__ import annotations

import asyncio
import sys
from typing import Any, Coroutine, TypeVar

T = TypeVar("T")


def run(coro: Coroutine[Any, Any, T]) -> T:
    # The Windows console defaults to cp1252, which can't print many characters
    # models produce (e.g. narrow no-break spaces). Print UTF-8 instead.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if sys.platform == "win32":
        return asyncio.run(coro, loop_factory=asyncio.SelectorEventLoop)
    return asyncio.run(coro)
