"""``POST {webhook_path}``: the Agent Server saying a run has ended.

The road for a run whose reader is gone -- the tab closed, the process
restarted in the middle of a deploy. The plugin mounts it when
``[agent_server].webhook_path`` is set; the run is created with
``webhook=[agent_server].webhook_url`` and the server posts the run row and
the root graph's final ``values`` there (0.19+: root values only).

Guarded before the body is read: the token travels in a header the server
adds from its own ``langgraph.json`` (``webhooks.headers``), compared in
constant time, and an empty configured token closes the route to everyone
-- a webhook that accepted any caller would let anybody finish anybody's
run. The route is outside the application's authentication
(``exclude_from_auth``): the caller is a server, not a person.

The answer is 200 for everything that was handled, including a duplicate
and a run that is not this application's: a retry would change nothing. A
handler that raised answers 500, and the claim on the run was given back,
so the server's retry finishes it.
"""

from __future__ import annotations

import hmac
import os
from typing import TYPE_CHECKING, Any

import msgspec
from litestar import Request, Response, post
from litestar.connection import ASGIConnection
from litestar.di import NamedDependency
from litestar.exceptions import NotAuthorizedException
from litestar.handlers.base import BaseRouteHandler
from litestar.params import SkipValidation

from chainlit.logger import logger

if TYPE_CHECKING:
    from chainlit.config import AgentServerSettings

__all__ = ["WEBHOOK_MAX_BODY", "webhook_handler"]

#: The body is the run row plus the root graph's final ``values`` -- the
#: whole conversation state, which grows with the thread. Litestar's 10 MB
#: default would turn a long thread's ending into a 413, and that run would
#: wait for the next resume to be finished. Sized for state, not uploads.
WEBHOOK_MAX_BODY = 64 * 1024 * 1024


def _token_ok(settings: "AgentServerSettings", given: str | None) -> bool:
    expected = (
        os.environ.get(settings.webhook_token_env, "")
        if settings.webhook_token_env
        else ""
    )
    if not expected or not given:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), given.encode("utf-8"))


def webhook_handler(settings: "AgentServerSettings") -> Any:
    """The route handler for ``settings.webhook_path``."""

    def guard(
        connection: ASGIConnection[Any, Any, Any, Any], _: BaseRouteHandler
    ) -> None:
        if not _token_ok(
            settings, connection.headers.get(settings.webhook_token_header)
        ):
            raise NotAuthorizedException("agent server webhook: bad or missing token")

    @post(
        settings.webhook_path,
        guards=[guard],
        opt={"exclude_from_auth": True},
        include_in_schema=False,
        name="chainlit_agent_server_webhook",
        request_max_body_size=WEBHOOK_MAX_BODY,
    )
    async def agent_server_webhook(
        request: Request[Any, Any, Any],
        runner: SkipValidation[NamedDependency[Any]],
    ) -> Response[Any]:
        from chainlit.agent_server import engine

        try:
            payload = msgspec.json.decode(await request.body())
        except msgspec.DecodeError:
            return Response({"result": "malformed"}, status_code=400)
        if not isinstance(payload, dict):
            return Response({"result": "malformed"}, status_code=400)
        try:
            result = await engine.finish_from_webhook(runner, payload)
        except Exception:
            logger.exception(
                "Finishing run %s from its webhook failed", payload.get("run_id")
            )
            return Response({"result": "failed"}, status_code=500)
        logger.info("Webhook of run %s: %s", payload.get("run_id"), result)
        return Response({"result": result}, status_code=200)

    return agent_server_webhook
