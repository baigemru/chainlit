"""An artifact's card in the feed: one per artifact, updated where it stands.

The card is a step the engine makes on the first ``upsert(card=...)`` and
remembers on the node (``card_step``); the card's data travels in
``artifacts.state``. So after the first call every update is a state frame
and nothing else -- no second step, no step update, no element. These cases
pin that, the bounds a card is held to, and what the row and the transcript
keep of the card for the readers that have no tree.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, List
from unittest.mock import Mock

import msgspec
import pytest
import pytest_asyncio

import chainlit as cl
from chainlit.chat_context import chat_context
from chainlit.persistence.records import ARTIFACT_STEP_KEY
from chainlit.persistence.writer import (
    DeleteStep,
    SaveStep,
    SessionWriter,
    WriterRegistry,
)
from chainlit.protocol.server import (
    ArtifactsState as ArtifactsFrame,
    StepDelete,
    StepUpdate,
    StepUpsert,
)
from chainlit.ws.session import Session
from tests.conftest import bind_context


@pytest_asyncio.fixture
async def ctx(session: Session) -> Any:
    async with bind_context(session) as bound:
        await cl.Artifacts.upsert_topic("T1", "Phone")
        yield bound


@pytest.fixture
def writer(session: Session) -> SessionWriter:
    writer = SessionWriter(
        Mock(storage=None),
        session.thread_id or "",
        registry=WriterRegistry(),
        hold_until_interaction=True,
    )
    session.writer = writer
    return writer


def wire(session: Session) -> List[Any]:
    return list(session.outbound.pending_frames)


def card_steps(session: Session) -> List[StepUpsert]:
    return [
        f
        for f in wire(session)
        if isinstance(f, StepUpsert) and f.step.artifact is not None
    ]


def saves(writer: SessionWriter) -> List[Any]:
    return [op.record for op in writer.held if isinstance(op, SaveStep)]


RUNNING = cl.ArtifactCard(
    kind_label="Photo search", progress=0.1, progress_text="Searching"
)
READY = cl.ArtifactCard(
    kind_label="Photo search",
    facts=[cl.ArtifactFact("cards", "20"), cl.ArtifactFact("prices", "¥410-980")],
    thumbs=[cl.ArtifactThumb(url="/public/thumbs/phone-1.svg", price="¥410")],
    more=16,
    actions=[
        cl.Action(name="shortlist", label="Build a shortlist", payload={"aid": "A1"})  # type: ignore[list-item]
    ],
)


async def test_the_first_card_is_one_step_after_the_state_frame(
    ctx: Any, session: Session, writer: SessionWriter
) -> None:
    await cl.Artifacts.upsert(
        "A1", topic="T1", kind="search_photo", title="Phone", card=RUNNING
    )

    [step] = card_steps(session)
    node = session.artifacts.node("A1")
    assert node is not None
    assert node.card_step == step.step.id
    assert step.step.artifact == "A1"
    assert step.step.type == "assistant_message"
    assert step.step.output == "A1 · Photo search · Phone"
    # The node is on the client before the step that looks it up.
    kinds = [type(f) for f in wire(session)]
    assert kinds.index(ArtifactsFrame, 1) < kinds.index(StepUpsert)
    frame = [f for f in wire(session) if isinstance(f, ArtifactsFrame)][-1]
    assert frame.artifacts[0].card_step == step.step.id

    # The row carries the mark, not the wire field, and no card data.
    [row] = saves(writer)
    assert row.id == step.step.id
    assert row.metadata == {ARTIFACT_STEP_KEY: "A1"}


async def test_every_later_upsert_is_a_state_frame_and_nothing_else(
    ctx: Any, session: Session
) -> None:
    await cl.Artifacts.upsert(
        "A1", topic="T1", kind="search_photo", title="Phone", card=RUNNING
    )
    mark = len(wire(session))

    await cl.Artifacts.upsert(
        "A1",
        topic="T1",
        kind="search_photo",
        title="Phone",
        status="ready",
        summary="20 cards, ¥410-980",
        badge="20",
        card=READY,
    )
    await cl.Artifacts.upsert(
        "A1", topic="T1", kind="search_photo", title="Phone", status="ready"
    )

    later = wire(session)[mark:]
    assert [type(f) for f in later] == [ArtifactsFrame, ArtifactsFrame]
    assert not any(isinstance(f, (StepUpsert, StepUpdate)) for f in later)
    assert len(card_steps(session)) == 1
    # ``card=None`` kept the card.
    node = session.artifacts.node("A1")
    assert node is not None
    assert node.card is not None
    assert [fact.value for fact in node.card.facts] == ["20", "¥410-980"]
    assert node.card.actions[0].payload == {"aid": "A1"}


async def test_a_card_added_later_is_still_one_step(ctx: Any, session: Session) -> None:
    await cl.Artifacts.upsert("A1", topic="T1", kind="search_photo", title="Phone")
    assert card_steps(session) == []
    await cl.Artifacts.upsert(
        "A1", topic="T1", kind="search_photo", title="Phone", card=RUNNING
    )
    await cl.Artifacts.upsert(
        "A1", topic="T1", kind="search_photo", title="Phone", card=READY
    )
    assert len(card_steps(session)) == 1


async def test_the_plain_text_follows_the_card_without_a_frame(
    ctx: Any, session: Session, writer: SessionWriter
) -> None:
    """What a reload, a shared link and the history search read.

    Left at the first upsert it would say "running" forever; rewritten with a
    frame it would cost the live client a step update it ignores.
    """
    await cl.Artifacts.upsert(
        "A1", topic="T1", kind="search_photo", title="Phone", card=RUNNING
    )
    step_id = card_steps(session)[0].step.id
    await cl.Artifacts.upsert(
        "A1",
        topic="T1",
        kind="search_photo",
        title="Phone",
        status="ready",
        summary="20 cards",
        card=READY,
    )

    [entry] = [e for e in session.transcript if e.step.id == step_id]
    assert entry.step.output == "A1 · Photo search · Phone — 20 cards"
    assert entry.step.artifact == "A1"
    rows = [row for row in saves(writer) if row.id == step_id]
    assert [row.output for row in rows] == [
        "A1 · Photo search · Phone",
        "A1 · Photo search · Phone — 20 cards",
    ]
    # Every write carries the mark: the step upsert overwrites metadata whole.
    assert all(row.metadata == {ARTIFACT_STEP_KEY: "A1"} for row in rows)


@pytest.mark.parametrize(
    "card",
    [
        cl.ArtifactCard(facts=[cl.ArtifactFact("a", "1")] * 5),
        cl.ArtifactCard(thumbs=[cl.ArtifactThumb(url="/x.svg")] * 5),
        cl.ArtifactCard(actions=[cl.Action(name="a")] * 4),  # type: ignore[list-item]
        cl.ArtifactCard(progress=1.01),
        cl.ArtifactCard(thumbs=[cl.ArtifactThumb(url="data:image/svg+xml,<svg/>")]),
    ],
)
async def test_a_card_past_its_bounds_is_refused_before_anything_moves(
    ctx: Any, session: Session, card: cl.ArtifactCard
) -> None:
    mark = len(wire(session))
    with pytest.raises(ValueError, match=r"card|progress|data:"):
        await cl.Artifacts.upsert("A1", topic="T1", kind="k", title="x", card=card)
    assert wire(session)[mark:] == []
    assert session.artifacts.node("A1") is None


async def test_removing_the_artifact_takes_its_card_away(
    ctx: Any, session: Session, writer: SessionWriter
) -> None:
    await cl.Artifacts.upsert("A1", topic="T1", kind="k", title="x", card=RUNNING)
    step_id = card_steps(session)[0].step.id

    await cl.Artifacts.remove("A1")

    assert any(
        isinstance(f, StepDelete) and f.step_id == step_id for f in wire(session)
    )
    assert any(
        isinstance(op, DeleteStep) and op.step_id == step_id for op in writer.held
    )
    assert all(entry.step.id != step_id for entry in session.transcript)


async def test_the_card_is_not_part_of_the_conversation(
    ctx: Any, session: Session
) -> None:
    """A card is a screen; the agent reads the tree through ``state()``."""
    await cl.Artifacts.upsert("A1", topic="T1", kind="k", title="x", card=RUNNING)
    assert chat_context.get() == []


async def test_replace_keeps_each_card_and_drops_the_orphans(
    ctx: Any, session: Session, writer: SessionWriter
) -> None:
    """``on_chat_resume`` saying the tree again must not double the feed."""
    await cl.Artifacts.upsert("A1", topic="T1", kind="k", title="x", card=RUNNING)
    await cl.Artifacts.upsert("A2", topic="T1", kind="k", title="y", card=RUNNING)
    kept, dropped = (step.step.id for step in card_steps(session))

    await cl.Artifacts.replace(
        cl.ArtifactsState(
            topics=[cl.ArtifactTopic(id="T1", title="Phone")],
            artifacts=[
                cl.ArtifactNode(id="A1", topic="T1", kind="k", title="x", card=READY),
                cl.ArtifactNode(id="A3", topic="T1", kind="k", title="z", card=READY),
            ],
        )
    )

    steps = card_steps(session)
    assert [s.step.artifact for s in steps] == ["A1", "A2", "A3"]
    assert session.artifacts.node("A1").card_step == kept  # type: ignore[union-attr]
    assert any(
        isinstance(f, StepDelete) and f.step_id == dropped for f in wire(session)
    )
    assert any(
        isinstance(op, DeleteStep) and op.step_id == dropped for op in writer.held
    )


# -- where the card stands -------------------------------------------------
#
# The feed is a tree: a turn is the ``on_message`` run under the user's
# message, and what the turn says hangs inside it, ordered by birth. A card
# placed by a rule of its own -- the root -- came out after the whole turn,
# below the reply that announced it ("Found 20 cards" over the card it
# found), live and after a resume alike. One rule now, for every road: a
# line hangs on the innermost *open* step of its task's chain
# (``context.open_step``); the chain is a tuple fixed at launch; code outside
# the turn's task names its turn (``in_thread(turn=...)``) and gets it only
# while it is open.


def turn_lines(session: Session, turn_id: str) -> List[Any]:
    """What the client puts inside the turn, in the order it arrives."""
    return [
        f.step
        for f in wire(session)
        if isinstance(f, StepUpsert)
        and f.step.parent_id == turn_id
        and f.step.type == "assistant_message"
    ]


def last_line(session: Session) -> Any:
    return [f.step for f in wire(session) if isinstance(f, StepUpsert)][-1]


def at(iso: Any) -> datetime:
    return datetime.fromisoformat(str(iso))


def runner() -> Any:
    from chainlit.runner import ApplicationRunner
    from chainlit.ws.registry import SessionRegistry

    return ApplicationRunner(Mock(), registry=SessionRegistry())


@pytest.fixture
def on_message(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Register a handler through the real ``@cl.on_message`` wrapper."""
    from chainlit.config import config

    monkeypatch.setattr(config.code, "on_message", None)

    def register(handler: Any) -> Any:
        cl.on_message(handler)
        return config.code.on_message

    return register


async def test_inside_a_turn_the_card_comes_before_the_reply_that_follows_it(
    ctx: Any, session: Session, writer: SessionWriter
) -> None:
    async with cl.Step(name="on_message", type="run") as turn:
        async with cl.Step(name="search", type="tool"):
            await cl.Artifacts.upsert(
                "A1", topic="T1", kind="search_photo", title="Phone", card=RUNNING
            )
        await cl.Artifacts.upsert(
            "A1",
            topic="T1",
            kind="search_photo",
            title="Phone",
            card=READY,
            status="ready",
        )
        await cl.Message(content="Found 20 cards").send()

    # Under the run even from inside a tool step: the card is the turn's.
    lines = turn_lines(session, turn.id)
    assert [(s.artifact, s.output) for s in lines] == [
        ("A1", "A1 · Photo search · Phone"),
        (None, "Found 20 cards"),
    ]
    [row] = [r for r in saves(writer) if r.metadata == {ARTIFACT_STEP_KEY: "A1"}]
    assert row.parent_id == turn.id
    reply = next(r for r in saves(writer) if r.id == lines[1].id)
    assert at(row.created_at) < at(reply.created_at)


async def test_with_no_turn_the_card_stands_at_the_root_like_a_message(
    ctx: Any, session: Session
) -> None:
    await cl.Artifacts.upsert("A1", topic="T1", kind="k", title="x", card=RUNNING)
    await cl.Message(content="hi").send()

    upserts = [f.step for f in wire(session) if isinstance(f, StepUpsert)]
    assert [s.parent_id for s in upserts] == [None, None]


async def test_rewriting_the_card_text_keeps_it_in_its_turn(
    ctx: Any, session: Session, writer: SessionWriter
) -> None:
    async with cl.Step(name="on_message", type="run"):
        await cl.Artifacts.upsert("A1", topic="T1", kind="k", title="x", card=RUNNING)
    await cl.Artifacts.upsert(
        "A1", topic="T1", kind="k", title="x", summary="20 cards", card=READY
    )
    rewrite = saves(writer)[-1]
    # A partial upsert: a field it does not carry is kept, so the parent the
    # birth wrote survives -- the rewrite must not carry ``None`` for it.
    assert rewrite.output == "A1 · Photo search · x — 20 cards"
    assert "parentId" not in msgspec.to_builtins(rewrite)


async def test_an_operation_in_another_task_draws_into_the_turn_it_names(
    session: Session, on_message: Any
) -> None:
    """The real pair: the turn's own task waits on the agent, and the agent's
    operation arrives on an HTTP task with the turn id from its grant."""
    seen: List[Any] = []
    entered, release = asyncio.Event(), asyncio.Event()

    async def handler(message: cl.Message) -> None:
        seen.append(cl.context.current_run)
        entered.set()
        await release.wait()
        await cl.Message(content="agent: done").send()

    wrapped = on_message(handler)
    app = runner()

    async def turn_task() -> None:
        async with bind_context(session):
            await cl.Artifacts.upsert_topic("T1", "Phone")
            await wrapped(cl.Message(content="hi", type="user_message"))  # type: ignore[call-arg]

    task = asyncio.create_task(turn_task())
    await entered.wait()
    [turn] = seen
    assert session.open_turns == {turn.id: turn}

    async def operation() -> None:
        async with app._bound(session, turn.id):
            await cl.Artifacts.upsert(
                "A1", topic="T1", kind="k", title="x", card=RUNNING
            )
            await cl.Message(content="Found 20 cards").send()

    await asyncio.create_task(operation())
    release.set()
    await task

    assert [s.output for s in turn_lines(session, turn.id)] == [
        "A1 · Photo search · x",
        "Found 20 cards",
        "agent: done",
    ]
    assert session.open_turns == {}

    # The same id once the turn is answered: the root, in the order drawn.
    async with app._bound(session, turn.id):
        await cl.Message(content="late").send()
    assert (last_line(session).output, last_line(session).parent_id) == (
        "late",
        None,
    )


async def test_without_a_turn_named_an_operation_draws_to_the_root(
    session: Session, on_message: Any
) -> None:
    """A run a click started names no turn; it does not borrow the one that
    happens to be open."""
    entered, release = asyncio.Event(), asyncio.Event()

    async def handler(message: cl.Message) -> None:
        entered.set()
        await release.wait()

    wrapped = on_message(handler)
    task = asyncio.create_task(_run_turn(session, wrapped))
    await entered.wait()
    async with runner()._bound(session, None):
        await cl.Message(content="from a click's run").send()
    release.set()
    await task
    assert last_line(session).parent_id is None


async def _run_turn(session: Session, wrapped: Any, content: str = "hi") -> None:
    async with bind_context(session):
        await wrapped(cl.Message(content=content, type="user_message"))  # type: ignore[call-arg]


async def test_overlapping_turns_are_each_open_and_each_named(
    session: Session, on_message: Any
) -> None:
    turns: List[Any] = []
    entered = [asyncio.Event(), asyncio.Event()]
    release = asyncio.Event()

    async def handler(message: cl.Message) -> None:
        turns.append(cl.context.current_run)
        entered[len(turns) - 1].set()
        await release.wait()

    wrapped = on_message(handler)
    first = asyncio.create_task(_run_turn(session, wrapped, "one"))
    await entered[0].wait()
    second = asyncio.create_task(_run_turn(session, wrapped, "two"))
    await entered[1].wait()
    assert set(session.open_turns) == {t.id for t in turns}

    async with runner()._bound(session, turns[0].id):
        await cl.Message(content="for the first").send()
    assert last_line(session).parent_id == turns[0].id

    release.set()
    await asyncio.gather(first, second)
    assert session.open_turns == {}


async def test_a_stopped_turn_closes_and_its_background_work_goes_to_the_root(
    session: Session, on_message: Any
) -> None:
    """Background work keeps the chain it was launched with -- a tuple, not
    the turn's list -- and leaves the turn when the turn ends, here by Stop."""
    entered, go_on = asyncio.Event(), asyncio.Event()
    background: List[asyncio.Task[Any]] = []

    async def later() -> None:
        await cl.Message(content="before the stop").send()
        await go_on.wait()
        await cl.Message(content="after the stop").send()

    async def handler(message: cl.Message) -> None:
        background.append(asyncio.create_task(later()))
        entered.set()
        await asyncio.Event().wait()

    wrapped = on_message(handler)
    task = asyncio.create_task(_run_turn(session, wrapped))
    await entered.wait()
    await asyncio.sleep(0)
    task.cancel()
    # Raised or swallowed by the wrapper -- either way, the turn is over.
    await asyncio.gather(task, return_exceptions=True)
    assert session.open_turns == {}

    go_on.set()
    await background[0]
    upserts = [f.step for f in wire(session) if isinstance(f, StepUpsert)]
    run = next(s for s in upserts if s.type == "run")
    by_text = {s.output: s.parent_id for s in upserts if s.type == "assistant_message"}
    assert by_text == {"before the stop": run.id, "after the stop": None}


def test_the_grant_names_the_turn_under_its_mac() -> None:
    from chainlit.agent_server.grant import mint_grant, verify_grant

    token = mint_grant(
        "s", thread_id="t", user_identifier="u", graph="g", turn="step-1", ttl=60
    )
    claims = verify_grant(token, secret="s", thread_id="t", user_identifier="u")
    assert claims is not None
    assert claims.turn == "step-1"
    bare = mint_grant("s", thread_id="t", user_identifier="u", graph="g", ttl=60)
    claims = verify_grant(bare, secret="s", thread_id="t", user_identifier="u")
    assert claims is not None
    assert claims.turn is None


def test_a_cold_resume_replays_the_turn_and_its_lines_in_it() -> None:
    """The turn (the ``on_message`` run) is replayed with its lines, a tool
    step is not -- its line moves up to the turn -- so the replay draws the
    tree the live session drew (``turnOrder.spec``), buttons included."""
    from chainlit.persistence.records import StepRecord, ThreadDetail
    from chainlit.runner import _transcript_of

    def rec(id: str, type: str, parent: Any = None, name: str = "x") -> StepRecord:
        return StepRecord(id=id, type=type, thread_id="t", parent_id=parent, name=name)

    detail = ThreadDetail(
        id="t",
        steps=[
            rec("ask", "user_message"),
            rec("run", "run", "ask", name="on_message"),
            rec("card", "assistant_message", "run"),
            rec("tool", "tool", "run"),
            rec("in-tool", "assistant_message", "tool"),
            rec("found", "assistant_message", "run"),
            rec("later", "assistant_message"),
        ],
    )
    entries = _transcript_of(detail, {"card": "A1"})
    assert [(e.step.id, e.step.parent_id) for e in entries] == [
        ("ask", None),
        ("run", "ask"),
        ("card", "run"),
        ("in-tool", "run"),
        ("found", "run"),
        ("later", None),
    ]
    assert entries[2].step.artifact == "A1"


async def test_a_turn_opened_by_on_chat_start_is_open_by_name_too(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run started from ``on_chat_start`` names that turn in its grant; the
    turn has to be findable, or its operations' lines fall to the root."""
    from chainlit.config import config

    monkeypatch.setattr(config.code, "on_chat_start", None)
    seen: List[Any] = []

    @cl.on_chat_start
    async def start() -> None:
        run = cl.context.current_run
        seen.append((run, dict(session.open_turns)))

    async with bind_context(session):
        await config.code.on_chat_start()

    [(run, open_then)] = seen
    assert run is not None
    assert open_then == {run.id: run}
    assert session.open_turns == {}


async def test_launch_background_keeps_the_launching_turn_until_it_closes(
    session: Session, on_message: Any
) -> None:
    """The engine's own background road, not a bare task: the chain is the
    launcher's, fixed at launch; the turn is left when it is answered."""
    app = runner()
    session.runner = app  # type: ignore[assignment]
    go_on = asyncio.Event()
    tasks: List[asyncio.Task[Any]] = []

    async def work() -> None:
        await cl.Message(content="while open").send()
        await go_on.wait()
        await cl.Message(content="after").send()

    async def handler(message: cl.Message) -> None:
        tasks.append(app.launch_background(session, work()))
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    wrapped = on_message(handler)
    await _run_turn(session, wrapped)
    go_on.set()
    await tasks[0]

    upserts = [f.step for f in wire(session) if isinstance(f, StepUpsert)]
    run = next(s for s in upserts if s.type == "run")
    by_text = {s.output: s.parent_id for s in upserts if s.type == "assistant_message"}
    assert by_text == {"while open": run.id, "after": None}


async def test_a_turn_whose_first_frame_fails_is_not_left_open(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``__aexit__`` does not run for a failed ``__aenter__``."""

    async def refuse(self: Any) -> None:
        raise ConnectionError("gone")

    monkeypatch.setattr(cl.Step, "send", refuse)
    async with bind_context(session):
        with pytest.raises(ConnectionError):
            async with cl.Step(name="on_message", type="run"):
                pass
        assert cl.context.current_step is None

    assert session.open_turns == {}


async def test_with_no_turn_the_card_stands_beside_the_lines_of_the_open_step(
    ctx: Any, session: Session
) -> None:
    """No turn (a button's callback): the card has no turn to climb to, so it
    takes the open step, the one the callback's messages take -- card and
    reply stay siblings, in the order they were made."""
    async with cl.Step(name="search", type="tool") as tool:
        await cl.Artifacts.upsert("A1", topic="T1", kind="k", title="x", card=RUNNING)
        await cl.Message(content="Found").send()

    lines = [
        f.step
        for f in wire(session)
        if isinstance(f, StepUpsert) and f.step.type == "assistant_message"
    ]
    assert [(s.artifact, s.parent_id) for s in lines] == [
        ("A1", tool.id),
        (None, tool.id),
    ]
