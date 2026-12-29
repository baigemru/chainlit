"""The engine against a scripted Agent Server: a real app, a real socket, a real database.

Every case here is a situation a person can be in -- the answer arrives,
the stream drops, the graph asks a question, they press Stop, they write
again mid-run, the run fails, goes silent, is drained, they leave and come
back -- and what is asserted is what they would see and what the
application is told: frames on the socket, rows in the thread, ``@on_end``
calls. The server is ``fake_server.FakeAgentServer``; ``test_live.py`` runs
the transport cases against ``langgraph dev`` itself.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import threading
import time
from typing import Any, Callable, Dict, Iterator, List

import pytest
from litestar.testing import create_test_client

import chainlit as cl
from chainlit.agent_server.graph import message_step_id
from chainlit.config import AgentServerSettings
from chainlit.plugin import ChainlitPlugin
from chainlit.security import ChainlitAuth
from tests.agent_server.fake_server import (
    Ask,
    AskMany,
    Checkpoint,
    Drop,
    Emit,
    Fail,
    FakeAgentServer,
    FakeRun,
    Hang,
    Say,
    Sleep,
    Status,
    WaitFor,
)
from tests.persistence.conftest import database_url  # noqa: F401 - fixture re-export
from tests.test_runner import (  # noqa: F401 - fixture re-export
    frontend_dir,
    open_session,
    read_until,
    ready_of,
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
    thread_detail,
    wait_for_thread,
    wait_until,
)

pytestmark = pytest.mark.usefixtures("test_config")

DONE = "the turn is over"
TOKEN = "hook-token"


# ---------------------------------------------------------------- harness


@pytest.fixture
def fake() -> Iterator[FakeAgentServer]:
    server = FakeAgentServer().start()
    server.webhook_headers = {"X-Chainlit-Webhook-Token": TOKEN}
    yield server
    server.stop()


@pytest.fixture
def settings(
    test_config: Any, fake: FakeAgentServer, monkeypatch: pytest.MonkeyPatch
) -> AgentServerSettings:
    monkeypatch.setenv("AGENT_SERVER_GRANT_SECRET", "grant-secret")
    monkeypatch.setenv("AGENT_SERVER_WEBHOOK_TOKEN", TOKEN)
    monkeypatch.delenv("LANGGRAPH_API_KEY", raising=False)
    test_config.agent_server = AgentServerSettings(
        url=fake.url,
        webhook_path="/agent-server/webhook",
        # Seconds, not minutes: the quiet a test can afford to wait out.
        stream_silence=0.4,
        slow_after=0.2,
        silent_after=1.0,
        pending_stuck=5.0,
        resume_timeout=2.0,
    )
    return test_config.agent_server


@pytest.fixture
def app(
    settings: AgentServerSettings,
    make_plugin: Callable[..., ChainlitPlugin],  # noqa: F811
) -> ChainlitPlugin:
    # The webhook route is mounted from the settings the plugin is built with.
    return make_plugin()


def human(text: str) -> Dict[str, Any]:
    return {"messages": [{"type": "human", "content": text}]}


def read_for(
    ws: Any, done: Callable[[dict], bool], *, timeout: float = 10.0, limit: int = 400
) -> List[dict]:
    frames: List[dict] = []
    deadline = time.monotonic() + timeout
    for _ in range(limit):
        left = deadline - time.monotonic()
        if left <= 0:
            break
        frame = json.loads(ws.receive_text(timeout=left))
        frames.append(frame)
        if done(frame):
            return frames
    raise AssertionError(f"never happened: {[f['t'] for f in frames]}")


def said(frame: dict, text: str) -> bool:
    return frame["t"] == "step.upsert" and frame["step"].get("output") == text


def outputs(frames: List[dict]) -> List[str]:
    return [
        f["step"].get("output")
        for f in frames
        if f["t"] == "step.upsert" and f["step"].get("type") == "assistant_message"
    ]


def turn(ws: Any, text: str, *, until: str = DONE, timeout: float = 10.0) -> List[dict]:
    ws.send_text(message(text))
    return read_for(ws, lambda f: said(f, until), timeout=timeout)


class Ends:
    """What ``@on_end`` was told, in order."""

    def __init__(self) -> None:
        self.runs: List[cl.AgentRun] = []
        self.scopes: List[Any] = []

    async def __call__(self, run: cl.AgentRun, scope: Any) -> None:
        self.runs.append(run)
        self.scopes.append(scope)


def declare(
    test_config: Any, ends: Ends, *, background: bool = False, **kwargs: Any
) -> cl.AgentGraph:
    """A graph ``hello`` whose turn the app runs on every message."""
    graph = cl.AgentGraph("hello", recursion_limit=25, background=background, **kwargs)
    graph.on_end(ends)

    async def on_message(msg: cl.Message) -> None:
        cl.user_session.set("last_said", msg.content)
        await graph.run(human(msg.content))
        await cl.Message(content=DONE).send()

    test_config.code.on_message = on_message
    return graph


# ------------------------------------------------------------- the answer


def test_a_turn_is_drawn_once_finished_once_and_recorded(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    seen_custom: List[Any] = []
    graph = declare(test_config, ends, pay="run")

    @graph.on_custom("app")
    async def _(value: Any) -> None:
        seen_custom.append(value)

    @graph.context
    async def _(ref: cl.ThreadRef) -> Dict[str, Any]:
        # An application key goes through; an engine key cannot be spoofed.
        return {
            "tenant": f"t-{ref.user_identifier}",
            "thread_id": "spoofed",
            "grant_ref": f"ref-{ref.thread_id}",
        }

    fake.script = lambda run: [
        Emit(
            "custom",
            {
                "chainlit": {
                    "t": "step",
                    "id": "s1",
                    "name": "search",
                    "status": "running",
                }
            },
        ),
        Emit("custom", {"app": {"n": 1}}),
        Emit(
            "custom",
            {
                "chainlit": {
                    "t": "step",
                    "id": "s1",
                    "name": "search",
                    "status": "done",
                    "output": "3 found",
                }
            },
        ),
        Say(f"hello, {run.input_text}", id="m-1"),
    ]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            frames = turn(ws, "world")
        detail = wait_for_thread(
            db_url,
            thread_id,
            lambda d: (
                (d.metadata or {}).get("__agent_runs") is not None
                and (d.metadata or {}).get("last_said") == "world"
                and any(s.output == "hello, world" for s in d.steps)
                and any(s.output == "3 found" for s in d.steps)
            ),
        )

    # A foreground run holds the turn: running, composer shut, until it ends.
    sent = next(i for i, f in enumerate(frames) if said(f, "hello, world"))
    holding = [
        (f["running"], f.get("accepting", True))
        for f in frames[:sent]
        if f["t"] == "task.indicator"
    ]
    assert holding
    assert holding[-1] == (True, False)
    answer_id = message_step_id(thread_id, "message", "m-1")
    answers = [f for f in frames if said(f, "hello, world")]
    assert [f["step"]["id"] for f in answers] == [answer_id]
    # The engine step frame: one row under a stable id, opened then closed.
    step_id = message_step_id(thread_id, "step", "s1")
    [step] = [s for s in detail.steps if s.id == step_id]
    assert (step.name, step.output, step.end is not None) == ("search", "3 found", True)
    assert seen_custom == [{"n": 1}]

    [run] = ends.runs
    assert (run.status, run.thread_id, run.stopped) == ("success", thread_id, False)
    assert ends.scopes[0].live is True
    assert run.result_id == message_step_id(thread_id, "result", run.run_id)

    # What the server was sent: the engine's context and routing metadata.
    [create] = fake.seen("POST", "/runs/stream")
    assert create.body["context"]["thread_id"] == thread_id
    assert create.body["context"]["tenant"] == f"t-{ALICE}"
    assert create.body["context"]["user_identifier"] == ALICE
    claims = cl.agent_server.verify_grant(
        create.body["context"]["grant"],
        secret="grant-secret",
        thread_id=thread_id,
        user_identifier=ALICE,
        graph="hello",
    )
    # Who pays is the declaration's, and the ref the app named, both signed;
    # the ref travels in the grant, not as a context key of its own.
    assert claims is not None
    assert (claims.pay, claims.ref) == ("run", f"ref-{thread_id}")
    assert "grant_ref" not in create.body["context"]
    assert create.body["metadata"]["chainlit_thread_id"] == thread_id
    assert create.body["stream_resumable"] is True
    assert create.body["on_disconnect"] == "continue"
    assert create.body["config"] == {"recursion_limit": 25}

    record = detail.metadata["__agent_runs"]["hello"]
    assert record["serverThread"] == thread_id
    [(run_id, entry)] = record["runs"].items()
    assert run_id == run.run_id
    assert entry["status"] == "success"
    assert entry["finalized"] is True


def test_a_dropped_stream_is_rejoined_from_its_cursor_and_draws_nothing_twice(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    declare(test_config, ends)
    fake.script = lambda run: [
        Say("first half", id="m-a"),
        Drop(),
        Sleep(0.2),
        Say("second half", id="m-b"),
    ]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            frames = turn(ws, "go")

    assert outputs(frames).count("first half") == 1
    assert outputs(frames).count("second half") == 1
    joins = fake.seen("GET", "/stream")
    assert joins, "the engine never rejoined"
    run = fake.runs[fake.run_ids()[0]]
    first_half = next(e[0] for e in run.events if e[1] == "updates")
    # From the last event it read, not from the top.
    assert joins[0].headers.get("last-event-id") == first_half
    assert [r.status for r in ends.runs] == ["success"]


def test_a_gap_is_filled_from_the_thread_state(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    declare(test_config, Ends())

    def script(run: FakeRun) -> list:
        # The answer reaches the state, but its event is lost to the gap.
        fake.threads[run.thread_id].values["messages"].append(
            {"type": "ai", "content": "only in the state", "id": "m-lost"}
        )
        return [
            Say("said before the gap", id="m-seen"),
            Emit("gap", {"reason": "expired"}),
        ]

    fake.script = script
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            frames = turn(ws, "go")

    assert outputs(frames).count("only in the state") == 1
    # Reconciled from a state that holds it too: drawn once, by the stream.
    assert outputs(frames).count("said before the gap") == 1


# --------------------------------------------------------- the question


def test_an_interrupt_is_asked_and_the_answer_resumes_the_thread(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = declare(test_config, ends)
    asked: List[Any] = []

    @graph.on_interrupt
    async def _(interrupts: List[cl.AgentInterrupt]) -> Any:
        asked.extend(i.value for i in interrupts)
        return "yes"

    def script(run: FakeRun) -> list:
        if run.body.get("command"):
            return [Say("you said yes", id="m-told")]
        return [Ask({"question": "really?"}, id="int-1")]

    fake.script = script
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            frames = turn(ws, "go")
        detail = wait_for_thread(
            db_url,
            thread_id,
            lambda d: (
                len(
                    ((d.metadata or {}).get("__agent_runs") or {})
                    .get("hello", {})
                    .get("runs", {})
                )
                == 2
            ),
        )

    assert asked == [{"question": "really?"}]
    assert "you said yes" in outputs(frames)
    first, second = fake.run_ids()
    assert fake.runs[second].body["command"] == {"resume": {"int-1": "yes"}}
    # The waiting run ends nothing; its successor reports the turn.
    assert [r.run_id for r in ends.runs] == [second]
    runs = detail.metadata["__agent_runs"]["hello"]["runs"]
    assert runs[first]["superseded"] is True
    assert runs[first]["finalized"] is True


def test_an_unanswered_interrupt_leaves_the_thread_waiting_and_resume_answers_later(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = cl.AgentGraph("hello", recursion_limit=25)
    graph.on_end(ends)
    results: List[cl.AgentRun] = []

    async def on_message(msg: cl.Message) -> None:
        if msg.content == "answer":
            results.append(await graph.resume("later"))
        else:
            results.append(await graph.run(human(msg.content)))
        await cl.Message(content=DONE).send()

    test_config.code.on_message = on_message

    def script(run: FakeRun) -> list:
        if run.body.get("command"):
            return [Say("you said later", id="m-later")]
        return [Ask("well?", id="int-2")]

    fake.script = script
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            turn(ws, "go")
            assert results[0].status == "waiting"
            assert [i.id for i in results[0].interrupts] == ["int-2"]
            assert ends.runs == []
            frames = turn(ws, "answer")

    assert "you said later" in outputs(frames)
    assert results[1].status == "success"
    assert fake.runs[fake.run_ids()[1]].body["command"] == {
        "resume": {"int-2": "later"}
    }
    assert len(ends.runs) == 1


# ------------------------------------------------------------- Stop, steer


def test_stop_cancels_the_run_on_the_server_and_finishes_it_as_stopped(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    declare(test_config, ends)
    fake.script = lambda run: [
        Emit(
            "custom",
            {
                "chainlit": {
                    "t": "step",
                    "id": "w",
                    "name": "working",
                    "status": "running",
                }
            },
        ),
        Checkpoint(),
        Hang(),
    ]
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            ws.send_text(message("go"))
            read_for(
                ws,
                lambda f: (
                    f["t"] == "step.upsert" and f["step"].get("name") == "working"
                ),
            )
            ws.send_text(json.dumps({"t": "stop"}))
            wait_until(lambda: len(ends.runs) == 1)

    [cancel] = fake.seen("POST", "/cancel")
    assert cancel.query.get("action") == "interrupt"
    assert "reason" not in cancel.query
    [run] = ends.runs
    assert (run.status, run.stopped) == ("interrupted", True)
    assert fake.runs[fake.run_ids()[0]].status == "interrupted"


def test_a_message_mid_run_steers_the_run_rather_than_queueing_behind_it(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = cl.AgentGraph("hello", recursion_limit=25, multitask="interrupt")
    graph.on_end(ends)

    async def on_message(msg: cl.Message) -> None:
        await graph.run(human(msg.content))

    test_config.code.on_message = on_message

    def script(run: FakeRun) -> list:
        if run.input_text == "first":
            return [Checkpoint(), Hang()]
        return [Say(f"hello, {run.input_text}", id=f"m-{run.input_text}")]

    fake.script = script
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            ws.send_text(message("first"))
            fake.wait_for(lambda: len(fake.runs) == 1)
            ws.send_text(message("second"))
            read_for(ws, lambda f: said(f, "hello, second"))
            wait_until(lambda: len(ends.runs) == 1)

    first, second = fake.run_ids()
    [cancel] = fake.seen("POST", "/cancel")
    assert first in cancel.path
    assert (cancel.query.get("action"), cancel.query.get("reason")) == (
        "interrupt",
        "taken",
    )
    assert fake.runs[second].body["multitask_strategy"] == "enqueue"
    # Only the run that answered is reported; the displaced one ends nothing.
    assert [r.run_id for r in ends.runs] == [second]


def test_a_second_run_of_a_reject_graph_is_refused_before_the_server_is_asked(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    graph = cl.AgentGraph("hello", recursion_limit=25)
    outcome: List[str] = []

    async def on_message(msg: cl.Message) -> None:
        if msg.content == "first":
            cl.run_in_background(graph.run(human("first")))
            return
        try:
            await graph.run(human("again"))
        except cl.AgentBusyError:
            outcome.append("busy")
        await cl.Message(content=DONE).send()

    test_config.code.on_message = on_message
    fake.script = lambda run: [Checkpoint(), Hang()]
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            ws.send_text(message("first"))
            fake.wait_for(lambda: len(fake.runs) == 1)
            time.sleep(0.1)
            turn(ws, "again")

    assert outcome == ["busy"]
    # Refused here, not by the server's 409: it was never asked.
    assert len(fake.seen("POST", "/runs/stream")) == 1


# ---------------------------------------------------- failure and silence


def test_a_failed_run_is_retried_from_its_checkpoint_once(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    declare(test_config, ends)

    def script(run: FakeRun) -> list:
        if run.metadata.get("chainlit_retry"):
            return [Say("recovered", id="m-ok")]
        return [Checkpoint(), Fail("model timed out")]

    fake.script = script
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            frames = turn(ws, "go")

    first, second = fake.run_ids()
    retry = fake.runs[second].body
    # From the checkpoint: no new input, same chain, one retry more.
    assert retry.get("input") is None
    assert retry["metadata"]["chainlit_origin"] == first
    assert retry["metadata"]["chainlit_retry"] == 1
    assert "recovered" in outputs(frames)
    [run] = ends.runs
    assert (run.run_id, run.status, run.retries, run.origin) == (
        second,
        "success",
        1,
        first,
    )


def test_the_webhook_leaves_a_failed_run_to_the_reader_that_retries_it(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    """The webhook of the failure comes while the reader is deciding on a retry.

    It used to call ``@on_end`` with the error; the retry went on and
    succeeded, and the application had already closed its work as failed.
    """
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = declare(test_config, ends)
    deciding, told = threading.Event(), threading.Event()

    @graph.on_retry
    async def _(run: cl.AgentRun) -> bool:
        deciding.set()
        return await asyncio.to_thread(told.wait, 10)

    def script(run: FakeRun) -> list:
        if run.metadata.get("chainlit_retry"):
            return [Say("recovered", id="m-ok")]
        return [Checkpoint(), Fail("model timed out")]

    fake.script = script
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            ws.send_text(message("go"))
            assert deciding.wait(10)
            answer = client.post(
                "/agent-server/webhook",
                json=fake.webhook_body(fake.runs[fake.run_ids()[0]]),
                headers={"X-Chainlit-Webhook-Token": TOKEN},
            )
            told.set()
            fake.wait_for(lambda: len(ends.runs) == 1)

    assert answer.json() == {"result": "read"}
    [run] = ends.runs
    assert (run.run_id, run.status) == (fake.run_ids()[1], "success")


def test_a_failure_past_the_retries_is_reported_as_failed(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    declare(test_config, ends, auto_retries=0)
    fake.script = lambda run: [Checkpoint(), Fail("deterministic")]
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            turn(ws, "go")

    assert len(fake.runs) == 1
    [run] = ends.runs
    assert (run.status, run.error) == ("error", "deterministic")


def test_a_silent_run_is_retried_and_a_drained_one_is_waited_for(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    """Two quiets that look alike: nothing happening, and a run back in the queue."""
    seed_user(db_url, ALICE)
    ends = Ends()
    declare(test_config, ends)

    def script(run: FakeRun) -> list:
        if run.input_text == "drain":
            # Put back in the queue by a stopping replica, picked up later.
            return [
                Status("pending"),
                Sleep(1.5),
                Status("running"),
                Say("drained", id="m-d"),
            ]
        if run.metadata.get("chainlit_retry"):
            return [Say("unstuck", id="m-u")]
        return [Hang()]

    fake.script = script
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            silent = turn(ws, "silence", timeout=15)
            drained = turn(ws, "drain", timeout=15)

    assert "unstuck" in outputs(silent)
    assert "drained" in outputs(drained)
    statuses = [
        (fake.runs[r].input_text, fake.runs[r].metadata["chainlit_retry"])
        for r in fake.run_ids()
    ]
    # The silent one retried once; the drained one never.
    assert statuses == [("silence", 0), ("", 1), ("drain", 0)]
    taken = fake.seen("POST", "/cancel")
    assert [c.query.get("reason") for c in taken] == ["taken"]
    assert [r.status for r in ends.runs] == ["success", "success"]


# ------------------------------------------------------------- the webhook


def test_the_webhook_finishes_a_run_nobody_reads_once_however_often_it_comes(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    """The person left mid-run; the server's webhook ends it in the stored thread."""
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = cl.AgentGraph("hello", recursion_limit=25, background=True)
    graph.on_end(ends)

    async def on_message(msg: cl.Message) -> None:
        cl.user_session.set("last_said", msg.content)
        await graph.run(human(msg.content))
        await cl.Message(content=DONE).send()

    test_config.code.on_message = on_message
    release = threading.Event()
    fake.script = lambda run: [
        Checkpoint(),
        WaitFor(release),
        Say("finished alone", id="m-alone"),
    ]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            turn(ws, "go")
            reap_soon(app)
        reaped(app, thread_id)
        release.set()
        fake.wait_for(lambda: fake.runs[fake.run_ids()[0]].ended)
        body = fake.webhook_body(fake.runs[fake.run_ids()[0]])
        responses = [
            client.post(
                "/agent-server/webhook",
                json=body,
                headers={"X-Chainlit-Webhook-Token": TOKEN},
            )
            for _ in range(3)
        ]
        detail = wait_for_thread(
            db_url,
            thread_id,
            lambda d: any(s.output == "finished alone" for s in d.steps),
        )
        wrong = client.post(
            "/agent-server/webhook",
            json=body,
            headers={"X-Chainlit-Webhook-Token": "no"},
        )
        missing = client.post("/agent-server/webhook", json=body)

    assert [r.status_code for r in responses] == [200, 200, 200]
    assert [r.json()["result"] for r in responses] == [
        "finalized",
        "duplicate",
        "duplicate",
    ]
    assert (wrong.status_code, missing.status_code) == (401, 401)
    [run] = ends.runs
    assert run.status == "success"
    assert ends.scopes[0].live is False
    assert [s.output for s in detail.steps].count("finished alone") == 1
    entry = detail.metadata["__agent_runs"]["hello"]["runs"][run.run_id]
    assert entry["finalized"] is True
    # The record is patched in beside the application's keys, not over them.
    assert detail.metadata["last_said"] == "go"


def test_an_unset_webhook_token_closes_the_route_to_everyone(
    app: ChainlitPlugin,
    test_config: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    declare(test_config, Ends())
    monkeypatch.setenv("AGENT_SERVER_WEBHOOK_TOKEN", "")
    with create_test_client(plugins=[app]) as client:
        response = client.post(
            "/agent-server/webhook",
            json={"run_id": "r"},
            headers={"X-Chainlit-Webhook-Token": ""},
        )
    assert response.status_code == 401


# ------------------------------------------------------------ cold resume


def test_a_cold_resume_rejoins_a_run_still_going_and_finishes_it_there(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = cl.AgentGraph("hello", recursion_limit=25, background=True)
    graph.on_end(ends)
    order: List[str] = []

    async def on_message(msg: cl.Message) -> None:
        await graph.run(human(msg.content))
        await cl.Message(content=DONE).send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        order.append("on_chat_resume")

    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume
    release = threading.Event()
    fake.script = lambda run: [
        Say("before you left", id="m-before"),
        Checkpoint(),
        WaitFor(release),
        Say("after you came back", id="m-after"),
    ]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            turn(ws, "go")
            read_for(ws, lambda f: said(f, "before you left"))
            reap_soon(app)
        reaped(app, thread_id)
        stored = thread_detail(db_url, thread_id)
        assert stored is not None
        [entry] = stored.metadata["__agent_runs"]["hello"]["runs"].values()
        assert entry["status"] == "running"
        assert entry.get("cursor")

        with client.websocket_connect("/ws") as ws:
            replay = open_session(ws, threadId=thread_id)
            # Still going when the resume asks: it is rejoined, not rebuilt.
            fake.wait_for(lambda: bool(fake.seen("GET", "/stream")))
            release.set()
            frames = read_for(ws, lambda f: said(f, "after you came back"))
            frames += read_for(
                ws, lambda f: f["t"] == "task.indicator" and not f["running"]
            )
            wait_until(lambda: len(ends.runs) == 1)

    [snapshot] = [f for f in replay if f["t"] == "thread.resume"]
    replayed = [s["output"] for s in snapshot["thread"]["steps"]]
    assert replayed.count("before you left") == 1
    # Rejoined from the stored cursor: what was already drawn is not drawn again.
    assert "before you left" not in outputs(frames)
    joins = fake.seen("GET", "/stream")
    assert joins[-1].headers.get("last-event-id") == entry["cursor"]
    assert order == ["on_chat_resume"]
    assert ends.scopes[0].live is True
    # The rejoined run is the session's background work again: shown as
    # running with the composer open, and over when it is.
    indicators = [
        (f["running"], f.get("accepting", True))
        for f in replay + frames
        if f["t"] == "task.indicator"
    ]
    assert (True, True) in indicators
    assert indicators[-1] == (False, True)


def test_a_cold_resume_finishes_a_run_that_ended_while_nobody_was_there(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    """No webhook configured on the run: the resume is the road that finishes it."""
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = cl.AgentGraph("hello", recursion_limit=25, background=True)
    graph.on_end(ends)
    seen_by_resume: List[int] = []

    async def on_message(msg: cl.Message) -> None:
        await graph.run(human(msg.content))
        await cl.Message(content=DONE).send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        # Settled before the hook: on_end has already run.
        seen_by_resume.append(len(ends.runs))
        # The engine's record is not the application's: not in user_session.
        seen_by_resume.append(cl.user_session.get("__agent_runs"))

    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume
    release = threading.Event()
    fake.script = lambda run: [
        Checkpoint(),
        WaitFor(release),
        Say("done meanwhile", id="m-mean"),
    ]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            turn(ws, "go")
            reap_soon(app)
        reaped(app, thread_id)
        release.set()
        fake.wait_for(lambda: fake.runs[fake.run_ids()[0]].ended)
        with client.websocket_connect("/ws") as ws:
            open_session(ws, threadId=thread_id)
            frames = read_for(ws, lambda f: said(f, "done meanwhile"))
            wait_until(lambda: len(ends.runs) == 1)
        detail = wait_for_thread(
            db_url,
            thread_id,
            lambda d: any(s.output == "done meanwhile" for s in d.steps),
        )

    assert seen_by_resume == [1, None]
    assert outputs(frames).count("done meanwhile") == 1
    assert [s.output for s in detail.steps].count("done meanwhile") == 1


def test_retry_by_hand_continues_from_the_checkpoint_and_says_why_it_will_not(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = cl.AgentGraph("hello", recursion_limit=25, auto_retries=0, max_retries=1)
    graph.on_end(ends)
    refusals: List[str] = []
    vetoes: List[str] = []

    @graph.on_retry
    async def _(run: cl.AgentRun) -> Any:
        return "not today" if vetoes else True

    async def on_message(msg: cl.Message) -> None:
        try:
            if msg.content == "retry":
                await graph.retry()
            else:
                await graph.run(human(msg.content))
        except cl.AgentRetryRefused as refused:
            refusals.append(refused.reason)
        await cl.Message(content=DONE).send()

    test_config.code.on_message = on_message

    def script(run: FakeRun) -> list:
        if run.metadata.get("chainlit_retry"):
            return [Say("second time lucky", id="m-2")]
        return [Checkpoint(), Fail("flaky")]

    fake.script = script
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            turn(ws, "retry")  # nothing ran yet
            turn(ws, "go")
            vetoes.append("on")
            turn(ws, "retry")  # the application says no
            vetoes.clear()
            frames = turn(ws, "retry")
            turn(ws, "retry")  # past max_retries

    assert refusals == ["no_run", "vetoed", "ceiling"]
    assert "second time lucky" in outputs(frames)
    first, second = fake.run_ids()
    assert fake.runs[second].body.get("input") is None
    assert [(r.run_id, r.status) for r in ends.runs] == [
        (first, "error"),
        (second, "success"),
    ]


def test_a_question_left_unanswered_is_closed_by_the_next_message(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    """The person writes instead of answering: the old run never reports a turn."""
    seed_user(db_url, ALICE)
    ends = Ends()
    declare(test_config, ends)

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        return None

    test_config.code.on_chat_resume = on_chat_resume

    def script(run: FakeRun) -> list:
        if run.input_text == "first":
            return [Ask("which one?", id="int-x")]
        return [Say("fresh start", id="m-fresh")]

    fake.script = script
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            turn(ws, "first")
            turn(ws, "something else")
            reap_soon(app)
        reaped(app, thread_id)
        with client.websocket_connect("/ws") as ws:
            open_session(ws, threadId=thread_id)
        detail = wait_for_thread(db_url, thread_id, lambda d: True)

    first, second = fake.run_ids()
    assert [r.run_id for r in ends.runs] == [second]
    entry = detail.metadata["__agent_runs"]["hello"]["runs"][first]
    assert (entry["finalized"], entry["superseded"], entry["cancelReason"]) == (
        True,
        True,
        "abandoned",
    )


def test_a_cold_resume_asks_a_pending_question_again_after_on_chat_resume(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = cl.AgentGraph("hello", recursion_limit=25)
    graph.on_end(ends)
    order: List[str] = []
    answers: List[Any] = []

    @graph.on_interrupt
    async def _(interrupts: List[cl.AgentInterrupt]) -> Any:
        order.append("on_interrupt")
        # Not answered in the first session: the tab closes on the question.
        return answers.pop() if answers else None

    async def on_message(msg: cl.Message) -> None:
        await graph.run(human(msg.content))
        await cl.Message(content=DONE).send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        order.append("on_chat_resume")
        answers.append("blue")

    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume

    def script(run: FakeRun) -> list:
        if run.body.get("command"):
            return [Say("blue it is", id="m-blue")]
        return [Ask("which colour?", id="int-c")]

    fake.script = script
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            turn(ws, "paint it")
            reap_soon(app)
        reaped(app, thread_id)
        with client.websocket_connect("/ws") as ws:
            open_session(ws, threadId=thread_id)
            frames = read_for(ws, lambda f: said(f, "blue it is"))
            wait_until(lambda: len(ends.runs) == 1)

    assert order == ["on_interrupt", "on_chat_resume", "on_interrupt"]
    second = fake.run_ids()[1]
    assert fake.runs[second].body["command"] == {"resume": {"int-c": "blue"}}
    assert [r.run_id for r in ends.runs] == [second]
    assert outputs(frames).count("blue it is") == 1


def test_the_webhook_leaves_a_run_that_ended_on_a_question_waiting(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = cl.AgentGraph("hello", recursion_limit=25, background=True)
    graph.on_end(ends)

    async def on_message(msg: cl.Message) -> None:
        await graph.run(human(msg.content))
        await cl.Message(content=DONE).send()

    test_config.code.on_message = on_message
    release = threading.Event()
    fake.script = lambda run: [
        Checkpoint(),
        WaitFor(release),
        Ask("still there?", id="int-w"),
    ]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            turn(ws, "go")
            reap_soon(app)
        reaped(app, thread_id)
        release.set()
        fake.wait_for(lambda: fake.runs[fake.run_ids()[0]].ended)
        response = client.post(
            "/agent-server/webhook",
            json=fake.webhook_body(fake.runs[fake.run_ids()[0]]),
            headers={"X-Chainlit-Webhook-Token": TOKEN},
        )
        detail = wait_for_thread(
            db_url,
            thread_id,
            lambda d: (
                (d.metadata or {})
                .get("__agent_runs", {})
                .get("hello", {})
                .get("runs", {})
                .get(fake.run_ids()[0], {})
                .get("status")
                == "waiting"
            ),
        )

    assert response.json()["result"] == "waiting"
    assert ends.runs == []
    entry = detail.metadata["__agent_runs"]["hello"]["runs"][fake.run_ids()[0]]
    assert entry.get("finalized", False) is False


def test_an_on_end_that_raises_gives_the_run_back_to_the_next_webhook(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    """A 500 is what makes the server retry; the retry must find the run unclaimed."""
    seed_user(db_url, ALICE)
    calls: List[str] = []
    graph = cl.AgentGraph("hello", recursion_limit=25, background=True)

    @graph.on_end
    async def _(run: cl.AgentRun, scope: Any) -> None:
        calls.append(run.status)
        if len(calls) == 1:
            raise RuntimeError("the billing call failed")

    async def on_message(msg: cl.Message) -> None:
        await graph.run(human(msg.content))
        await cl.Message(content=DONE).send()

    test_config.code.on_message = on_message
    release = threading.Event()
    fake.script = lambda run: [Checkpoint(), WaitFor(release), Say("done", id="m-done")]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            turn(ws, "go")
            reap_soon(app)
        reaped(app, thread_id)
        release.set()
        fake.wait_for(lambda: fake.runs[fake.run_ids()[0]].ended)
        body = fake.webhook_body(fake.runs[fake.run_ids()[0]])
        headers = {"X-Chainlit-Webhook-Token": TOKEN}
        results = [
            client.post("/agent-server/webhook", json=body, headers=headers)
            for _ in range(3)
        ]

    assert [r.status_code for r in results] == [500, 200, 200]
    assert [r.json()["result"] for r in results] == ["failed", "finalized", "duplicate"]
    assert calls == ["success", "success"]


def test_a_stateless_graph_runs_in_a_thread_of_its_own_and_stop_reaches_it(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    declare(test_config, ends, thread=cl.AgentThread.stateless())

    def script(run: FakeRun) -> list:
        if run.input_text == "wait":
            return [
                Emit(
                    "custom",
                    {
                        "chainlit": {
                            "t": "step",
                            "id": "w",
                            "name": "working",
                            "status": "running",
                        }
                    },
                ),
                Hang(),
            ]
        return [Say(f"once: {run.input_text}", id=f"m-{run.input_text}")]

    fake.script = script
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            frames = turn(ws, "hi")
            ws.send_text(message("wait"))
            read_for(
                ws,
                lambda f: (
                    f["t"] == "step.upsert" and f["step"].get("name") == "working"
                ),
            )
            ws.send_text(json.dumps({"t": "stop"}))
            wait_until(lambda: len(ends.runs) == 2)

    assert "once: hi" in outputs(frames)
    # No thread of the conversation's on the server, and none created for it.
    assert thread_id not in fake.threads
    assert not fake.seen("POST", "/threads")
    first, second = fake.run_ids()
    assert fake.runs[first].thread_id != fake.runs[second].thread_id
    [cancel] = fake.seen("POST", "/cancel")
    assert f"/threads/{fake.runs[second].thread_id}/runs/{second}/" in cancel.path
    assert [(r.status, r.stopped) for r in ends.runs] == [
        ("success", False),
        ("interrupted", True),
    ]


def test_several_interrupts_in_one_superstep_are_answered_by_id(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = declare(test_config, ends)
    seen: List[List[str]] = []

    @graph.on_interrupt
    async def _(interrupts: List[cl.AgentInterrupt]) -> Any:
        seen.append([i.id for i in interrupts])
        return {i.id: f"answer to {i.value}" for i in interrupts}

    def script(run: FakeRun) -> list:
        if run.body.get("command"):
            return [Say("both answered", id="m-both")]
        return [AskMany({"int-a": "size", "int-b": "colour"})]

    fake.script = script
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            frames = turn(ws, "go")

    assert seen == [["int-a", "int-b"]]
    second = fake.run_ids()[1]
    assert fake.runs[second].body["command"] == {
        "resume": {"int-a": "answer to size", "int-b": "answer to colour"}
    }
    assert "both answered" in outputs(frames)
    assert len(ends.runs) == 1


def test_a_derived_graph_runs_on_a_server_thread_of_its_own_key(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    ends = Ends()
    declare(test_config, ends, thread=cl.AgentThread.derived("search"))
    fake.script = lambda run: [Say(f"hello, {run.input_text}", id="m-d")]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            turn(ws, "one")
            turn(ws, "two")

    derived = cl.AgentThread.derived("search").server_thread(thread_id)
    assert derived not in (None, thread_id)
    # Created once, under the derived id, and both turns run on it.
    [create] = fake.seen("POST", "/threads")
    assert create.body["thread_id"] == derived
    assert {fake.runs[r].thread_id for r in fake.run_ids()} == {derived}
    assert [r.server_thread for r in ends.runs] == [derived, derived]


def test_in_debug_context_keys_the_graph_does_not_declare_are_warned_about(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The server drops an undeclared key silently; the engine says so once."""
    from chainlit.agent_server import engine

    seed_user(db_url, ALICE)
    monkeypatch.setattr(test_config.run, "debug", True)
    warned: List[Any] = []
    monkeypatch.setattr(
        engine.logger, "warning", lambda msg, *args: warned.append(args)
    )
    graph = declare(test_config, Ends())

    @graph.context
    async def _(ref: cl.ThreadRef) -> Dict[str, Any]:
        return {"tenant": "t-1"}

    fake.script = lambda run: [Say("ok", id=f"m-{run.input_text}")]
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            turn(ws, "one")
            turn(ws, "two")

    assert [args for args in warned if args and args[0] == "hello"] == [
        ("hello", ["tenant"])
    ]
    # Resolved by name to the graph's assistant, as /schemas wants an id.
    [search] = fake.seen("POST", "/assistants/search")
    assert search.body["graph_id"] == "hello"


def test_a_resume_finishes_a_run_the_server_no_longer_has_as_failed(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    """A stateless run, a TTL, a fresh deployment: a 404 is an ending, not a spinner."""
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = cl.AgentGraph("hello", recursion_limit=25, background=True)
    graph.on_end(ends)

    async def on_message(msg: cl.Message) -> None:
        await graph.run(human(msg.content))
        await cl.Message(content=DONE).send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        return None

    test_config.code.on_message = on_message
    test_config.code.on_chat_resume = on_chat_resume
    release = threading.Event()
    fake.script = lambda run: [Checkpoint(), WaitFor(release), Say("lost", id="m-l")]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = open_session(ws)[0]["threadId"]
            turn(ws, "go")
            reap_soon(app)
        reaped(app, thread_id)
        release.set()
        run_id = fake.run_ids()[0]
        fake.wait_for(lambda: fake.runs[run_id].ended)
        del fake.runs[run_id]
        with client.websocket_connect("/ws") as ws:
            open_session(ws, threadId=thread_id)
            wait_until(lambda: len(ends.runs) == 1)
        detail = wait_for_thread(
            db_url,
            thread_id,
            lambda d: (
                (d.metadata or {})
                .get("__agent_runs", {})
                .get("hello", {})
                .get("runs", {})
                .get(run_id, {})
                .get("finalized")
                is True
            ),
        )

    [run] = ends.runs
    assert (run.run_id, run.status) == (run_id, "error")
    assert run.error == "the Agent Server no longer has this run"
    assert detail.metadata["__agent_runs"]["hello"]["runs"][run_id]["status"] == "error"


# ------------------------------------------------------------ feed journal


def press(client: Any, session_id: str, **action: Any) -> None:
    response = client.post(
        "/project/action", json={"sessionId": session_id, "action": action}
    )
    assert response.status_code == 200, response.text


def told(request: Any) -> List[tuple]:
    """A run's input as ``(type, name, content)``, the person's own message last."""
    return [
        (m.get("type"), m.get("name"), m.get("content"))
        for m in request.body["input"]["messages"]
    ]


def test_what_the_feed_showed_and_the_clicks_go_into_the_next_run_once(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    """A search the app ran by itself, a click, an empty result: the model is told.

    The thread 5ef2c8f7 in small: the person sends a photo, the app searches
    without the model, the person presses «more» and the app answers that
    there is nothing. Then the person writes. The model must know all of it,
    and on the turn after must not be told it again -- across a cold resume
    too, where the transcript is rebuilt from storage.
    """
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = cl.AgentGraph(
        "hello", recursion_limit=25, background=False, feed=cl.FeedLabels()
    )
    graph.on_end(ends)
    graph.feed_here(lambda: True)

    async def on_message(msg: cl.Message) -> None:
        if msg.content == "photo":
            await cl.Message(
                content="found 20",
                actions=[cl.Action(name="more", label="20 more", id=f"more-{msg.id}")],
            ).send()
            return
        await graph.run(human(msg.content))
        await cl.Message(content=DONE).send()

    async def more(action: cl.Action) -> None:
        await cl.Message(content="checked 20, nothing like it").send()

    # Through the decorator: the turn it opens is what tells the engine
    # which message a run was started with.
    cl.on_message(on_message)
    test_config.code.action_callbacks["more"] = more

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        return None

    test_config.code.on_chat_resume = on_chat_resume
    fake.script = lambda run: [Say(f"re: {run.input_text}", id=f"m-{run.run_id}")]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            ready = ready_of(open_session(ws))
            thread_id = ready["threadId"]
            turn(ws, "photo", until="found 20")
            press(
                client, ready["sessionId"], name="more", id="click-1", label="20 more"
            )
            read_for(ws, lambda f: said(f, "checked 20, nothing like it"))
            turn(ws, "by text then")
            turn(ws, "and now")
            reap_soon(app)
        reaped(app, thread_id)
        with client.websocket_connect("/ws") as ws:
            ready = ready_of(open_session(ws, threadId=thread_id))
            press(
                client, ready["sessionId"], name="more", id="click-2", label="20 more"
            )
            read_for(ws, lambda f: said(f, "checked 20, nothing like it"))
            turn(ws, "after the resume")

    first, second, third = fake.seen("POST", "/runs/stream")
    assert told(first) == [
        ("human", None, "photo"),
        ("ai", "app", "found 20\n[buttons: «20 more»]"),
        ("human", "click", "[clicked: «20 more»]"),
        ("ai", "app", "checked 20, nothing like it"),
        ("human", None, "by text then"),
    ]
    ids = [m.get("id") for m in first.body["input"]["messages"][:-1]]
    # A press has an id of its own (the button's would merge two presses).
    assert ids[2].startswith("click:")
    assert ids[2] != "click:click-1"
    assert all(i.startswith("feed:") for i in ids[:2] + ids[3:])
    # The model's own reply is not told back; the app's line after the run is.
    assert told(second) == [("ai", "app", DONE), ("human", None, "and now")]
    # After a cold resume: the click held in storage, nothing old again.
    assert told(third) == [
        ("ai", "app", DONE),
        ("human", "click", "[clicked: «20 more»]"),
        ("ai", "app", "checked 20, nothing like it"),
        ("human", None, "after the resume"),
    ]


def test_the_application_rewords_or_drops_a_journal_line(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    graph = cl.AgentGraph(
        "hello",
        recursion_limit=25,
        background=False,
        feed=cl.FeedLabels(clicked="[нажал: «{label}»]"),
    )
    graph.feed_here(lambda: True)

    @graph.feed_entry
    async def _(entry: cl.FeedEntry) -> Any:
        if entry.kind == "app" and entry.text.startswith("limit"):
            return None
        if entry.click is not None and not entry.click.label:
            return dataclasses.replace(entry, text=f"[отметил: {entry.click.name}]")
        return entry

    async def on_message(msg: cl.Message) -> None:
        if msg.content == "go":
            await graph.run(human(msg.content))
            return
        await cl.Message(content=msg.content).send()

    async def mark(action: cl.Action) -> None:
        return None

    # Through the decorator: the turn it opens is what tells the engine
    # which message a run was started with.
    cl.on_message(on_message)
    test_config.code.action_callbacks["mark"] = mark
    fake.script = lambda run: [Say("ok", id=f"m-{run.run_id}")]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            ready = ready_of(open_session(ws))
            turn(ws, "limit reached", until="limit reached")
            press(client, ready["sessionId"], name="mark", id="m-1")
            press(client, ready["sessionId"], name="mark", id="m-2", label="Shortlist")
            turn(ws, "go", until="ok")

    [request] = fake.seen("POST", "/runs/stream")
    assert [c for _, _, c in told(request)] == [
        "limit reached",
        "[отметил: mark]",
        "[нажал: «Shortlist»]",
        "go",
    ]


def test_a_button_pressed_twice_is_told_twice(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    """«20 more» under one message, pressed, a turn, pressed again: both presses told."""
    seed_user(db_url, ALICE)
    graph = cl.AgentGraph(
        "hello", recursion_limit=25, background=False, feed=cl.FeedLabels()
    )
    graph.feed_here(lambda: True)

    async def on_message(msg: cl.Message) -> None:
        await graph.run(human(msg.content))

    async def more(action: cl.Action) -> None:
        return None

    cl.on_message(on_message)
    test_config.code.action_callbacks["more"] = more
    fake.script = lambda run: [Say("ok", id=f"m-{run.run_id}")]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            ready = ready_of(open_session(ws))
            press(client, ready["sessionId"], name="more", id="btn", label="20 more")
            turn(ws, "one", until="ok")
            press(client, ready["sessionId"], name="more", id="btn", label="20 more")
            turn(ws, "two", until="ok")

    first, second = fake.seen("POST", "/runs/stream")
    assert [c for _, _, c in told(first)] == ["[clicked: «20 more»]", "one"]
    assert [c for _, _, c in told(second)][-2:] == ["[clicked: «20 more»]", "two"]
    ids = {
        first.body["input"]["messages"][0]["id"],
        second.body["input"]["messages"][-2]["id"],
    }
    assert len(ids) == 2


def test_the_journal_moves_on_the_runs_first_checkpoint_not_its_creation(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    """A run created and failed before its first checkpoint kept nothing: the
    next run is told the same lines again, under the same ids."""
    seed_user(db_url, ALICE)
    graph = cl.AgentGraph(
        "hello",
        recursion_limit=25,
        background=False,
        feed=cl.FeedLabels(),
        auto_retries=0,
    )
    graph.feed_here(lambda: True)

    async def on_message(msg: cl.Message) -> None:
        if msg.content == "note":
            await cl.Message(content="a line of the app").send()
            return
        await graph.run(human(msg.content))
        await cl.Message(content=DONE).send()

    cl.on_message(on_message)
    fake.script = lambda run: (
        [Fail("down")]
        if run.input_text == "first"
        else [Say("ok", id=f"m-{run.run_id}")]
    )

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            turn(ws, "note", until="a line of the app")
            turn(ws, "first")
            turn(ws, "second")

    first, second = fake.seen("POST", "/runs/stream")
    [line_id] = [
        m["id"]
        for m in first.body["input"]["messages"]
        if m.get("content") == "a line of the app"
    ]
    assert line_id in [m.get("id") for m in second.body["input"]["messages"]]


def test_what_a_runs_operation_draws_is_never_told_back(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    """An operation draws for the run through ``in_thread(graph=...)`` -- in
    no turn here (a run started by a retry, a closed tab): it is the run's
    tool output, so the journal does not tell it as the app's line."""
    seed_user(db_url, ALICE)
    graph = cl.AgentGraph(
        "hello", recursion_limit=25, background=False, feed=cl.FeedLabels()
    )

    async def on_message(msg: cl.Message) -> None:
        if msg.content == "op":
            thread_id = cl.context.session.thread_id or ""
            async with cl.host.in_thread(thread_id, graph="hello"):
                await cl.Message(content="found 20 for the model").send()
            await cl.Message(content="the app alone").send()
            return
        await graph.run(human(msg.content))

    cl.on_message(on_message)
    fake.script = lambda run: [Say("ok", id=f"m-{run.run_id}")]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            turn(ws, "op", until="the app alone")
            turn(ws, "go", until="ok")

    [request] = fake.seen("POST", "/runs/stream")
    assert [c for _, _, c in told(request)] == ["op", "the app alone", "go"]


def test_a_click_is_held_only_where_the_graph_answers_and_its_label_is_cut(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    seed_user(db_url, ALICE)
    here = {"on": False}
    graph = cl.AgentGraph(
        "hello", recursion_limit=25, background=False, feed=cl.FeedLabels()
    )
    graph.feed_here(lambda: here["on"])

    async def on_message(msg: cl.Message) -> None:
        await graph.run(human(msg.content))

    async def mark(action: cl.Action) -> None:
        return None

    cl.on_message(on_message)
    test_config.code.action_callbacks["mark"] = mark
    fake.script = lambda run: [Say("ok", id=f"m-{run.run_id}")]

    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            ready = ready_of(open_session(ws))
            press(client, ready["sessionId"], name="mark", id="a", label="not here")
            here["on"] = True
            press(client, ready["sessionId"], name="mark", id="b", label="x" * 300)
            turn(ws, "go", until="ok")

    [request] = fake.seen("POST", "/runs/stream")
    [click_line, _go] = [c for _, _, c in told(request)]
    assert "not here" not in click_line
    assert click_line == "[clicked: «" + "x" * 80 + "»]"


# ------------------------------------------- feed re-check 24.12 (Fable)


def test_a_press_between_the_input_and_the_checkpoint_is_told_next_time_alone(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """c1 is told to run 1; c2 of the same button comes before run 1's first
    checkpoint and merges into c1. Run 1 subtracts the one press it was told:
    the next input tells c2 alone, under an id of its own -- though c1 was
    pressed longer than the cursor's lag before."""
    from datetime import UTC, datetime, timedelta

    from chainlit.agent_server import engine
    from chainlit.agent_server.feed import LAG

    seed_user(db_url, ALICE)
    graph = cl.AgentGraph(
        "hello", recursion_limit=25, background=False, feed=cl.FeedLabels()
    )
    graph.feed_here(lambda: True)
    clock = {"at": datetime(2026, 12, 24, 10, tzinfo=UTC)}
    monkeypatch.setattr(engine, "utc_now", lambda: clock["at"].isoformat())
    inputs: List[List[Dict[str, Any]]] = []

    async def on_message(msg: cl.Message) -> None:
        session = cl.context.session
        new = {"id": "btn", "name": "new", "label": "New search · 5 credits"}
        engine.record_click(session, new)
        clock["at"] += timedelta(seconds=LAG + 300)
        sent, cursor, told_1 = await engine.feed_input(graph, human("one"))
        assert sent is not None
        inputs.append(list(sent["messages"]))
        clock["at"] += timedelta(seconds=1)
        engine.record_click(session, new)
        rs = engine._RunState(thread_id=session.thread_id or "", server_thread=None)
        rs.feed, rs.told = cursor, told_1
        engine._apply_feed(graph, rs, session)
        clock["at"] += timedelta(seconds=100)
        sent, _, _ = await engine.feed_input(graph, human("two"))
        assert sent is not None
        inputs.append(list(sent["messages"]))
        await cl.Message(content=DONE).send()

    cl.on_message(on_message)
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            turn(ws, "go")

    first, second = inputs
    clicks_1 = [m for m in first if m.get("name") == "click"]
    clicks_2 = [m for m in second if m.get("name") == "click"]
    assert [m["content"] for m in clicks_1] == ["[clicked: «New search · 5 credits»]"]
    assert [m["content"] for m in clicks_2] == ["[clicked: «New search · 5 credits»]"]
    assert clicks_2[0]["id"] != clicks_1[0]["id"]


def test_a_retry_applies_what_the_failed_run_told_once_it_has_a_checkpoint(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    """Run 1 is told a line and fails before its first update; its retry
    continues the input and reaches one: the next run is not told the line
    again. A retry that ends without an update of its own applies nothing."""
    seed_user(db_url, ALICE)
    graph = cl.AgentGraph(
        "hello",
        recursion_limit=25,
        background=False,
        feed=cl.FeedLabels(),
        auto_retries=1,
    )
    graph.feed_here(lambda: True)

    async def on_message(msg: cl.Message) -> None:
        if msg.content.startswith("note"):
            await cl.Message(content=f"line {msg.content}").send()
            return
        await graph.run(human(msg.content))
        await cl.Message(content=DONE).send()

    def script(run: FakeRun) -> list:
        retry = run.metadata.get("chainlit_retry")
        if retry and run.metadata.get("chainlit_origin") in quiet:
            return []
        if retry:
            return [Say("recovered", id=f"m-{run.run_id}")]
        if run.input_text in ("first", "third"):
            if run.input_text == "third":
                quiet.add(run.run_id)
            return [Checkpoint(), Fail("model timed out")]
        return [Say("ok", id=f"m-{run.run_id}")]

    quiet: set = set()
    cl.on_message(on_message)
    fake.script = script
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            open_session(ws)
            turn(ws, "note-a", until="line note-a")
            turn(ws, "first")
            turn(ws, "second")
            turn(ws, "note-b", until="line note-b")
            turn(ws, "third")
            turn(ws, "fourth")

    first, second, third, fourth = [
        r for r in fake.seen("POST", "/runs/stream") if r.body.get("input")
    ]
    assert "line note-a" in [c for _, _, c in told(first)]
    assert "line note-a" not in [c for _, _, c in told(second)]
    assert "line note-b" in [c for _, _, c in told(third)]
    # The quiet retry checkpointed nothing of its own: told again.
    assert "line note-b" in [c for _, _, c in told(fourth)]


def test_a_redraw_survives_a_cold_resume_and_a_faded_button_is_not_offered(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«Checked 20» told to run 1, redrawn as «Checked 40» with its button
    faded and updated once more with the same text by a fresh object; the
    thread is resumed cold. The next run gets the new text --
    the time of the redraw came back with the row -- and no faded button."""
    from chainlit.agent_server import feed

    monkeypatch.setattr(feed, "LAG", 0)
    seed_user(db_url, ALICE)
    graph = cl.AgentGraph(
        "hello", recursion_limit=25, background=False, feed=cl.FeedLabels()
    )
    graph.feed_here(lambda: True)
    drawn: Dict[str, cl.Message] = {}

    async def on_message(msg: cl.Message) -> None:
        if msg.content == "draw":
            line = cl.Message(
                content="Checked 20",
                actions=[cl.Action(name="more", label="20 more", id="more-1")],
            )
            await line.send()
            drawn["line"] = line
            return
        if msg.content == "redraw":
            line = drawn["line"]
            line.content = "Checked 40"
            await line.update()
            action = line.actions[0]
            action.disabled = True
            await action.send(for_id=line.id)
            # The same text again from an object rebuilt by id (a wait
            # ended, buttons re-attached): the time of the redraw stays.
            await cl.Message(id=line.id, content="Checked 40").update()
            await cl.Message(content=DONE).send()
            return
        await graph.run(human(msg.content))
        await cl.Message(content=DONE).send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        return None

    cl.on_message(on_message)
    test_config.code.on_chat_resume = on_chat_resume
    fake.script = lambda run: [Say("ok", id=f"m-{run.run_id}")]
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            ready = ready_of(open_session(ws))
            thread_id = ready["threadId"]
            turn(ws, "draw", until="Checked 20")
            turn(ws, "first")
            time.sleep(0.01)
            turn(ws, "redraw")
            reap_soon(app)
        reaped(app, thread_id)
        with client.websocket_connect("/ws") as ws:
            open_session(ws, threadId=thread_id)
            turn(ws, "after the resume")

    first, second = fake.seen("POST", "/runs/stream")
    assert "Checked 20\n[buttons: «20 more»]" in [c for _, _, c in told(first)]
    assert "Checked 40" in [c for _, _, c in told(second)]


def test_a_run_rejoined_after_a_cold_resume_applies_what_it_was_told(
    app: ChainlitPlugin,
    test_config: Any,
    auth: ChainlitAuth,  # noqa: F811
    db_url: str,  # noqa: F811
    fake: FakeAgentServer,
) -> None:
    """Run 1 is told a line and is still going when the session ends. The
    resume rejoins it; what it told comes back from its record and is
    applied on its update there: the next run is not told the line again."""
    seed_user(db_url, ALICE)
    ends = Ends()
    graph = cl.AgentGraph(
        "hello", recursion_limit=25, background=True, feed=cl.FeedLabels()
    )
    graph.on_end(ends)
    graph.feed_here(lambda: True)

    async def on_message(msg: cl.Message) -> None:
        if msg.content == "note":
            await cl.Message(content="a line of the app").send()
            return
        await graph.run(human(msg.content))
        await cl.Message(content=DONE).send()

    async def on_chat_resume(thread: Dict[str, Any]) -> None:
        return None

    cl.on_message(on_message)
    test_config.code.on_chat_resume = on_chat_resume
    release = threading.Event()
    fake.script = lambda run: (
        [WaitFor(release), Say("first done", id=f"m-{run.run_id}")]
        if run.input_text == "first"
        else [Say("ok", id=f"m-{run.run_id}")]
    )
    with create_test_client(plugins=[app]) as client:
        login(client, auth, ALICE)
        with client.websocket_connect("/ws") as ws:
            thread_id = ready_of(open_session(ws))["threadId"]
            turn(ws, "note", until="a line of the app")
            turn(ws, "first")
            reap_soon(app)
        reaped(app, thread_id)
        with client.websocket_connect("/ws") as ws:
            open_session(ws, threadId=thread_id)
            release.set()
            read_for(ws, lambda f: said(f, "first done"))
            fake.wait_for(lambda: len(ends.runs) == 1)
            turn(ws, "second")

    first, second = fake.seen("POST", "/runs/stream")
    assert "a line of the app" in [c for _, _, c in told(first)]
    assert "a line of the app" not in [c for _, _, c in told(second)]
