"""The pinned registry tab across a cold resume, against the real database.

The tab holds no element, so no row brings it back: only the ``__sidebar``
record does, and ``state_from_meta`` used to drop every slot it found no
rows for. The application pins it once, in ``on_chat_start``, and never
again -- if the tab is in the resumed panel, the engine put it there.
"""

from __future__ import annotations

from typing import Any, List

import pytest
from litestar.testing import create_test_client

import chainlit as cl
from chainlit.plugin import ChainlitPlugin
from chainlit.security import ChainlitAuth
from chainlit.ws.sidebar import REGISTRY_SLOT
from tests.persistence.conftest import database_url  # noqa: F401 - fixture re-export
from tests.test_runner import (  # noqa: F401 - fixture re-export
    frontend_dir,
    open_session,
    read_until,
)
from tests.test_runner_persistence import (  # noqa: F401 - fixture re-export
    ALICE,
    auth,
    db_url,
    login,
    make_plugin,
    plugin,
    reap_soon,
    reaped,
    seed_user,
    send_and_read_reply,
    wait_for_thread,
    wait_until,
)

pytestmark = pytest.mark.usefixtures("test_config")


def test_a_cold_resume_brings_the_pinned_registry_back(
    plugin: ChainlitPlugin,  # noqa: F811
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
) -> None:
    seed_user(db_url, ALICE)
    resumed: List[List[str]] = []

    async def on_chat_start() -> None:
        await cl.Artifacts.pin_registry_tab()

    async def on_message(msg: cl.Message) -> None:
        await cl.Message(content=f"echo: {msg.content}").send()

    async def on_chat_resume(thread: Any) -> None:
        # Read, never restored: the panel is the engine's by now.
        resumed.append([slot.id for slot in cl.Sidebar.state().slots])

    test_config.code.on_chat_start = on_chat_start
    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            send_and_read_reply(ws, "hello")
            reap_soon(plugin)
        thread_id = handshake[0]["threadId"]
        detail = wait_for_thread(
            db_url,
            thread_id,
            lambda d: "__sidebar" in (d.metadata or {}),
        )
        reaped(plugin, thread_id)

        record = (detail.metadata or {})["__sidebar"]
        assert [slot["id"] for slot in record["slots"]] == [REGISTRY_SLOT]

        with client.websocket_connect("/ws") as ws:
            replay = open_session(ws, threadId=thread_id)
            if not any(f["t"] == "sidebar.state" for f in replay):
                replay += read_until(ws, "sidebar.state")
            wait_until(lambda: len(resumed) == 1)

    # Before the hook: the engine rebuilt the panel from the record alone.
    assert resumed == [[REGISTRY_SLOT]]
    [state] = [f for f in replay if f["t"] == "sidebar.state"]
    [slot] = state["slots"]
    assert slot["id"] == REGISTRY_SLOT
    assert slot.get("elementIds", []) == []
    assert slot["closable"] is False
