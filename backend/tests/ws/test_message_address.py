"""What the address chip showed is what ``on_message`` reads -- if it names anything.

``message.send`` carries ``address``: the topic and artifact the chip was
showing when the user pressed send. It is the client's claim, and the server
checks it against ``session.artifacts`` on arrival: a claim naming nothing
is delivered as no address at all, with a warning, and the message's own
``metadata`` -- the application's dict -- is left exactly as sent. An answer
to a text question is about the question, and ignores the chip.

The step a browser sends is a user's step and never an artifact's card.
``Step.artifact`` is on the wire struct the client sends, so a frame can
carry one; the engine drops it at the door, or an answer echoed back into
the feed would draw a card the application never made.
"""

from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from litestar.testing import create_test_client

import chainlit as cl
from chainlit.plugin import ChainlitPlugin
from tests.test_runner import (  # noqa: F401 - fixture re-export
    frontend_dir,
    open_session,
    read_until,
)

pytestmark = pytest.mark.usefixtures("test_config")


def user_step(text: str, **extra: Any) -> Dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "type": "user_message",
        "output": text,
        "name": "User",
        "createdAt": "2026-12-20T00:00:00.000000Z",
        **extra,
    }


def send(
    text: str,
    *,
    address: Optional[Dict[str, Any]] = None,
    **step: Any,
) -> str:
    frame: Dict[str, Any] = {"t": "message.send", "message": user_step(text, **step)}
    if address is not None:
        frame["address"] = address
    return json.dumps(frame)


def reply_to(ws: Any) -> List[dict]:
    """Read past the user's own echo up to the assistant's next step."""
    frames = read_until(ws, "step.upsert")
    while frames[-1]["step"].get("type") == "user_message":
        frames.extend(read_until(ws, "step.upsert"))
    return frames


@pytest.fixture
def plugin(test_config: Any, frontend_dir: Path) -> ChainlitPlugin:  # noqa: F811
    return ChainlitPlugin(test_config, frontend_dir=frontend_dir, auth=None)


@pytest.fixture
def seen(test_config: Any) -> List[Any]:
    """Two topics, a search in the first; ``on_message`` records what it read."""
    seen: List[Any] = []

    async def on_chat_start() -> None:
        await cl.Artifacts.upsert_topic("T1", "Phone")
        await cl.Artifacts.upsert_topic("T2", "Cases")
        await cl.Artifacts.upsert("A1", topic="T1", kind="search_photo", title="Phone")

    async def on_message(msg: cl.Message) -> None:
        seen.append((msg.address, msg.metadata))
        await cl.Message(content="ok").send()

    test_config.code.on_chat_start = on_chat_start
    test_config.code.on_message = on_message
    return seen


def test_the_address_the_chip_showed_reaches_on_message(
    plugin: ChainlitPlugin, seen: List[Any]
) -> None:
    with (
        create_test_client(plugins=[plugin]) as client,
        client.websocket_connect("/ws") as ws,
    ):
        open_session(ws)
        ws.send_text(send("cheaper", address={"topic": "T1", "aid": "A1"}))
        reply_to(ws)
        ws.send_text(send("and these", address={"topic": "T2"}))
        reply_to(ws)
        ws.send_text(send("anything"))
        reply_to(ws)

    assert [address for address, _ in seen] == [
        cl.ArtifactAddress(topic="T1", aid="A1"),
        cl.ArtifactAddress(topic="T2"),
        None,
    ]


class _Warnings(logging.Handler):
    """Held on the ``chainlit`` logger itself.

    ``caplog`` listens on the root logger, and the app's start-up configures
    logging under it; a handler on the logger that warns is the one the test
    client cannot take away.
    """

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.messages: List[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


@pytest.fixture
def warnings_of_chainlit() -> Any:
    handler = _Warnings()
    logger = logging.getLogger("chainlit")
    logger.addHandler(handler)
    try:
        yield handler.messages
    finally:
        logger.removeHandler(handler)


def test_an_address_naming_nothing_is_none_and_the_metadata_is_untouched(
    plugin: ChainlitPlugin, seen: List[Any], warnings_of_chainlit: List[str]
) -> None:
    """Whole or nothing: ``A1`` is in T1, so T2/A1 is not "T2" either."""
    metadata = {"location": "https://app.test/chat", "payload": {"intent": "x"}}
    with (
        create_test_client(plugins=[plugin]) as client,
        client.websocket_connect("/ws") as ws,
    ):
        open_session(ws)
        ws.send_text(
            send("gone", address={"topic": "T1", "aid": "A9"}, metadata=metadata)
        )
        reply_to(ws)
        ws.send_text(send("elsewhere", address={"topic": "T2", "aid": "A1"}))
        reply_to(ws)
        ws.send_text(send("nowhere", address={"topic": "T7"}))
        reply_to(ws)

    assert [address for address, _ in seen] == [None, None, None]
    assert seen[0][1] == metadata
    warned = [m for m in warnings_of_chainlit if "does not have" in m]
    assert len(warned) == 3, warnings_of_chainlit


def test_an_answer_to_a_question_ignores_the_address(
    plugin: ChainlitPlugin, test_config: Any
) -> None:
    answers: List[Any] = []
    on_message_calls: List[Any] = []

    async def on_chat_start() -> None:
        await cl.Artifacts.upsert_topic("T1", "Phone")
        answers.append(await cl.AskUserMessage(content="Which one?").send())
        await cl.Message(content="thanks").send()

    async def on_message(msg: cl.Message) -> None:
        on_message_calls.append(msg)

    test_config.code.on_chat_start = on_chat_start
    test_config.code.on_message = on_message

    with (
        create_test_client(plugins=[plugin]) as client,
        client.websocket_connect("/ws") as ws,
    ):
        open_session(ws)
        read_until(ws, "ask.start")
        ws.send_text(send("the black one", address={"topic": "T1"}))
        frames = reply_to(ws)

    assert on_message_calls == []
    [answer] = answers
    assert answer is not None
    assert answer["output"] == "the black one"
    assert "address" not in answer
    assert [f["step"]["output"] for f in frames if f["t"] == "step.upsert"][-1] == (
        "thanks"
    )


@pytest.mark.parametrize("road", ["message.send", "ask.reply"])
def test_a_browser_step_is_never_a_card(
    plugin: ChainlitPlugin, test_config: Any, road: str
) -> None:
    """The answer to a text question is echoed back into the feed as sent.

    Whichever road it took -- typed into the composer while the question was
    open, or as the question's own reply -- that echo is a ``step.upsert`` of
    the browser's step, and before the door dropped ``artifact`` it went out
    with whatever card id the browser had put there.
    """
    answers: List[Any] = []

    async def on_chat_start() -> None:
        answers.append(await cl.AskUserMessage(content="Which one?").send())
        await cl.Message(content="thanks").send()

    test_config.code.on_chat_start = on_chat_start

    with (
        create_test_client(plugins=[plugin]) as client,
        client.websocket_connect("/ws") as ws,
    ):
        open_session(ws)
        ask = read_until(ws, "ask.start")[-1]
        if road == "message.send":
            ws.send_text(send("the black one", artifact="A1"))
        else:
            ws.send_text(
                json.dumps(
                    {
                        "t": "ask.reply",
                        "stepId": ask["spec"]["stepId"],
                        "value": {
                            "kind": "text",
                            "step": user_step("the black one", artifact="A1"),
                        },
                    }
                )
            )
        frames = reply_to(ws)

    echoed = [
        f["step"]
        for f in frames
        if f["t"] == "step.upsert" and f["step"].get("output") == "the black one"
    ]
    assert echoed, [f["t"] for f in frames]
    assert all("artifact" not in step for step in echoed), echoed
    assert "artifact" not in answers[0]
