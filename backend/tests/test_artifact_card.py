"""An artifact's card in the feed: one per artifact, updated where it stands.

The card is a step the engine makes on the first ``upsert(card=...)`` and
remembers on the node (``card_step``); the card's data travels in
``artifacts.state``. So after the first call every update is a state frame
and nothing else -- no second step, no step update, no element. These cases
pin that, the bounds a card is held to, and what the row and the transcript
keep of the card for the readers that have no tree.
"""

from __future__ import annotations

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
# found), live and after a resume alike. One rule for both: the card stands
# where a message sent at its birth would.


def turn_lines(session: Session, turn_id: str) -> List[Any]:
    """What the client puts inside the turn, in the order it arrives."""
    return [
        f.step
        for f in wire(session)
        if isinstance(f, StepUpsert)
        and f.step.parent_id == turn_id
        and f.step.type == "assistant_message"
    ]


async def test_inside_a_turn_the_card_comes_before_the_reply_that_follows_it(
    ctx: Any, session: Session, writer: SessionWriter
) -> None:
    async with cl.Step(name="on_message", type="run") as turn:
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

    lines = turn_lines(session, turn.id)
    assert [(s.artifact, s.output) for s in lines] == [
        ("A1", "A1 · Photo search · Phone"),
        (None, "Found 20 cards"),
    ]
    # The row says the same: a resume nests by ``parentId`` and orders the
    # siblings by ``createdAt``, so it rebuilds this order and no other.
    [row] = [r for r in saves(writer) if r.metadata == {ARTIFACT_STEP_KEY: "A1"}]
    assert row.parent_id == turn.id
    reply = next(r for r in saves(writer) if r.id == lines[1].id)
    assert row.created_at < reply.created_at  # type: ignore[operator]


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


async def test_on_message_names_its_turn_on_the_session_while_it_runs(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from chainlit.config import config

    monkeypatch.setattr(config.code, "on_message", None)
    seen: List[Any] = []

    @cl.on_message
    async def handler(message: cl.Message) -> None:
        seen.append(session.turn)

    async with bind_context(session):
        msg = cl.Message(content="hello", type="user_message")  # type: ignore[call-arg]
        await config.code.on_message(msg)

    [turn] = seen
    assert turn is not None
    assert turn.name == "on_message"
    assert turn.parent_id == msg.id
    assert session.turn is None


async def test_in_thread_draws_into_the_open_turn_and_to_the_root_without_one(
    session: Session,
) -> None:
    """An operation the agent called over HTTP is part of the turn the agent
    is answering: its card and its reply land inside that turn, beside the
    agent's own lines, not after the whole turn at the root."""
    from chainlit.runner import ApplicationRunner
    from chainlit.ws.registry import SessionRegistry

    runner = ApplicationRunner(Mock(), registry=SessionRegistry())
    async with bind_context(session):
        await cl.Artifacts.upsert_topic("T1", "Phone")
        turn = cl.Step(name="on_message", type="run")
    session.turn = turn

    async with runner._bound(session):
        await cl.Artifacts.upsert("A1", topic="T1", kind="k", title="x", card=RUNNING)
        await cl.Message(content="Found 20 cards").send()
    assert [s.output for s in turn_lines(session, turn.id)] == [
        "A1 · Photo search · x",
        "Found 20 cards",
    ]

    session.turn = None
    async with runner._bound(session):
        await cl.Message(content="later").send()
    last = [f.step for f in wire(session) if isinstance(f, StepUpsert)][-1]
    assert (last.output, last.parent_id) == ("later", None)
