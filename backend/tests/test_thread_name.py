"""The thread's name is its subject, and the application may say what it is.

The engine names a fresh thread by its first interaction: the words of the
first message, the files of an ask, the label of a first click. That is a
guess. An application that knows the subject -- the product a search
understood, the item a research is about -- says so with
``cl.name_thread``, and the history follows it at once.

Two guesses used to go wrong. A first message with no words (a photo on its
own) opened the thread under an empty name, and an empty name read as "not
opened yet": the next click opened it again, under that button's label.
"""

from __future__ import annotations

import json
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


def send(ws: Any, text: str, id: str = "m1") -> None:
    ws.send_text(
        json.dumps(
            {
                "t": "message.send",
                "message": {
                    "id": id,
                    "type": "user_message",
                    "output": text,
                    "name": "User",
                    "createdAt": "2026-12-24T00:00:00.000000Z",
                },
            }
        )
    )


def until_output(ws: Any, output: str) -> List[dict]:
    frames = read_until(ws, "step.upsert")
    while not (
        frames[-1]["t"] == "step.upsert" and frames[-1]["step"].get("output") == output
    ):
        frames.extend(read_until(ws, "step.upsert"))
    return frames


def interactions(frames: List[dict]) -> List[str]:
    return [f["interaction"] for f in frames if f["t"] == "thread.first_interaction"]


def renames(frames: List[dict]) -> List[str]:
    return [f["name"] for f in frames if f["t"] == "thread.renamed"]


def test_a_message_with_no_words_still_opens_the_thread(
    plugin: ChainlitPlugin, test_config: Any
) -> None:
    async def on_message(msg: cl.Message) -> None:
        await cl.Message(content="found").send()

    async def analyze(action: cl.Action) -> None:
        await cl.Message(content="clicked").send()

    test_config.code.on_message = on_message
    test_config.code.action_callbacks["analyze"] = analyze

    with create_test_client(plugins=[plugin]) as client:
        with client.websocket_connect("/ws") as ws:
            ready = ready_of(open_session(ws))
            send(ws, "")
            before = until_output(ws, "found")
            click(client, ready["sessionId"], name="analyze", id="b1", label="Analyze")
            after = until_output(ws, "clicked")

    named = interactions(before + after)
    # Opened once, by the message, and under a name the client can act on:
    # an empty one never reaches the history. The button does not rename it.
    assert len(named) == 1
    assert named[0].strip()
    assert "Analyze" not in named


def test_the_application_names_the_thread_by_its_subject(
    plugin: ChainlitPlugin, test_config: Any
) -> None:
    async def on_message(msg: cl.Message) -> None:
        await cl.name_thread("  Wooden rainbow stacker  ")
        await cl.Message(content="found").send()

    test_config.code.on_message = on_message

    with create_test_client(plugins=[plugin]) as client:
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            send(ws, "")
            frames = until_output(ws, "found")

    # Opened under no words, then renamed in place: ``thread.renamed``, not
    # a second ``thread.first_interaction`` -- that one refetches the
    # history and drops the pages the person had loaded.
    assert interactions(frames) == ["…"]
    assert renames(frames) == ["Wooden rainbow stacker"]


def test_naming_from_a_first_click_replaces_the_buttons_label(
    plugin: ChainlitPlugin, test_config: Any
) -> None:
    async def launch(action: cl.Action) -> None:
        await cl.name_thread("USB Wi-Fi adapter")
        await cl.Message(content="started").send()

    async def greet() -> None:
        await cl.Message(content="hello").send()

    test_config.code.on_chat_start = greet
    test_config.code.action_callbacks["launch"] = launch

    with create_test_client(plugins=[plugin]) as client:
        with client.websocket_connect("/ws") as ws:
            ready = ready_of(open_session(ws))
            click(
                client, ready["sessionId"], name="launch", id="a1", label="Best terms"
            )
            frames = until_output(ws, "started")

    assert interactions(frames) == ["Best terms"]
    assert renames(frames) == ["USB Wi-Fi adapter"]


def test_an_empty_name_changes_nothing(
    plugin: ChainlitPlugin, test_config: Any
) -> None:
    async def on_message(msg: cl.Message) -> None:
        await cl.name_thread("   ")
        await cl.Message(content="found").send()

    test_config.code.on_message = on_message

    with create_test_client(plugins=[plugin]) as client:
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            send(ws, "first words")
            frames = until_output(ws, "found")

    assert interactions(frames) == ["first words"]
    assert renames(frames) == []


def test_a_thread_called_resume_is_not_a_resume(
    plugin: ChainlitPlugin, test_config: Any
) -> None:
    async def on_message(msg: cl.Message) -> None:
        await cl.Message(content="found").send()

    test_config.code.on_message = on_message

    with create_test_client(plugins=[plugin]) as client:
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            send(ws, "resume")
            frames = until_output(ws, "found")

    [opened] = [f for f in frames if f["t"] == "thread.first_interaction"]
    assert opened["interaction"] == "resume"
    assert not opened.get("resume")


async def test_a_torn_down_session_says_the_name_was_dropped(
    caplog: Any, monkeypatch: Any
) -> None:
    """Fable 24.12: a background task outliving its session (a new chat, a
    closed detached scope) named the thread into the void without a word,
    and the frame went to nobody. Now it says so and sends nothing."""
    from types import SimpleNamespace

    from chainlit import persist

    sent: List[Any] = []
    gone = SimpleNamespace(
        id="s-gone",
        thread_id="t-1",
        first_interaction="Wooden toys",
        writer=None,
        send=sent.append,
    )
    monkeypatch.setattr(persist, "_has_database", lambda: True)
    with caplog.at_level("WARNING"):
        await persist.name_thread("Wooden rainbow stacker", gone)  # type: ignore[arg-type]
    assert sent == []
    assert "name 'Wooden rainbow stacker' dropped" in caplog.text
