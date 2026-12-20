"""The one place ``langgraph_sdk`` is imported.

Everything the engine says to the Agent Server goes through the official SDK
(``chainlit-litestar[agent-server]``), and through this module so the rest of
the package can be read, imported and tested without it installed: ``import
chainlit`` must work on a deployment that never declared a graph.
``test_import_hygiene`` holds the line.

What the SDK already does, and is therefore not done again here: it retries
an unanswered connect, and it re-opens a dropped SSE stream up to five times
from the last event id it saw (``_async/http.py``). What it does not do is
the reason this module exists:

- the key is passed explicitly, ``None`` included -- left to itself the SDK
  reads ``LANGGRAPH_API_KEY``, then ``LANGSMITH_API_KEY``, which is the
  server's licence and must never leave in a header;
- a plain call (not a stream) that met a 5xx or a timeout is retried
  (``with_retry``) -- a stream never is, it has already shown frames;
- ``runs.cancel`` in SDK 0.4.17 has no ``reason``; Agent Server 0.20 reads
  ``?reason=taken`` (``langgraph_api/api/runs.py:_cancel_reason``), so it is
  passed through ``params``.

Facts verified against ``langgraph-api`` 0.20.4 rather than assumed:
``join_stream`` always ends with an ``end`` event carrying the run's status
(``join_run_stream`` calls ``_join_with_outcome(end=True)``), so no ``end``
parameter is needed; and the in-memory server hands out event ids only for
runs created with ``stream_resumable=True``, so every run is.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Optional, TypeVar

import httpx

from chainlit.logger import logger

if TYPE_CHECKING:
    from langgraph_sdk.client import LangGraphClient

__all__ = [
    "cancel_run",
    "is_conflict",
    "is_not_found",
    "is_retryable",
    "make_client",
    "status_of",
    "with_retry",
]

T = TypeVar("T")


def make_client(
    url: str,
    *,
    api_key: Optional[str],
    connect_timeout: float,
    read_timeout: float,
) -> "LangGraphClient":
    """A client for ``url``. ``api_key=None`` sends no key at all.

    Raises:
        RuntimeError: the ``agent-server`` extra is not installed.
    """
    try:
        from langgraph_sdk import get_client
    except ImportError as error:  # pragma: no cover - depends on the install
        raise RuntimeError(
            "cl.AgentGraph needs the Agent Server SDK: install "
            "chainlit-litestar[agent-server]."
        ) from error
    return get_client(
        url=url,
        api_key=api_key,
        # (connect, read, write, pool): the read timeout is the one a long
        # stream lives by, the others are how long a dead server costs.
        timeout=(connect_timeout, read_timeout, connect_timeout * 6, connect_timeout),
    )


def status_of(exc: BaseException) -> Optional[int]:
    """The HTTP status an SDK error carries, if any."""
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    return status if isinstance(status, int) else None


def is_not_found(exc: BaseException) -> bool:
    """404: no such thread or run. An answer ("there was none"), not a failure."""
    return status_of(exc) == 404


def is_conflict(exc: BaseException) -> bool:
    """409: ``multitask_strategy="reject"`` found a run already going."""
    return status_of(exc) == 409


def is_retryable(exc: BaseException) -> bool:
    """5xx, 408, 429 and network failures. A 4xx is a refusal and stays one."""
    status = status_of(exc)
    if status is None:
        return isinstance(exc, (httpx.TransportError, asyncio.TimeoutError))
    return status >= 500 or status in (408, 429)


async def with_retry(
    call: Callable[[], Awaitable[T]],
    *,
    operation: str,
    attempts: int = 3,
    delay: float = 0.5,
) -> T:
    """Retry one plain call on a 5xx or a network failure; raise anything else at once.

    Never around a stream, and never around ``runs.create``: a lost answer to
    a create retried is a second run, and a second run is a second charge.
    """
    for attempt in range(1, attempts + 1):
        try:
            return await call()
        except Exception as exc:
            if attempt == attempts or not is_retryable(exc):
                raise
            pause = delay * (2 ** (attempt - 1))
            logger.warning(
                "%s: attempt %d of %d failed (%s), retrying in %.1fs",
                operation,
                attempt,
                attempts,
                exc,
                pause,
            )
            await asyncio.sleep(pause)
    raise AssertionError("unreachable")  # pragma: no cover


async def cancel_run(
    client: "LangGraphClient",
    thread_id: str,
    run_id: str,
    *,
    taken: bool = False,
) -> None:
    """Cancel a run, keeping what it wrote (``action="interrupt"``, never ``rollback``).

    ``taken`` says the run was cancelled to make room for its successor -- a
    steer, a retry -- so its ending is recorded as ``cancel_reason="taken:
    ..."`` and nobody reads it as the person pressing Stop. A run that has
    already ended answers 404 or 409 on some servers; both mean "nothing left
    to cancel" and are not errors here.
    """
    params: dict[str, Any] = {"reason": "taken"} if taken else {}
    try:
        await with_retry(
            lambda: client.runs.cancel(
                thread_id, run_id, action="interrupt", params=params or None
            ),
            operation=f"runs.cancel({run_id})",
        )
    except Exception as exc:
        if is_not_found(exc) or is_conflict(exc):
            return
        raise
