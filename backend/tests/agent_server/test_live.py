"""The transport, live: the app on uvicorn, ``langgraph dev`` 0.20 serving ``live/``.

The fake server (``fake_server.py``) is shaped after what this server
sends; these cases are the check that the shape is right, on the paths
where the transport is the whole story:

- a turn and an interrupt, with the engine's context reaching the graph
  through its declared ``context_schema``;
- the person leaving mid-run and coming back: the run goes on on the
  server, the cursor saved in ``__agent_runs`` is where the resume rejoins
  -- not the SDK's own reconnect, which never sees a closed tab;
- Stop in the middle of a stream: the run is cancelled *on the server*;
- the webhook, posted by the server to the app's real port, finishing a
  run nobody reads.

The server runs from its own project (``live/pyproject.toml``) as a
subprocess, once per module. Needs ``uv`` on the path; the first run
syncs the project (network). ``CHAINLIT_AGENT_SERVER_LIVE=0`` skips the
module, for a runner that cannot reach a package index.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, Iterator, List

import pytest
import uvicorn
from litestar import Litestar
from websockets.asyncio.client import ClientConnection, connect

import chainlit as cl
from chainlit.config import AgentServerSettings
from chainlit.plugin import ChainlitPlugin
from chainlit.security import ChainlitAuth
from tests.persistence.conftest import database_url  # noqa: F401 - fixture re-export
from tests.test_runner import frontend_dir  # noqa: F401 - fixture re-export
from tests.test_runner_persistence import (  # noqa: F401 - fixture re-export
    ALICE,
    auth,
    db_url,
    make_plugin,
    message,
    seed_user,
    thread_detail,
)

LIVE = Path(__file__).parent / "live"
TOKEN = "live-hook-token"

pytestmark = [
    pytest.mark.usefixtures("test_config"),
    pytest.mark.skipif(
        shutil.which("uv") is None, reason="needs uv to run langgraph dev"
    ),
    # On by default, like every live-server case. A runner with no package
    # index (the live project syncs on first use) opts out explicitly.
    pytest.mark.skipif(
        os.environ.get("CHAINLIT_AGENT_SERVER_LIVE") == "0",
        reason="CHAINLIT_AGENT_SERVER_LIVE=0",
    ),
]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def agent_server() -> Iterator[str]:
    """``langgraph dev`` on a free port, for the whole module."""
    port = _free_port()
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("VIRTUAL_ENV", "LANGGRAPH_API_KEY", "LANGSMITH_API_KEY")
    }
    env.update(LG_WEBHOOK_TOKEN=TOKEN, LANGSMITH_TRACING="false")
    process = subprocess.Popen(
        [
            "uv",
            "run",
            "--project",
            str(LIVE),
            "--frozen",
            "langgraph",
            "dev",
            "--no-reload",
            "--no-browser",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=LIVE,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 180
    try:
        while True:
            if process.poll() is not None:
                output = process.stdout.read().decode() if process.stdout else ""
                raise RuntimeError(f"langgraph dev exited:\n{output[-3000:]}")
            try:
                with urllib.request.urlopen(f"{url}/ok", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                pass
            if time.monotonic() > deadline:
                raise TimeoutError("langgraph dev did not start")
            time.sleep(0.3)
        yield url
    finally:
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:  # pragma: no cover
            process.kill()


@asynccontextmanager
async def serving(app: Litestar, port: int) -> AsyncIterator[None]:
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    task = asyncio.ensure_future(server.serve())
    deadline = time.monotonic() + 30
    while not server.started:
        if task.done():  # pragma: no cover
            await task
        if time.monotonic() > deadline:  # pragma: no cover
            raise TimeoutError("uvicorn did not start")
        await asyncio.sleep(0.02)
    try:
        yield
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 30)


class App:
    """The chainlit app on a real port, and the way into it."""

    def __init__(
        self,
        plugin: ChainlitPlugin,
        port: int,
        auth: ChainlitAuth,  # noqa: F811 - a parameter, not the fixture
    ) -> None:
        self.plugin = plugin
        self.port = port
        self.cookie = {"Cookie": f"{auth.key}={auth.create_token(ALICE)}"}

    @asynccontextmanager
    async def socket(self) -> AsyncIterator[ClientConnection]:
        async with connect(
            f"ws://127.0.0.1:{self.port}/ws", additional_headers=self.cookie
        ) as sock:
            yield sock

    async def leave(self, sock: ClientConnection, thread_id: str) -> None:
        """Close the tab, and wait for the session to be reaped: a cold resume next."""
        self.plugin.runner.session_timeout = 0.05
        await sock.close()
        deadline = time.monotonic() + 10
        while self.plugin.runner.registry.entry_of_thread(thread_id) is not None:
            if time.monotonic() > deadline:
                raise AssertionError("the session was never reaped")
            await asyncio.sleep(0.02)


@pytest.fixture
def make_app(
    test_config: Any,
    agent_server: str,
    make_plugin: Callable[..., ChainlitPlugin],  # noqa: F811
    auth: ChainlitAuth,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[], Any]:
    monkeypatch.setenv("AGENT_SERVER_WEBHOOK_TOKEN", TOKEN)
    monkeypatch.setenv("AGENT_SERVER_GRANT_SECRET", "live-grant")
    monkeypatch.delenv("LANGGRAPH_API_KEY", raising=False)

    @asynccontextmanager
    async def build() -> AsyncIterator[App]:
        port = _free_port()
        test_config.agent_server = AgentServerSettings(
            url=agent_server,
            webhook_path="/agent-server/webhook",
            webhook_url=f"http://127.0.0.1:{port}/agent-server/webhook",
        )
        plugin = make_plugin()
        async with serving(Litestar(plugins=[plugin]), port):
            yield App(plugin, port, auth)

    return build


async def read_for(
    sock: ClientConnection, done: Callable[[dict], bool], *, timeout: float = 30.0
) -> List[dict]:
    frames: List[dict] = []
    deadline = time.monotonic() + timeout
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            raise AssertionError(f"never happened: {[f['t'] for f in frames][-30:]}")
        frames.append(json.loads(await asyncio.wait_for(sock.recv(), left)))
        if done(frames[-1]):
            return frames


async def open_live(sock: ClientConnection, **overrides: Any) -> List[dict]:
    await sock.send(json.dumps({"t": "hello", "pageLoad": True, **overrides}))
    return await read_for(sock, lambda f: f["t"] == "task.indicator")


def said(text: str) -> Callable[[dict], bool]:
    return lambda f: f["t"] == "step.upsert" and f["step"].get("output") == text


def step_outputs(frames: List[dict], name: str) -> List[str]:
    return [
        f["step"].get("output")
        for f in frames
        if f["t"] in ("step.upsert", "step.update") and f["step"].get("name") == name
    ]


async def eventually(predicate: Callable[[], bool], timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition never became true")
        await asyncio.sleep(0.05)


def human(text: str) -> Dict[str, Any]:
    return {"messages": [{"type": "human", "content": text}]}


# ------------------------------------------------------------------ cases


async def test_live_a_turn_and_an_interrupt(
    make_app: Callable[[], Any],
    test_config: Any,
    db_url: str,  # noqa: F811
) -> None:
    await asyncio.to_thread(seed_user, db_url, ALICE)
    hello = cl.AgentGraph("hello", recursion_limit=10)
    asker = cl.AgentGraph("hello_interrupt", recursion_limit=10)
    seen: List[Any] = []
    ends: List[cl.AgentRun] = []
    hello.on_custom("app")(lambda value: _append(seen, value))
    hello.on_end(lambda run, scope: _append(ends, run))
    asker.on_end(lambda run, scope: _append(ends, run))

    @asker.on_interrupt
    async def _(interrupts: List[cl.AgentInterrupt]) -> Any:
        assert interrupts[0].value == {"question": "really go?"}
        return "yes"

    async def on_message(msg: cl.Message) -> None:
        graph = asker if msg.content == "go" else hello
        await graph.run(human(msg.content))

    test_config.code.on_message = on_message

    async with make_app() as app, app.socket() as sock:
        thread_id = (await open_live(sock))[0]["threadId"]
        await sock.send(message("world"))
        await read_for(sock, said("hello, world"))
        await sock.send(message("go"))
        await read_for(sock, said("you said yes"))
        await eventually(lambda: len(ends) == 2)

    # The engine's context reached the graph: it is declared in its schema.
    assert seen == [{"seen": thread_id}]
    assert [(r.graph, r.status) for r in ends] == [
        ("hello", "success"),
        ("hello_interrupt", "success"),
    ]


async def test_live_leaving_mid_run_and_coming_back_rejoins_from_the_saved_cursor(
    make_app: Callable[[], Any],
    test_config: Any,
    db_url: str,  # noqa: F811
) -> None:
    await asyncio.to_thread(seed_user, db_url, ALICE)
    graph = cl.AgentGraph("hello", recursion_limit=10, background=True)
    ends: List[Any] = []
    graph.on_end(lambda run, scope: _append(ends, (run.status, scope.live)))

    async def on_message(msg: cl.Message) -> None:
        await graph.run(human(msg.content))

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        return None

    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume

    async with make_app() as app:
        async with app.socket() as sock:
            thread_id = (await open_live(sock))[0]["threadId"]
            await sock.send(message("slow 6"))
            before = await read_for(
                sock,
                lambda f: (
                    f["t"] in ("step.upsert", "step.update")
                    and f["step"].get("output") == "2/6"
                ),
            )
            await app.leave(sock, thread_id)

        stored = await asyncio.to_thread(thread_detail, db_url, thread_id)
        assert stored is not None
        [entry] = stored.metadata["__agent_runs"]["hello"]["runs"].values()
        assert entry["status"] == "running"
        cursor = entry["cursor"]
        assert cursor

        async with app.socket() as sock:
            await open_live(sock, threadId=thread_id)
            after = await read_for(sock, said("hello, slow 6"))
            await eventually(lambda: len(ends) == 1)

    assert "1/6" in step_outputs(before, "working")
    # Rejoined from the cursor the record kept, not from the top of the run:
    # what was drawn before leaving is not drawn again.
    rejoined = step_outputs(after, "working")
    assert "1/6" not in rejoined
    assert rejoined[-1] == "6/6"
    assert [f for f in after if said("hello, slow 6")(f)].__len__() == 1
    assert ends == [("success", True)]


async def test_live_stop_cancels_the_run_on_the_server(
    make_app: Callable[[], Any],
    test_config: Any,
    db_url: str,  # noqa: F811
    agent_server: str,
) -> None:
    await asyncio.to_thread(seed_user, db_url, ALICE)
    graph = cl.AgentGraph("hello", recursion_limit=10)
    ends: List[cl.AgentRun] = []
    graph.on_end(lambda run, scope: _append(ends, run))

    async def on_message(msg: cl.Message) -> None:
        await graph.run(human(msg.content))

    test_config.code.on_message = on_message

    async with make_app() as app, app.socket() as sock:
        thread_id = (await open_live(sock))[0]["threadId"]
        await sock.send(message("slow 30"))
        await read_for(
            sock,
            lambda f: (
                f["t"] in ("step.upsert", "step.update")
                and f["step"].get("output") == "1/30"
            ),
        )
        await sock.send(json.dumps({"t": "stop"}))
        await eventually(lambda: len(ends) == 1)

    [run] = ends
    assert (run.status, run.stopped) == ("interrupted", True)
    row = await _server_run(agent_server, thread_id, run.run_id)
    assert row["status"] == "interrupted"
    assert not str(row.get("cancel_reason") or "").startswith("taken")


async def test_live_the_webhook_finishes_a_run_nobody_reads(
    make_app: Callable[[], Any],
    test_config: Any,
    db_url: str,  # noqa: F811
) -> None:
    await asyncio.to_thread(seed_user, db_url, ALICE)
    graph = cl.AgentGraph("hello", recursion_limit=10, background=True)
    ends: List[Any] = []
    graph.on_end(lambda run, scope: _append(ends, (run.status, scope.live)))

    async def on_message(msg: cl.Message) -> None:
        await graph.run(human(msg.content))

    test_config.code.on_message = on_message

    async with make_app() as app:
        async with app.socket() as sock:
            thread_id = (await open_live(sock))[0]["threadId"]
            await sock.send(message("slow 2"))
            await read_for(
                sock,
                lambda f: (
                    f["t"] in ("step.upsert", "step.update")
                    and f["step"].get("name") == "working"
                ),
            )
            await app.leave(sock, thread_id)
        await eventually(lambda: len(ends) == 1)
        detail = await asyncio.to_thread(thread_detail, db_url, thread_id)

    assert ends == [("success", False)]
    assert detail is not None
    assert [s.output for s in detail.steps].count("hello, slow 2") == 1
    [entry] = detail.metadata["__agent_runs"]["hello"]["runs"].values()
    assert entry["finalized"] is True


async def test_live_a_steer_takes_the_run_over_and_an_enqueue_waits_its_turn(
    make_app: Callable[[], Any],
    test_config: Any,
    db_url: str,  # noqa: F811
    agent_server: str,
) -> None:
    """``multitask`` against the real queue: ``reason=taken`` and ``enqueue``."""
    await asyncio.to_thread(seed_user, db_url, ALICE)
    steer = cl.AgentGraph("hello", recursion_limit=10, multitask="interrupt")
    queue = cl.AgentGraph(
        "hello_q",
        assistant="hello",
        recursion_limit=10,
        multitask="enqueue",
        thread=cl.AgentThread.derived("queue"),
    )
    ends: List[cl.AgentRun] = []
    steer.on_end(lambda run, scope: _append(ends, run))
    queue.on_end(lambda run, scope: _append(ends, run))

    async def on_message(msg: cl.Message) -> None:
        graph = queue if msg.content.startswith("q ") else steer
        await graph.run(human(msg.content.removeprefix("q ")))

    test_config.code.on_message = on_message

    async with make_app() as app, app.socket() as sock:
        thread_id = (await open_live(sock))[0]["threadId"]
        # Steer: the second message takes the first run over.
        await sock.send(message("slow 30"))
        await read_for(
            sock,
            lambda f: (
                f["t"] in ("step.upsert", "step.update")
                and f["step"].get("output") == "1/30"
            ),
        )
        await sock.send(message("instead"))
        await read_for(sock, said("hello, instead"))
        await eventually(lambda: len(ends) == 1)
        # Enqueue: the second waits for the first, and both answer.
        await sock.send(message("q slow 2"))
        await read_for(
            sock,
            lambda f: (
                f["t"] in ("step.upsert", "step.update")
                and f["step"].get("output") == "1/2"
            ),
        )
        await sock.send(message("q after"))
        frames = await read_for(sock, said("hello, after"))
        await eventually(lambda: len(ends) == 3)

    # One report for the steer, by the run that answered; the displaced
    # one was cancelled on the server *as taken*, not as stopped.
    steered = ends[0]
    rows = await _server_runs(agent_server, thread_id)
    assert sorted(r["status"] for r in rows) == ["interrupted", "success"]
    [displaced] = [r for r in rows if r["status"] == "interrupted"]
    assert str(displaced["cancel_reason"]).startswith("taken:")
    assert (steered.graph, steered.status) == ("hello", "success")
    assert steered.run_id != displaced["run_id"]
    # Queued, not concurrent: the first answer is drawn before the second.
    texts = [f["step"].get("output") for f in frames if f["t"] == "step.upsert"]
    assert texts.index("hello, slow 2") < texts.index("hello, after")
    assert [(r.graph, r.status) for r in ends[1:]] == [("hello_q", "success")] * 2


# ---------------------------------------------------------------- helpers


async def _append(target: List[Any], value: Any) -> None:
    target.append(value)


async def _server_runs(url: str, thread_id: str) -> List[Dict[str, Any]]:
    from langgraph_sdk import get_client

    client = get_client(url=url, api_key=None)
    try:
        return [dict(r) for r in await client.runs.list(thread_id)]
    finally:
        await client.aclose()


async def _server_run(url: str, thread_id: str, run_id: str) -> Dict[str, Any]:
    from langgraph_sdk import get_client

    client = get_client(url=url, api_key=None)
    try:
        return dict(await client.runs.get(thread_id, run_id))
    finally:
        await client.aclose()
