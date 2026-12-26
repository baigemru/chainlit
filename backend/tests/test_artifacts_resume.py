"""The tree and its cards across a cold resume, against the real database.

A cold resume is the path nothing in memory survives: the reaper has come
and gone, and everything the client is shown is read back from the rows. So
this is where "the engine restores the tree, the application does not have
to" is either true or not, and where "one card per artifact" has to survive
the session that made the card.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List

import pytest
from litestar.testing import create_test_client

import chainlit as cl
from chainlit.plugin import ChainlitPlugin
from chainlit.security import ChainlitAuth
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
    wait_for_thread,
    wait_until,
)

pytestmark = pytest.mark.usefixtures("test_config")

RUNNING = cl.ArtifactCard(kind_label="Photo search", progress=0.3)
READY = cl.ArtifactCard(
    kind_label="Photo search",
    facts=[cl.ArtifactFact("cards", "20")],
    thumbs=[cl.ArtifactThumb(url="/public/thumbs/phone-1.svg")],
    more=16,
    actions=[cl.Action(name="shortlist", label="Shortlist", payload={"aid": "A1"})],  # type: ignore[list-item]
)


def _send_and_read_echo(ws: Any, text: str, **message: Any) -> List[dict]:
    """Send a message and read up to *its* answer.

    ``on_chat_start`` puts a card in the feed, and that is an assistant step
    too: taking the first one for the reply closes the socket under a run
    still going, and the shortened reaper ends it before its rows are written.
    """
    ws.send_text(
        json.dumps(
            {
                "t": "message.send",
                "message": {
                    "id": str(uuid.uuid4()),
                    "type": "user_message",
                    "output": text,
                    "name": "User",
                    "createdAt": "2026-12-20T00:00:00.000000Z",
                    **message,
                },
            }
        )
    )
    frames = read_until(ws, "step.upsert")
    while frames[-1]["step"].get("output") != f"echo: {text}":
        frames.extend(read_until(ws, "step.upsert"))
    return frames


def _app(test_config: Any, resumed: List[Dict[str, Any]]) -> None:
    """Builds a tree with a card and never restores anything itself."""

    async def on_chat_start() -> None:
        await cl.Artifacts.set_limits(topics=3, searches=6, artifacts=20)
        await cl.Artifacts.upsert_topic("T1", "Phone")
        await cl.Artifacts.upsert(
            "A1", topic="T1", kind="search_photo", title="Phone", card=RUNNING
        )

    async def on_message(msg: cl.Message) -> None:
        if msg.content == "done":
            await cl.Artifacts.upsert(
                "A1",
                topic="T1",
                kind="search_photo",
                title="Phone",
                status="ready",
                summary="20 cards",
                card=READY,
                select=True,
            )
        await cl.Message(content=f"echo: {msg.content}").send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        state = cl.Artifacts.state()
        resumed.append(
            {
                "nodes": [node.id for node in state.artifacts],
                "active": cl.Artifacts.address(),
                "in_session": cl.user_session.get("__artifacts"),
                "metadata": dict(thread.get("metadata", {})),
                "steps": [dict(step) for step in thread.get("steps", [])],
            }
        )

    test_config.code.on_chat_start = on_chat_start
    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume


def test_a_cold_resume_brings_the_tree_and_one_card_back(
    plugin: ChainlitPlugin,  # noqa: F811
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
) -> None:
    seed_user(db_url, ALICE)
    resumed: List[Dict[str, Any]] = []
    _app(test_config, resumed)

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            _send_and_read_echo(ws, "done")
            reap_soon(plugin)
        thread_id = handshake[0]["threadId"]
        detail = wait_for_thread(
            db_url,
            thread_id,
            lambda d: (
                len(d.steps) >= 3
                and "active" in (d.metadata or {}).get("__artifacts", {})
            ),
        )
        reaped(plugin, thread_id)
        # The resumed session must outlive its socket for the reload below.
        plugin.runner.session_timeout = 300.0

        # The row: the whole tree with the card, and the step marked.
        record = (detail.metadata or {})["__artifacts"]
        assert record["active"] == {"topic": "T1", "aid": "A1"}
        assert "rev" not in record
        [node] = record["artifacts"]
        card_step = node["cardStep"]
        assert node["card"]["more"] == 16
        [row] = [step for step in detail.steps if step.id == card_step]
        assert row.metadata == {"__artifact": "A1"}
        assert row.output == "A1 · Photo search · Phone — 20 cards"

        with client.websocket_connect("/ws") as ws:
            replay = open_session(ws, threadId=thread_id)
            wait_until(lambda: len(resumed) == 1)
            # After the resume: another upsert of the same artifact. The
            # node remembered its step, so the feed gets no second card.
            frames = _send_and_read_echo(ws, "done")

        # A reload of the resumed session is a replay of its transcript --
        # built from the rows by the resume -- and the card is a card there
        # too, without its mark.
        with client.websocket_connect("/ws") as ws:
            reload = open_session(ws, threadId=thread_id)
            # The backlog of the socket that went comes first, spinner and
            # all; the replay ends with the tree.
            if not any(f["t"] == "artifacts.state" for f in reload):
                reload += read_until(ws, "artifacts.state")

    # Restored by the engine *before* the hook ran, and the key itself is
    # the thread's: not in ``user_session``, not in the hook's metadata.
    [seen] = resumed
    assert seen["nodes"] == ["A1"]
    assert seen["active"] == cl.ArtifactAddress(topic="T1", aid="A1")
    assert seen["in_session"] is None
    assert "__artifacts" not in seen["metadata"]
    # The card step says what it is in ``artifact``; the mark is gone.
    [hook_step] = [s for s in seen["steps"] if s["id"] == card_step]
    assert hook_step["artifact"] == "A1"
    assert "__artifact" not in hook_step.get("metadata", {})

    order = [f["t"] for f in replay]
    assert order.index("composer.state") < order.index("artifacts.state")
    assert order.index("artifacts.state") < order.index("task.indicator")
    [state] = [f for f in replay if f["t"] == "artifacts.state"]
    assert state["active"] == {"topic": "T1", "aid": "A1"}
    assert state["artifacts"][0]["cardStep"] == card_step
    assert state["limits"]["searches"] == {"used": 1, "max": 6}
    [snapshot] = [f for f in replay if f["t"] == "thread.resume"]
    [snap_step] = [s for s in snapshot["thread"]["steps"] if s["id"] == card_step]
    assert snap_step["artifact"] == "A1"
    assert "__artifact" not in snap_step.get("metadata", {})
    assert "__artifacts" not in snapshot["thread"].get("metadata", {})

    assert not [
        f for f in frames if f["t"] == "step.upsert" and f["step"].get("artifact")
    ]

    [replayed] = [
        f["step"]
        for f in reload
        if f["t"] == "step.upsert" and f["step"]["id"] == card_step
    ]
    assert replayed["artifact"] == "A1"
    assert "__artifact" not in replayed.get("metadata", {})


def test_a_mark_no_node_names_is_not_a_card(
    plugin: ChainlitPlugin,  # noqa: F811
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
) -> None:
    """``message.metadata`` is the browser's to fill, the mark included.

    So a user step stored with ``__artifact`` in its metadata is not a card
    after a resume: the tree decides which steps are cards, and no node names
    this one. The mark is still taken out of what the hook is handed.
    """
    seed_user(db_url, ALICE)
    resumed: List[Dict[str, Any]] = []
    _app(test_config, resumed)
    planted = str(uuid.uuid4())

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            _send_and_read_echo(
                ws, "planted", id=planted, metadata={"__artifact": "A1"}
            )
            reap_soon(plugin)
        thread_id = handshake[0]["threadId"]
        detail = wait_for_thread(
            db_url, thread_id, lambda d: any(s.id == planted for s in d.steps)
        )
        # The premise: the browser's mark is in the row as sent.
        [row] = [s for s in detail.steps if s.id == planted]
        assert (row.metadata or {}).get("__artifact") == "A1"
        reaped(plugin, thread_id)

        with client.websocket_connect("/ws") as ws:
            replay = open_session(ws, threadId=thread_id)
            wait_until(lambda: len(resumed) == 1)

    [snapshot] = [f for f in replay if f["t"] == "thread.resume"]
    [step] = [s for s in snapshot["thread"]["steps"] if s["id"] == planted]
    assert "artifact" not in step
    assert "__artifact" not in step.get("metadata", {})
    [hook_step] = [s for s in resumed[0]["steps"] if s["id"] == planted]
    assert "artifact" not in hook_step
