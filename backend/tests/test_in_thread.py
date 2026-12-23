"""``cl.host.in_thread``: ``cl.*`` code in a thread, from outside any session.

The generalisation of ``deliver_to_thread``: a webhook, a job, a queue
consumer holds a thread id and nothing else. If the person is in the
conversation, the code runs in their session and they see it happen; if not,
it runs in a session built from the database for the length of the block,
and everything it did is in the thread when they come back. The third case
is the dangerous one -- the person coming back *while* the block runs -- and
it is ordered: the resume waits for the block, then reads what it wrote.

Driven through the test client's portal: the application's own loop, which
is where a webhook route would run.
"""

from __future__ import annotations

import json
import threading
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
    message,
    plugin,
    reap_soon,
    reaped,
    seed_user,
    send_and_read_reply,
    wait_for_thread,
    wait_until,
)

pytestmark = pytest.mark.usefixtures("test_config")


def echo(test_config: Any) -> None:
    async def on_message(msg: cl.Message) -> None:
        cl.user_session.set("seen", msg.content)
        await cl.Message(content=f"echo: {msg.content}").send()

    test_config.code.on_message = on_message


def start_thread(
    client: Any,
    plugin: ChainlitPlugin,  # noqa: F811 - a parameter, not the fixture
    auth: ChainlitAuth,  # noqa: F811
) -> str:
    """A thread with one exchange in it, and nobody left in it."""
    login(client, auth, ALICE)
    with client.websocket_connect("/ws") as ws:
        thread_id = open_session(ws)[0]["threadId"]
        send_and_read_reply(ws, "hello")
        reap_soon(plugin)
    reaped(plugin, thread_id)
    return thread_id


def test_with_the_person_there_the_block_runs_in_their_session(
    plugin: ChainlitPlugin,  # noqa: F811 - the imported fixture
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
) -> None:
    seed_user(db_url, ALICE)
    echo(test_config)
    scopes: List[cl.host.ThreadScope] = []

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            send_and_read_reply(ws, "hello")

            async def outside() -> None:
                async with cl.host.in_thread(thread_id) as scope:
                    scopes.append(scope)
                    assert cl.user_session.get("seen") == "hello"
                    await cl.Message(content="from outside").send()

            client.blocking_portal.call(outside)
            frames = read_until(ws, "step.upsert")

    assert [s.live for s in scopes] == [True]
    assert scopes[0].user_identifier == ALICE
    assert frames[-1]["step"]["output"] == "from outside"


def test_with_nobody_there_the_block_writes_the_thread_the_resume_reads(
    plugin: ChainlitPlugin,  # noqa: F811 - the imported fixture
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
) -> None:
    seed_user(db_url, ALICE)
    echo(test_config)
    scopes: List[cl.host.ThreadScope] = []
    resumed: List[Any] = []

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        resumed.append(cl.user_session.get("note"))

    test_config.code.on_chat_resume = on_chat_resume

    with create_test_client(plugins=[plugin]) as client:
        thread_id = start_thread(client, plugin, auth)

        async def outside() -> None:
            async with cl.host.in_thread(thread_id) as scope:
                scopes.append(scope)
                # The stored thread, restored: what the session left is here.
                assert cl.user_session.get("seen") == "hello"
                cl.user_session.set("note", "written while away")
                await cl.Message(content="while you were away").send()
                # What an operation draws: a panel tab and an artifact.
                await cl.Sidebar.set_slot(
                    "cards",
                    [cl.Text(id="panel-cards", name="cards", content="20 cards")],
                )
                await cl.Artifacts.upsert_topic("lamps", "Lamps")
                await cl.Artifacts.upsert(
                    "art-1", topic="lamps", kind="search", title="Search"
                )

        client.blocking_portal.call(outside)
        detail = wait_for_thread(
            db_url,
            thread_id,
            lambda d: (
                any(s.output == "while you were away" for s in d.steps)
                and (d.metadata or {}).get("note") == "written while away"
                and "__sidebar" in (d.metadata or {})
            ),
        )
        with client.websocket_connect("/ws") as ws:
            replay = open_session(ws, threadId=thread_id)

    assert [(s.live, s.user_identifier) for s in scopes] == [(False, ALICE)]
    assert [s.output for s in detail.steps] == [
        "hello",
        "echo: hello",
        "while you were away",
    ]
    [snapshot] = [f for f in replay if f["t"] == "thread.resume"]
    assert [s["output"] for s in snapshot["thread"]["steps"]][
        -1
    ] == "while you were away"
    assert resumed == ["written while away"]
    # The panel's row hangs off no step; its shape and the tree are engine
    # metadata; the resume rebuilt both before on_chat_resume.
    assert [e.for_id for e in detail.elements if e.name == "cards"] == [None]
    assert "cards" in json.dumps(detail.metadata["__sidebar"])
    assert "art-1" in json.dumps(detail.metadata["__artifacts"])
    assert "panel-cards" in json.dumps(
        [f for f in replay if f["t"] == "sidebar.state"]
    ) or "cards" in json.dumps([f for f in replay if f["t"] == "sidebar.state"])
    assert "art-1" in json.dumps([f for f in replay if f["t"] == "artifacts.state"])
    # The detached session is gone with its block: nothing holds the thread.
    assert plugin.runner.registry.entry_of_thread(thread_id) is not None  # the resume's


def test_a_resume_during_the_block_waits_for_it_and_sees_what_it_wrote(
    plugin: ChainlitPlugin,  # noqa: F811 - the imported fixture
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
) -> None:
    seed_user(db_url, ALICE)
    echo(test_config)
    resumed: List[int] = []

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        resumed.append(len(thread["steps"]))

    test_config.code.on_chat_resume = on_chat_resume
    entered = threading.Event()
    leave = threading.Event()

    with create_test_client(plugins=[plugin]) as client:
        thread_id = start_thread(client, plugin, auth)

        async def outside() -> None:
            import asyncio

            async with cl.host.in_thread(thread_id) as scope:
                assert scope.live is False
                await cl.Message(content="written during the resume").send()
                entered.set()
                while not leave.is_set():
                    await asyncio.sleep(0.01)

        block = client.blocking_portal.start_task_soon(outside)
        assert entered.wait(5)
        # The person comes back now; the block lets go a moment later.
        threading.Timer(0.3, leave.set).start()
        with client.websocket_connect("/ws") as ws:
            replay = open_session(ws, threadId=thread_id)
            # The resume waited for the block: it could not have read the
            # thread before the block let go of it.
            assert leave.is_set()
        block.result(5)
    assert resumed == [3]

    [snapshot] = [f for f in replay if f["t"] == "thread.resume"]
    assert [s["output"] for s in snapshot["thread"]["steps"]] == [
        "hello",
        "echo: hello",
        "written during the resume",
    ]


def test_a_thread_that_is_not_there_or_not_theirs_is_refused(
    plugin: ChainlitPlugin,  # noqa: F811 - the imported fixture
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
) -> None:
    seed_user(db_url, ALICE)
    echo(test_config)
    errors: List[type] = []

    with create_test_client(plugins=[plugin]) as client:
        thread_id = start_thread(client, plugin, auth)

        async def outside(tid: str, user: Any) -> None:
            try:
                async with cl.host.in_thread(tid, user_identifier=user):
                    pass
            except Exception as error:
                errors.append(type(error))

        client.blocking_portal.call(
            outside, "00000000-0000-4000-8000-000000000000", None
        )
        client.blocking_portal.call(outside, thread_id, "mallory")
        client.blocking_portal.call(outside, thread_id, ALICE)

    assert errors == [LookupError, PermissionError]


def test_in_the_disconnect_grace_the_block_runs_in_the_kept_session(
    plugin: ChainlitPlugin,  # noqa: F811 - the imported fixture
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
) -> None:
    """The tab closed a moment ago: the kept session owns the thread, the reload gets it."""
    seed_user(db_url, ALICE)
    echo(test_config)
    plugin.runner.session_timeout = 30
    scopes: List[cl.host.ThreadScope] = []

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            send_and_read_reply(ws, "hello")
        kept = plugin.runner.registry.find_thread(thread_id)
        assert kept is not None
        wait_until(lambda: not kept.connected)

        async def outside() -> None:
            async with cl.host.in_thread(thread_id) as scope:
                scopes.append(scope)
                await cl.Message(content="while the tab was closed").send()

        client.blocking_portal.call(outside)
        with client.websocket_connect("/ws") as ws:
            # The client kept its feed (a network blip, not F5): what the
            # block said waited in the kept session's queue and drains now.
            frames = open_session(ws, pageLoad=False, threadId=thread_id)
            frames += read_until(ws, "step.upsert")
        detail = wait_for_thread(
            db_url,
            thread_id,
            lambda d: any(s.output == "while the tab was closed" for s in d.steps),
        )

    assert [s.live for s in scopes] == [True]
    ready = next(f for f in frames if f["t"] == "session.ready")
    assert ready["restored"] is True
    assert "while the tab was closed" in json.dumps(frames)
    assert [s.output for s in detail.steps].count("while the tab was closed") == 1


def test_with_nobody_there_the_application_still_names_the_thread(
    plugin: ChainlitPlugin,  # noqa: F811 - the imported fixture
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
) -> None:
    """A research finishing after the tab was closed: ``cl.name_thread`` in a
    detached scope writes the row (the gate is not opened a second time)."""
    seed_user(db_url, ALICE)
    echo(test_config)

    with create_test_client(plugins=[plugin]) as client:
        thread_id = start_thread(client, plugin, auth)

        async def outside() -> None:
            async with cl.host.in_thread(thread_id):
                await cl.name_thread("USB Wi-Fi adapter")

        client.blocking_portal.call(outside)
        detail = wait_for_thread(
            db_url, thread_id, lambda d: d.name == "USB Wi-Fi adapter"
        )

    assert detail.name == "USB Wi-Fi adapter"
    assert [s.output for s in detail.steps] == ["hello", "echo: hello"]


def test_a_resumed_thread_is_renamed_in_place_and_says_it_was_resumed(
    plugin: ChainlitPlugin,  # noqa: F811 - the imported fixture
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
) -> None:
    seed_user(db_url, ALICE)

    async def on_message(msg: cl.Message) -> None:
        if msg.content == "name it":
            await cl.name_thread("Ceramic mug 350 ml")
        await cl.Message(content=f"echo: {msg.content}").send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        return None

    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume

    with create_test_client(plugins=[plugin]) as client:
        thread_id = start_thread(client, plugin, auth)
        with client.websocket_connect("/ws") as ws:
            replay = open_session(ws, threadId=thread_id)
            frames = send_and_read_reply(ws, "name it")
        detail = wait_for_thread(
            db_url, thread_id, lambda d: d.name == "Ceramic mug 350 ml"
        )

    [opened] = [f for f in replay if f["t"] == "thread.first_interaction"]
    assert opened["resume"] is True
    assert [f["name"] for f in frames if f["t"] == "thread.renamed"] == [
        "Ceramic mug 350 ml"
    ]
    assert not [f for f in frames if f["t"] == "thread.first_interaction"]
    assert detail.name == "Ceramic mug 350 ml"
