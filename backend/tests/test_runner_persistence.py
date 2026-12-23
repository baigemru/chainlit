"""The bridge with a database behind it: a socket, the plugin, PostgreSQL.

``tests/test_runner.py`` pins the seam between the socket and
``config.code`` with no persistence at all. These tests put the real
``Persistence`` behind the same plugin and pin what reaches the rows: the
thread that comes into being on the first message, the resume that reads
it back, the profile handoff that links two threads, the blob that goes to
storage, and the state a disconnect writes down.

Everything the test *reads* from the database goes through a throwaway
engine under ``asyncio.run`` -- the application's own engine lives on the
test client's loop and asyncpg connections are bound to the loop they were
opened on.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, TypeVar

import pytest
from litestar.testing import create_test_client
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

import chainlit as cl
from chainlit.persistence import Persistence
from chainlit.persistence.models import SCHEMA_NAME
from chainlit.persistence.records import ThreadDetail
from chainlit.plugin import ChainlitPlugin
from chainlit.security import ChainlitAuth, chainlit_auth
from chainlit.ws.sidebar import row_id
from tests.persistence.conftest import (  # noqa: F401 - fixture re-export
    TABLE_NAMES,
    database_url,
)
from tests.test_runner import (  # noqa: F401 - fixture re-export
    frontend_dir,
    open_session,
    read_until,
)

pytestmark = pytest.mark.usefixtures("test_config")

SECRET = "s" * 32
ALICE = "alice"
BOB = "bob"

T = TypeVar("T")

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# Precomputed rather than derived in the assertion, and copied rather than
# imported from ``tests/controllers/test_element_file.py``: what the two
# files assert about is the same name, but neither owns the other's fixtures.
CYRILLIC_NAME = "Отчёт по товарам.xlsx"
CYRILLIC_QUOTED = "%D0%9E%D1%82%D1%87%D1%91%D1%82%20%D0%BF%D0%BE%20%D1%82%D0%BE%D0%B2%D0%B0%D1%80%D0%B0%D0%BC.xlsx"

# A 1x1 PNG, the smallest blob that is unmistakably an image.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c636000010000050001a5f645400000000049454e44ae426082"
)


def message(text: str, *, id: Optional[str] = None) -> str:
    """``test_runner.message`` with an id the database accepts: a UUID."""
    return json.dumps(
        {
            "t": "message.send",
            "message": {
                "id": id or str(uuid.uuid4()),
                "type": "user_message",
                "output": text,
                "name": "User",
                "createdAt": "2026-08-28T00:00:00.000000Z",
            },
        }
    )


# ----------------------------------------------------------------- database


async def _truncate(url: str) -> None:
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        qualified = ", ".join(f'"{SCHEMA_NAME}".{name}' for name in TABLE_NAMES)
        async with engine.connect() as connection:
            await connection.execute(
                text(f"TRUNCATE {qualified} RESTART IDENTITY CASCADE")
            )
            await connection.commit()
    finally:
        await engine.dispose()


async def _with_db(url: str, fn: Callable[[Persistence], Awaitable[T]]) -> T:
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        return await fn(Persistence.from_engine(engine))
    finally:
        await engine.dispose()


def db(url: str, fn: Callable[[Persistence], Awaitable[T]]) -> T:
    """Run one read or write against the database on a throwaway engine."""
    return asyncio.run(_with_db(url, fn))


def seed_user(url: str, identifier: str) -> str:
    async def save(persistence: Persistence) -> str:
        async with persistence.uow() as unit:
            return (await unit.users.save(identifier)).id

    return db(url, save)


def thread_detail(url: str, thread_id: str) -> Optional[ThreadDetail]:
    async def read(persistence: Persistence) -> Optional[ThreadDetail]:
        async with persistence.uow() as unit:
            return await unit.threads.get_detail(thread_id)

    return db(url, read)


def thread_ids(url: str) -> List[str]:
    async def read(persistence: Persistence) -> List[str]:
        async with persistence.uow() as unit:
            rows = await unit.session.execute(
                text(f'SELECT id FROM "{SCHEMA_NAME}".threads')
            )
            return [str(row[0]) for row in rows]

    return db(url, read)


def wait_for_thread(
    url: str,
    thread_id: str,
    ready: Callable[[ThreadDetail], bool],
    *,
    timeout: float = 5.0,
) -> ThreadDetail:
    """Poll until the thread row satisfies ``ready``; the writer is async."""
    deadline = time.monotonic() + timeout
    detail = thread_detail(url, thread_id)
    while time.monotonic() < deadline:
        if detail is not None and ready(detail):
            return detail
        time.sleep(0.05)
        detail = thread_detail(url, thread_id)
    raise AssertionError(f"thread {thread_id} never became ready: {detail!r}")


def settle(seconds: float = 0.3) -> None:
    """Give the writer a moment to commit whatever it would commit."""
    time.sleep(seconds)


def reap_soon(plugin: ChainlitPlugin) -> None:
    """Shorten the disconnect grace, while the socket is still open.

    The reaper task is created when the socket goes and reads the timeout
    then, so saying this afterwards changes nothing.
    """
    plugin.runner.session_timeout = 0.05


def reaped(plugin: ChainlitPlugin, thread_id: str, *, timeout: float = 5.0) -> None:
    """Wait for the session in this thread to be reaped, and say why.

    A thread somebody is in is *handed over*, not read back from storage:
    the session survives the socket, keeps its ``user_session`` dict and
    re-runs no hooks. So a resume is the cold path, and reaching it in a
    test means waiting the session out -- which is what the 300-second
    reaper does in production, shortened to a blink here.

    Called with the socket already closed, from the test's own thread: the
    reaper runs on the application's loop, which is the only loop its
    writer's connection belongs to.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if plugin.runner.registry.entry_of_thread(thread_id) is None:
            return
        time.sleep(0.02)
    raise AssertionError(f"the session in thread {thread_id} was never reaped")


def wait_until(predicate: Callable[[], bool], *, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition never became true")


# ------------------------------------------------------------------ fixtures


@pytest.fixture
def db_url(database_url: str) -> str:  # noqa: F811 - the imported fixture
    """The migrated database, emptied for this test."""
    asyncio.run(_truncate(database_url))
    return database_url


@pytest.fixture
def auth() -> ChainlitAuth:
    return chainlit_auth(SECRET)


class FakeStorage:
    """A storage client that remembers what it was given."""

    def __init__(self) -> None:
        self.uploads: List[Dict[str, Any]] = []

    async def upload_file(
        self,
        object_key: str,
        data: Any,
        mime: str = "application/octet-stream",
        overwrite: bool = True,
        content_disposition: Optional[str] = None,
    ) -> Dict[str, Any]:
        self.uploads.append(
            {
                "object_key": object_key,
                "data": data,
                "mime": mime,
                "content_disposition": content_disposition,
            }
        )
        return {"url": f"https://bucket.test/{object_key}", "object_key": object_key}

    async def delete_file(self, object_key: str) -> bool:
        return True

    async def get_read_url(self, object_key: str) -> str:
        return f"https://bucket.test/{object_key}"

    async def close(self) -> None:
        return None


@pytest.fixture
def make_plugin(
    test_config: Any,
    frontend_dir: Path,  # noqa: F811 - the imported fixture
    auth: ChainlitAuth,
    db_url: str,
) -> Callable[..., ChainlitPlugin]:
    def build(storage: Any = None) -> ChainlitPlugin:
        return ChainlitPlugin(
            test_config,
            persistence=Persistence.from_url(db_url, storage=storage),
            frontend_dir=frontend_dir,
            auth=auth,
        )

    return build


@pytest.fixture
def plugin(make_plugin: Callable[..., ChainlitPlugin]) -> ChainlitPlugin:
    return make_plugin()


def login(client: Any, auth: ChainlitAuth, identifier: str) -> None:
    client.cookies.set(auth.key, auth.create_token(identifier))


def tags(frames: List[dict]) -> List[str]:
    return [frame["t"] for frame in frames]


def first(frames: List[dict], tag: str) -> dict:
    for frame in frames:
        if frame["t"] == tag:
            return frame
    raise AssertionError(f"no {tag!r} in {tags(frames)}")


def send_and_read_reply(ws: Any, text_: str, **kw: Any) -> List[dict]:
    """Send a message and read up to the assistant's reply."""
    ws.send_text(message(text_, **kw))
    frames = read_until(ws, "step.upsert")
    while frames[-1]["step"].get("type") == "user_message":
        frames.extend(read_until(ws, "step.upsert"))
    return frames


# ------------------------------------------------------- 1. first interaction


def test_the_first_interaction_persists_the_thread(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    seed_user(db_url, ALICE)
    test_config.project.persist_user_env = True

    async def on_message(msg: cl.Message) -> None:
        cl.user_session.set("counter", 7)
        await cl.Message(content=f"echo: {msg.content}").send()

    test_config.code.on_message = on_message

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws, chatProfile="A", userEnv={"KEY": "v"})
            frames = send_and_read_reply(ws, "first words")
        thread_id = handshake[0]["threadId"]
        assert first(frames, "thread.first_interaction")["threadId"] == thread_id

        # The disconnect patch lands after the socket closes; the writer
        # commits on its own schedule.
        detail = wait_for_thread(
            db_url,
            thread_id,
            lambda d: "counter" in (d.metadata or {}) and len(d.steps) == 2,
        )

    assert detail.name == "first words"
    assert detail.user_identifier == ALICE
    assert detail.user_id is not None
    assert sorted(step.type for step in detail.steps) == [
        "assistant_message",
        "user_message",
    ]
    assert {step.output for step in detail.steps} == {
        "first words",
        "echo: first words",
    }
    metadata = detail.metadata or {}
    assert metadata["chat_profile"] == "A"
    assert metadata["client_type"] == "webapp"
    assert metadata["env"] == {"KEY": "v"}
    assert metadata["counter"] == 7


def test_the_thread_row_is_readable_when_the_client_hears_of_it(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    """The client answers ``thread.first_interaction`` by fetching its thread
    list: the row must already be there, named and attributed, or the new
    thread stays out of the history until a reload."""
    seed_user(db_url, ALICE)

    async def on_message(msg: cl.Message) -> None:
        await cl.Message(content="ok").send()

    test_config.code.on_message = on_message

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            ws.send_text(message("first words"))
            read_until(ws, "thread.first_interaction")
            detail = thread_detail(db_url, handshake[0]["threadId"])

    assert detail is not None
    assert detail.name == "first words"
    assert detail.user_identifier == ALICE


def test_the_application_renames_the_thread_row(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    """``cl.name_thread`` after the first interaction writes the row before
    telling the client, which answers by fetching its history."""
    seed_user(db_url, ALICE)

    async def on_message(msg: cl.Message) -> None:
        await cl.name_thread("Spoons and forks, 24 pcs")
        await cl.Message(content="ok").send()

    test_config.code.on_message = on_message

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            ws.send_text(message(""))
            read_until(ws, "thread.first_interaction")
            renamed = read_until(ws, "thread.first_interaction")
            detail = thread_detail(db_url, handshake[0]["threadId"])

    assert renamed[-1]["interaction"] == "Spoons and forks, 24 pcs"
    assert detail is not None
    assert detail.name == "Spoons and forks, 24 pcs"


def test_the_persons_own_name_is_never_overwritten(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    """A rename from the history (``PUT /project/thread``) is the person's
    word on the subject; the application's ``cl.name_thread`` after it --
    a research that finished, say -- leaves it where it is."""
    seed_user(db_url, ALICE)

    async def on_message(msg: cl.Message) -> None:
        await cl.name_thread(f"app: {msg.content}")
        await cl.Message(content="ok").send()

    test_config.code.on_message = on_message

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            thread_id = handshake[0]["threadId"]
            send_and_read_reply(ws, "first")
            renamed = client.put(
                "/project/thread", json={"threadId": thread_id, "name": "My cups"}
            )
            assert renamed.status_code == 200
            send_and_read_reply(ws, "second")
            detail = thread_detail(db_url, thread_id)

    assert detail is not None
    assert detail.name == "My cups"


# --------------------------------------------------------------- 1a. device


def test_the_device_reaches_the_session_and_the_thread(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    """The one thing ``device`` is for: a funnel event can name the screen."""
    seed_user(db_url, ALICE)
    seen: List[Any] = []

    async def on_message(msg: cl.Message) -> None:
        seen.append(cl.user_session.get("device"))
        await cl.Message(content="ok").send()

    test_config.code.on_message = on_message

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws, device="mobile")
            send_and_read_reply(ws, "from a phone")
        thread_id = handshake[0]["threadId"]
        detail = wait_for_thread(db_url, thread_id, lambda d: len(d.steps) == 2)

    assert seen == ["mobile"]
    assert (detail.metadata or {})["device"] == "mobile"


def test_a_hello_without_a_device_leaves_no_device_and_still_resumes(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    """The field is optional, and a thread stored without it resumes."""
    seed_user(db_url, ALICE)
    seen: List[Any] = []

    async def on_message(msg: cl.Message) -> None:
        seen.append(("message", cl.user_session.get("device")))
        await cl.Message(content="ok").send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        seen.append(("resume", cl.user_session.get("device")))

    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            send_and_read_reply(ws, "from something")
            reap_soon(plugin)
        thread_id = handshake[0]["threadId"]
        stored = wait_for_thread(db_url, thread_id, lambda d: len(d.steps) == 2)
        reaped(plugin, thread_id)

        with client.websocket_connect("/ws") as ws:
            replay = open_session(ws, threadId=thread_id)
            wait_until(lambda: len(seen) == 2)

    assert seen == [("message", None), ("resume", None)]
    # Absent or null, never the string "None": the funnel has nothing to
    # report for this client, and a reader must be able to tell.
    assert (stored.metadata or {}).get("device") is None
    assert first(replay, "thread.resume")["thread"]["id"] == thread_id


# ------------------------------------------------------------------ 2. resume


def test_a_resume_replays_the_thread_then_runs_the_hooks_in_order(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    seed_user(db_url, ALICE)
    hooks: List[tuple] = []

    async def on_message(msg: cl.Message) -> None:
        cl.user_session.set("counter", 7)
        await cl.Message(content=f"echo: {msg.content}").send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        hooks.append(("resume", thread["id"], cl.user_session.get("counter")))
        await cl.Message(content="welcome back").send()

    async def on_thread_ready(thread: Dict[str, Any]) -> None:
        hooks.append(("ready", thread["id"], cl.user_session.get("counter")))

    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume
    test_config.code.on_thread_ready = on_thread_ready

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            send_and_read_reply(ws, "first words")
            reap_soon(plugin)
        thread_id = handshake[0]["threadId"]
        wait_for_thread(db_url, thread_id, lambda d: "counter" in (d.metadata or {}))
        reaped(plugin, thread_id)

        with client.websocket_connect("/ws") as ws:
            replay = open_session(ws, threadId=thread_id)
            greeting = read_until(ws, "step.upsert")
            wait_until(lambda: len(hooks) == 2)
            send_and_read_reply(ws, "second words")
        # Two from the first session, the greeting, and two more.
        detail = wait_for_thread(db_url, thread_id, lambda d: len(d.steps) == 5)

    assert replay[0]["t"] == "session.ready"
    assert replay[0]["threadId"] == thread_id
    # A new session on the same conversation: the handle is minted per
    # session and the thread is what carries across.
    assert replay[0]["sessionId"] != handshake[0]["sessionId"]
    assert first(replay, "thread.first_interaction")["interaction"] == "resume"
    # The stored thread arrives as one snapshot inside the handshake, before
    # the hooks have said a word -- a resume replaces the client's feed.
    [snapshot] = [f for f in replay if f["t"] == "thread.resume"]
    assert snapshot["thread"]["id"] == thread_id
    replayed = [step["output"] for step in snapshot["thread"]["steps"]]
    assert replayed == ["first words", "echo: first words"]
    assert not [f for f in replay if f["t"] == "step.upsert"]
    assert greeting[-1]["step"]["output"] == "welcome back"

    assert hooks == [("resume", thread_id, 7), ("ready", thread_id, 7)]

    # The resumed session writes into the same thread, not a new one.
    assert thread_ids(db_url) == [thread_id]
    assert [s.output for s in detail.steps] == [
        "first words",
        "echo: first words",
        "welcome back",
        "second words",
        "echo: second words",
    ]


# ---------------------------------------------------- 3. foreign thread resume


def test_another_users_thread_is_a_fresh_chat_too(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    """Bob asks for Alice's thread: a new chat, and not a word about hers.

    Nothing of Alice's is replayed -- that was always true -- and nothing is
    *said* either. An ``error`` naming the thread as missing or forbidden is
    an answer to "does this id exist", which is the one question Bob must
    not be able to ask; and either answer is the same answer, so the silence
    has to be unconditional. What he gets is what any new chat gets: a
    thread of his own in ``session.ready``, and his greeting on top of it.
    """
    seed_user(db_url, ALICE)
    seed_user(db_url, BOB)
    hooks: List[str] = []

    async def on_chat_start() -> None:
        await cl.Message(content="hello").send()

    async def on_message(msg: cl.Message) -> None:
        await cl.Message(content=f"echo: {msg.content}").send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        hooks.append("resume")

    async def on_thread_ready(thread: Dict[str, Any]) -> None:
        hooks.append("ready")

    test_config.code.on_chat_start = on_chat_start
    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume
    test_config.code.on_thread_ready = on_thread_ready

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            send_and_read_reply(ws, "alice's secret")
        thread_id = handshake[0]["threadId"]
        wait_for_thread(db_url, thread_id, lambda d: len(d.steps) == 3)

        login(client, auth, BOB)
        with client.websocket_connect("/ws") as ws:
            foreign = open_session(ws, sessionId="s-bob", threadId=thread_id)
            # Bob's greeting. Whatever ``on_ready`` had to say about the
            # thread he asked for was said before this frame was launched,
            # so its absence below is an absence.
            foreign += read_until(ws, "step.upsert")
            settle()

    assert hooks == []
    assert foreign[0]["threadId"] != thread_id, foreign[0]
    assert [f for f in foreign if f["t"] == "error"] == [], tags(foreign)
    assert "thread.first_interaction" not in tags(foreign)
    outputs = [f["step"].get("output") for f in foreign if f["t"] == "step.upsert"]
    assert outputs == ["hello"], outputs

    # Alice's conversation is where she left it.
    alice = thread_detail(db_url, thread_id)
    assert alice is not None
    assert len(alice.steps) == 3, [step.output for step in alice.steps]


def test_a_foreign_thread_is_not_written_into_by_another_user(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    seed_user(db_url, ALICE)
    seed_user(db_url, BOB)

    async def on_message(msg: cl.Message) -> None:
        await cl.Message(content=f"echo: {msg.content}").send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        pass

    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            send_and_read_reply(ws, "alice's secret")
        thread_id = handshake[0]["threadId"]
        wait_for_thread(db_url, thread_id, lambda d: len(d.steps) == 2)

        login(client, auth, BOB)
        with client.websocket_connect("/ws") as ws:
            foreign = open_session(ws, sessionId="s-bob", threadId=thread_id)
            frames = send_and_read_reply(ws, "bob was here")
        bob_thread = first(frames, "thread.first_interaction")["threadId"]
        # Bob got a thread of his own ...
        assert foreign[0]["threadId"] != thread_id
        assert bob_thread != thread_id
        wait_for_thread(db_url, bob_thread, lambda d: len(d.steps) == 2)
        settle()

    # ... and Alice's is untouched.
    alice = thread_detail(db_url, thread_id)
    assert alice is not None
    assert alice.name == "alice's secret"
    assert alice.user_identifier == ALICE
    assert {s.output for s in alice.steps} == {"alice's secret", "echo: alice's secret"}


# --------------------------------------------------------- 4. profile handoff


def _handoff_app(test_config: Any, starts: List[Any], *, switch_on: str) -> None:
    """Profile A hands over to B, from ``on_chat_start`` or ``on_message``."""

    async def switch() -> None:
        await cl.context.emitter.set_chat_profile("B", transit_message={"k": 1})

    async def on_chat_start() -> None:
        session = cl.context.session
        # Profile A reads its state directly: ``cl.user_session.get`` has a
        # persistence bug of its own (pinned by
        # ``test_user_session_get_after_a_message_still_persists_the_thread``)
        # that would stop A's thread from being named, and this test is
        # about the handoff. The successor reads through the public API.
        transit = (
            cl.user_session.get("transit_message")
            if session.chat_profile == "B"
            else session.state.get("transit_message")
        )
        starts.append((session.id, session.chat_profile, transit))
        if session.chat_profile == "A" and switch_on == "start":
            await switch()

    async def on_message(msg: cl.Message) -> None:
        if cl.context.session.chat_profile == "A" and switch_on == "message":
            await switch()
            return
        await cl.Message(content=f"echo: {msg.content}").send()

    test_config.code.on_chat_start = on_chat_start
    test_config.code.on_message = on_message


def test_a_handoff_before_any_interaction_opens_an_orphan_thread(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    seed_user(db_url, ALICE)
    starts: List[Any] = []
    _handoff_app(test_config, starts, switch_on="start")

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws, chatProfile="A")
            handoff = read_until(ws, "session.handoff")[-1]
            reap_soon(plugin)
        next_id = handoff["nextThreadId"]
        assert next_id
        assert next_id != handshake[0]["threadId"]
        assert handoff["hasTransitMessage"] is True
        assert handoff["chatProfile"] == "B"

        with client.websocket_connect("/ws") as ws:
            successor = open_session(ws, threadId=next_id, chatProfile="B")
            wait_until(lambda: len(starts) == 2)
        new_thread = successor[0]["threadId"]
        assert new_thread == next_id
        detail = wait_for_thread(db_url, new_thread, lambda d: d.name is not None)
        # The record is consumed, so the next arrival into that thread is an
        # ordinary one -- and it has to be a *new* session, or the live one
        # would simply be handed back and no start hook would run at all.
        reaped(plugin, new_thread)

        with client.websocket_connect("/ws") as ws:
            third = open_session(ws, threadId=next_id, chatProfile="B")
            wait_until(lambda: len(starts) == 3)

    assert starts[0][1:] == ("A", None)
    assert starts[1][1:] == ("B", {"k": 1})
    assert starts[2][1:] == ("B", None)
    assert "thread.first_interaction" not in tags(third)
    assert "thread.parent" not in tags(successor)

    interaction = first(successor, "thread.first_interaction")
    assert interaction["interaction"] == "B"
    assert interaction["threadId"] == new_thread
    assert detail.name == "B"
    assert detail.user_identifier == ALICE
    # The first session never interacted, so there is no parent to link.
    assert detail.parent_thread_id is None
    assert "transit_message" not in (detail.metadata or {})
    assert thread_ids(db_url) == [new_thread]


def test_a_handoff_after_an_interaction_links_the_successor_to_its_parent(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    seed_user(db_url, ALICE)
    starts: List[Any] = []
    _handoff_app(test_config, starts, switch_on="message")

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws, chatProfile="A")
            ws.send_text(message("switch me"))
            handoff = read_until(ws, "session.handoff")[-1]
        parent = handshake[0]["threadId"]
        next_id = handoff["nextThreadId"]
        wait_for_thread(db_url, parent, lambda d: d.name == "switch me")

        with client.websocket_connect("/ws") as ws:
            successor = open_session(ws, threadId=next_id, chatProfile="B")
            wait_until(lambda: len(starts) == 2)
            send_and_read_reply(ws, "in B")
        new_thread = successor[0]["threadId"]
        detail = wait_for_thread(db_url, new_thread, lambda d: len(d.steps) == 2)

    assert new_thread == next_id != parent
    assert starts[1][1:] == ("B", {"k": 1})
    assert first(successor, "thread.parent")["parentThreadId"] == parent
    assert first(successor, "thread.first_interaction")["interaction"] == "B"
    assert detail.parent_thread_id == parent
    assert detail.name == "B"
    assert "transit_message" not in (detail.metadata or {})
    assert sorted(thread_ids(db_url)) == sorted([parent, new_thread])


# ------------------------------------------------------------- 5. blob upload


def _image_app(test_config: Any, png: Path) -> None:
    async def on_message(msg: cl.Message) -> None:
        image = cl.Image(path=str(png), name="pic", display="inline")
        await cl.Message(content="here", elements=[image]).send()

    test_config.code.on_message = on_message


def test_an_element_blob_goes_to_storage_and_the_row_points_at_it(
    make_plugin: Callable[..., ChainlitPlugin],
    test_config: Any,
    auth: ChainlitAuth,
    db_url: str,
    tmp_path: Path,
) -> None:
    seed_user(db_url, ALICE)
    png = tmp_path / "pic.png"
    png.write_bytes(PNG)
    storage = FakeStorage()
    plugin = make_plugin(storage=storage)
    _image_app(test_config, png)

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            frames = send_and_read_reply(ws, "show me")
            frames.extend(read_until(ws, "element.upsert"))
        thread_id = handshake[0]["threadId"]
        detail = wait_for_thread(db_url, thread_id, lambda d: len(d.elements) == 1)

    element = first(frames, "element.upsert")["element"]
    row = detail.elements[0]
    assert len(storage.uploads) == 1
    assert storage.uploads[0]["data"] == PNG
    assert storage.uploads[0]["mime"] == "image/png"
    assert storage.uploads[0]["object_key"] == f"{ALICE}/{row.id}/pic"
    # What the bucket is told the object is for. An image is drawn where it
    # is, so a presigned url must not hand the browser a download.
    assert storage.uploads[0]["content_disposition"] == 'inline; filename="pic"'
    assert row.name == "pic"
    assert row.object_key == f"{ALICE}/{row.id}/pic"
    # The reader substitutes the app's own element route for any row with a
    # blob -- the storage url lands in the column (asserted at the column
    # level in test_writer.py) but never reaches the UI again.
    assert row.url == f"/project/thread/{thread_id}/element/{row.id}/file"
    assert row.thread_id == thread_id
    # The frame goes out before the upload: it carries the session's spool
    # key, never the storage URL.
    assert element["id"] == row.id
    assert element["chainlitKey"] == row.chainlit_key
    assert element.get("url") is None


def test_a_download_carries_its_name_to_the_bucket(
    make_plugin: Callable[..., ChainlitPlugin],
    test_config: Any,
    auth: ChainlitAuth,
    db_url: str,
    tmp_path: Path,
) -> None:
    """The consumer's spreadsheets are named in Cyrillic, and a header is latin-1.

    The encoded form is written out rather than derived: a test that quotes
    the name the way the code does passes whatever the code does.
    """
    seed_user(db_url, ALICE)
    report = tmp_path / "report.xlsx"
    report.write_bytes(b"PK\x03\x04 a spreadsheet")
    storage = FakeStorage()
    plugin = make_plugin(storage=storage)

    async def on_message(msg: cl.Message) -> None:
        attachment = cl.File(path=str(report), name=CYRILLIC_NAME, mime=XLSX_MIME)
        await cl.Message(content="here", elements=[attachment]).send()

    test_config.code.on_message = on_message

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            send_and_read_reply(ws, "the numbers")
            read_until(ws, "element.upsert")
        thread_id = handshake[0]["threadId"]
        wait_for_thread(db_url, thread_id, lambda d: len(d.elements) == 1)

    assert len(storage.uploads) == 1
    assert storage.uploads[0]["mime"] == XLSX_MIME
    assert storage.uploads[0]["content_disposition"] == (
        f"attachment; filename*=utf-8''{CYRILLIC_QUOTED}"
    )


def test_without_storage_the_row_has_no_url_and_the_spool_serves_the_key(
    plugin: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,
    db_url: str,
    tmp_path: Path,
) -> None:
    seed_user(db_url, ALICE)
    png = tmp_path / "pic.png"
    png.write_bytes(PNG)
    _image_app(test_config, png)

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            frames = send_and_read_reply(ws, "show me")
            frames.extend(read_until(ws, "element.upsert"))
            thread_id = handshake[0]["threadId"]
            detail = wait_for_thread(db_url, thread_id, lambda d: len(d.elements) == 1)
            element = first(frames, "element.upsert")["element"]
            served = client.get(
                f"/project/file/{element['chainlitKey']}",
                params={"session_id": handshake[0]["sessionId"]},
            )

    row = detail.elements[0]
    assert row.url is None
    assert row.object_key is None
    assert row.chainlit_key == element["chainlitKey"]
    assert element["chainlitKey"]
    assert served.status_code == 200
    assert served.content == PNG


# ------------------------------------------- 1b. user_session.get and the row


def test_user_session_get_after_a_message_still_persists_the_thread(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    seed_user(db_url, ALICE)

    async def on_chat_start() -> None:
        # Reading anything is enough: ``get`` writes ``user`` into the state.
        cl.user_session.get("chat_profile")

    async def on_message(msg: cl.Message) -> None:
        cl.user_session.set("counter", 7)
        await cl.Message(content=f"echo: {msg.content}").send()

    test_config.code.on_chat_start = on_chat_start
    test_config.code.on_message = on_message

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws, chatProfile="A")
            send_and_read_reply(ws, "first words")
        thread_id = handshake[0]["threadId"]
        detail = wait_for_thread(
            db_url,
            thread_id,
            lambda d: d.name is not None and "counter" in (d.metadata or {}),
        )

    assert detail.name == "first words"
    assert detail.user_identifier == ALICE
    assert (detail.metadata or {})["counter"] == 7


# ------------------------------------------------- 6. disconnect and reconnect


def test_a_disconnect_persists_state_and_a_reconnect_keeps_the_writer(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    seed_user(db_url, ALICE)
    plugin.runner.session_timeout = 5

    async def on_message(msg: cl.Message) -> None:
        cl.user_session.set("last", msg.content)
        await cl.Message(content=f"echo: {msg.content}").send()

    test_config.code.on_message = on_message

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            send_and_read_reply(ws, "one")
        thread_id = handshake[0]["threadId"]
        entry = plugin.runner.registry.entry_of_thread(thread_id)
        assert entry is not None
        writer = entry.session.writer  # type: ignore[attr-defined]
        assert writer is not None

        wait_for_thread(
            db_url, thread_id, lambda d: (d.metadata or {}).get("last") == "one"
        )

        with client.websocket_connect("/ws") as ws:
            frames = open_session(ws, pageLoad=False, threadId=thread_id)
            assert first(frames, "session.ready")["restored"] is True
            assert frames[0]["threadId"] == thread_id
            entry = plugin.runner.registry.entry_of_thread(thread_id)
            assert entry is not None
            assert entry.session.writer is writer  # type: ignore[attr-defined]
            send_and_read_reply(ws, "two")
        detail = wait_for_thread(
            db_url, thread_id, lambda d: (d.metadata or {}).get("last") == "two"
        )

    assert thread_ids(db_url) == [thread_id]
    assert {s.output for s in detail.steps} == {"one", "echo: one", "two", "echo: two"}


def test_an_offer_after_a_resume_leaves_the_composer_open(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    """on_thread_ready parks on a question for hours; the user must still type.

    The spinner locks the composer, and it is derived from the session's
    tasks. A resume runs on_chat_resume in one task and on_thread_ready in
    another; when the first ends it resyncs the spinner -- and the second,
    waiting on an offer, is alive. Alive is not busy: a task waiting on the
    user must leave the spinner dark, or every resumed chat is locked for
    as long as the offer stands.
    """
    seed_user(db_url, ALICE)

    async def on_message(msg: cl.Message) -> None:
        await cl.Message(content=f"echo: {msg.content}").send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        pass

    async def on_thread_ready(thread: Dict[str, Any]) -> None:
        await cl.AskActionMessage(
            content="continue?",
            actions=[cl.Action(name="yes", payload={})],
            timeout=3600,
        ).send()

    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume
    test_config.code.on_thread_ready = on_thread_ready

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            send_and_read_reply(ws, "first words")
            reap_soon(plugin)
        thread_id = handshake[0]["threadId"]
        wait_for_thread(db_url, thread_id, lambda d: len(d.steps) == 2)
        reaped(plugin, thread_id)

        with client.websocket_connect("/ws") as ws:
            open_session(ws, threadId=thread_id)
            read_until(ws, "ask.start")
            after: List[dict] = []
            for _ in range(6):
                try:
                    after.append(json.loads(ws.receive_text(timeout=0.4)))
                except Exception:
                    break

    spinner = [f["running"] for f in after if f["t"] == "task.indicator"]
    assert True not in spinner, after


def test_a_reconnect_of_a_resumed_session_does_not_start_the_chat_again(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    """A resumed session reconnecting is still the resumed session.

    The client rebuilds its transport when the resume tells it the thread's
    profile, and the new socket arrives as ``kept``. The resume branch does
    not run again -- correctly -- but the chat had never been marked as
    started, so ``on_ready`` ran ``on_chat_start`` over the restored
    conversation and a fresh wizard appeared under it.
    """
    seed_user(db_url, ALICE)
    started = 0

    async def on_chat_start() -> None:
        nonlocal started
        started += 1

    async def on_message(msg: cl.Message) -> None:
        await cl.Message(content=f"echo: {msg.content}").send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        pass

    test_config.code.on_chat_start = on_chat_start
    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            send_and_read_reply(ws, "first words")
            reap_soon(plugin)
        thread_id = handshake[0]["threadId"]
        wait_for_thread(db_url, thread_id, lambda d: len(d.steps) == 2)
        reaped(plugin, thread_id)
        assert started == 1

        with client.websocket_connect("/ws") as ws:
            frames = open_session(ws, threadId=thread_id)
            assert not first(frames, "session.ready").get("restored")
            assert "thread.resume" in [f["t"] for f in frames]
        with client.websocket_connect("/ws") as ws:
            frames = open_session(ws, pageLoad=False, threadId=thread_id)
            assert first(frames, "session.ready")["restored"] is True
            time.sleep(0.3)

    assert started == 1


def test_opening_an_unknown_thread_starts_a_fresh_chat_silently(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    """An address can outlive its thread. That is a new chat, not an error.

    A bookmark, a shared link, a row somebody deleted: the client asks for
    whatever its address bar holds, and the server may have nothing under
    it. Answering ``thread_not_found`` left the client on a loader waiting
    for a thread that would never become current, while the session went on
    holding the very id it had been told was missing -- so the first message
    of the "new" chat was filed under a thread the user never opened. The
    honest answer is the one ``session.ready`` already carries: a different
    thread id, which is the client's cue to change its address.
    """
    seed_user(db_url, ALICE)
    requested = str(uuid.uuid4())
    started: List[Optional[str]] = []

    async def on_chat_start() -> None:
        started.append(cl.context.session.thread_id)
        await cl.Message(content="hello").send()

    async def on_message(msg: cl.Message) -> None:
        await cl.Message(content=f"echo: {msg.content}").send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        pass

    test_config.code.on_chat_start = on_chat_start
    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            frames = open_session(ws, threadId=requested)
            ready = frames[0]
            assert ready["t"] == "session.ready"
            assert ready["threadId"] != requested, ready
            # The greeting, then a turn of the new chat. Anything reported
            # about the missing thread would be in here: it went out from
            # ``on_ready``, ahead of the very hook that greets.
            frames += read_until(ws, "step.upsert")
            frames += send_and_read_reply(ws, "first words")
        assert started == [ready["threadId"]]
        assert [f for f in frames if f["t"] == "error"] == [], tags(frames)
        assert (
            first(frames, "thread.first_interaction")["threadId"] == ready["threadId"]
        )
        wait_for_thread(db_url, ready["threadId"], lambda d: len(d.steps) == 3)

    # And nothing was written under the id the client asked for.
    assert thread_detail(db_url, requested) is None


def test_a_fresh_session_is_not_told_its_own_thread_is_missing(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    """A hello with no thread asks for nothing, and is refused nothing.

    The session is minted with a thread id of its own, which is not in the
    database yet and never will be until the first interaction. Looking that
    id up and reporting it missing sent ``thread_not_found`` at the start of
    every new chat -- and a client that keeps the last error around acted on
    it the next time the user opened a thread from the history.
    """
    seed_user(db_url, ALICE)

    async def on_message(msg: cl.Message) -> None:
        pass

    async def on_chat_start() -> None:
        await cl.Message(content="hello").send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        pass

    test_config.code.on_message = on_message
    test_config.code.on_chat_start = on_chat_start
    test_config.code.on_chat_resume = on_chat_resume

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            frames = open_session(ws)
            frames += read_until(ws, "step.upsert")

    assert frames[0]["t"] == "session.ready"
    assert [f for f in frames if f["t"] == "error"] == []


# ------------------------------------------------ 9. the panel across a resume


CARDS_SLOT_ID = "cards-composer"  # the application's name; the engine mints the row id
LOADER_SLOT_ID = str(uuid.uuid5(uuid.NAMESPACE_URL, "chainlit.test/loader"))


def _panel_app(test_config: Any, resumed: List[Dict[str, Any]]) -> None:
    """An application that fills the panel and never restores it itself.

    The point of the release: the recipe the consumer kept in
    ``user_session`` and replayed in ``on_chat_resume`` is gone, and the
    panel still comes back.
    """

    async def on_chat_start() -> None:
        await cl.Sidebar.set_slot(
            "cards",
            [cl.CustomElement(name="Cards", props={"n": 1}, id=CARDS_SLOT_ID)],
            title="Shortlist",
        )

    async def on_message(msg: cl.Message) -> None:
        await cl.Message(content=f"echo: {msg.content}").send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        resumed.append(
            {
                "elements": list(thread.get("elements", [])),
                "metadata": dict(thread.get("metadata", {})),
                "sidebar_in_session": cl.user_session.get("__sidebar"),
                "slots": [slot.id for slot in cl.Sidebar.state().slots],
            }
        )

    test_config.code.on_chat_start = on_chat_start
    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume


def test_a_cold_resume_rebuilds_the_panel_from_the_rows_it_wrote(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    """The panel survives the last tab closing, with no help from the app.

    Four things at once, and each of them was a bug on the way here: the
    slot's element is a row with no step; the thread remembers which tab it
    was in; the resume hands it back through the same replay a reload uses;
    and the rows do *not* also arrive inside ``thread.resume``, which is
    what would send a fifty-card panel down the wire twice.
    """
    seed_user(db_url, ALICE)
    resumed: List[Dict[str, Any]] = []
    _panel_app(test_config, resumed)

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            send_and_read_reply(ws, "first words")
            reap_soon(plugin)
        thread_id = handshake[0]["threadId"]
        detail = wait_for_thread(
            db_url, thread_id, lambda d: len(d.elements) == 1 and len(d.steps) == 2
        )
        reaped(plugin, thread_id)

        # The row: no step, so no ``forId`` -- that is what the resume
        # recognises a panel element by.
        [row] = detail.elements
        cards_row_id = row_id(thread_id, CARDS_SLOT_ID)
        assert row.id == cards_row_id
        assert row.for_id is None
        assert row.props == {"n": 1}
        # And the thread remembers the tab, by id only.
        stored = (detail.metadata or {})["__sidebar"]
        assert [slot["id"] for slot in stored["slots"]] == ["cards"]
        assert stored["slots"][0]["elementIds"] == [cards_row_id]
        assert "rev" not in stored

        with client.websocket_connect("/ws") as ws:
            replay = open_session(ws, threadId=thread_id)
            wait_until(lambda: len(resumed) == 1)

    order = [f["t"] for f in replay]
    # The panel is the last piece of screen, after the conversation and
    # before the spinner.
    assert order.index("thread.resume") < order.index("element.upsert")
    assert order.index("element.upsert") < order.index("sidebar.state")
    assert order.index("sidebar.state") < order.index("task.indicator")

    upserted = [f["element"]["id"] for f in replay if f["t"] == "element.upsert"]
    assert upserted == [cards_row_id]
    [state] = [f for f in replay if f["t"] == "sidebar.state"]
    assert [slot["id"] for slot in state["slots"]] == ["cards"]
    assert state["slots"][0]["elementIds"] == [cards_row_id]
    assert state["slots"][0]["title"] == "Shortlist"
    assert state["visible"] is True

    # Once, not twice: the panel's rows are taken out of the snapshot before
    # it is built, or a fifty-card composer goes down the wire again inside
    # ``thread.resume`` and then again as the upserts above.
    [snapshot] = [f for f in replay if f["t"] == "thread.resume"]
    assert snapshot["thread"].get("elements", []) == []

    # And the same for what the hook is handed -- plus the key itself, which
    # is the thread's and never the application's: not in ``user_session``,
    # not in the hook's dict, not in the snapshot.
    assert resumed[0]["elements"] == []
    assert resumed[0]["sidebar_in_session"] is None
    assert "__sidebar" not in resumed[0]["metadata"]
    assert "__sidebar" not in snapshot["thread"].get("metadata", {})
    assert resumed[0]["slots"] == ["cards"]


def test_a_slot_the_user_closed_does_not_come_back(
    plugin: ChainlitPlugin, test_config: Any, auth: ChainlitAuth, db_url: str
) -> None:
    """Their move is written down, and the row goes with the tab.

    The other half of "the panel survives": a panel that survived a close
    would be a panel the user cannot get rid of.
    """
    seed_user(db_url, ALICE)
    resumed: List[Dict[str, Any]] = []
    _panel_app(test_config, resumed)

    with create_test_client(plugins=[plugin]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            handshake = open_session(ws)
            send_and_read_reply(ws, "first words")
            thread_id = handshake[0]["threadId"]
            wait_for_thread(db_url, thread_id, lambda d: len(d.elements) == 1)
            ws.send_text(
                json.dumps(
                    {"t": "sidebar.user", "op": "close", "slot": "cards", "rev": 1}
                )
            )
            read_until(ws, "sidebar.state")
            reap_soon(plugin)
        detail = wait_for_thread(db_url, thread_id, lambda d: not d.elements)
        reaped(plugin, thread_id)

        assert (detail.metadata or {})["__sidebar"].get("slots", []) == []

        with client.websocket_connect("/ws") as ws:
            replay = open_session(ws, threadId=thread_id)
            wait_until(lambda: len(resumed) == 1)

    assert [f for f in replay if f["t"] == "element.upsert"] == []
    [state] = [f for f in replay if f["t"] == "sidebar.state"]
    assert state.get("slots", []) == []
    assert resumed[0]["slots"] == []
