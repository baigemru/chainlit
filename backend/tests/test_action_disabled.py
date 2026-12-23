"""A button whose work has started is drawn faded and is not pressed twice.

The application disables the clicked button (``disabled=True`` and ``send``
again under the same id); the client replaces it in place, and a click from
a page that has not caught up yet is refused by the engine, not run.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, List

import pytest
from litestar.testing import create_test_client

import chainlit as cl
from chainlit.plugin import ChainlitPlugin
from tests.test_action_first_interaction import click
from tests.test_runner import (  # noqa: F401 - fixture re-export
    frontend_dir,
    open_session,
    read_until,
    ready_of,
)

pytestmark = pytest.mark.usefixtures("test_config")


@pytest.fixture
def plugin(test_config: Any, frontend_dir: Path) -> ChainlitPlugin:  # noqa: F811
    return ChainlitPlugin(test_config, frontend_dir=frontend_dir, auth=None)


async def offer() -> None:
    await cl.Message(
        content="found", actions=[cl.Action(name="go", id="a1", label="Go")]
    ).send()


def test_a_disabled_button_is_redrawn_faded_and_a_second_click_is_refused(
    plugin: ChainlitPlugin, test_config: Any
) -> None:
    ran: List[str] = []

    async def go(action: cl.Action) -> str:
        ran.append(action.id)
        action.disabled = True
        await action.send(action.forId or "")
        return "started"

    test_config.code.on_chat_start = offer
    test_config.code.action_callbacks["go"] = go

    with create_test_client(plugins=[plugin]) as client:
        with client.websocket_connect("/ws") as ws:
            ready = ready_of(open_session(ws))
            drawn = read_until(ws, "action.add")[-1]["action"]
            first = click(client, ready["sessionId"], **drawn)
            faded = read_until(ws, "action.add")[-1]["action"]
            second = click(client, ready["sessionId"], **drawn)

    assert first.json()["response"] == "started"
    assert faded["id"] == "a1"
    assert faded["disabled"] is True
    assert faded["forId"] == drawn["forId"]
    assert second.status_code == 200
    assert second.json().get("response") is None
    assert ran == ["a1"]


def test_an_enabled_button_leaves_the_field_off_the_wire() -> None:
    import msgspec

    from chainlit.protocol.payloads import Action

    wire = msgspec.json.decode(msgspec.json.encode(Action(id="a", name="n")))
    assert "disabled" not in wire
