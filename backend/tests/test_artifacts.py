"""``cl.Artifacts`` over a session: one frame per call, one record per call.

The point of the primitive is that the model, the frame and the row cannot
disagree: the frame is read off ``session.artifacts``, the thread row is
written from it, and a resume rebuilds it from the row. So each case asserts
on all three. The feed card has its own module (``test_artifact_card.py``).
"""

from __future__ import annotations

from typing import Any, List
from unittest.mock import Mock

import pytest
import pytest_asyncio

import chainlit as cl
from chainlit.persistence.writer import PatchThread, SessionWriter, WriterRegistry
from chainlit.protocol.server import ArtifactsState as ArtifactsFrame
from chainlit.ws.artifacts import ARTIFACTS_META_KEY, artifacts_meta
from chainlit.ws.session import Session
from tests.conftest import bind_context


@pytest_asyncio.fixture
async def ctx(session: Session) -> Any:
    async with bind_context(session) as bound:
        yield bound


@pytest.fixture
def writer(session: Session) -> SessionWriter:
    """A writer with its gate shut, so what it was handed is readable in order."""
    writer = SessionWriter(
        Mock(storage=None),
        session.thread_id or "",
        registry=WriterRegistry(),
        hold_until_interaction=True,
    )
    session.writer = writer
    return writer


def frames(session: Session) -> List[ArtifactsFrame]:
    return [f for f in session.outbound.pending_frames if isinstance(f, ArtifactsFrame)]


def records(writer: SessionWriter) -> List[Any]:
    return [
        op.patch.metadata[ARTIFACTS_META_KEY]
        for op in writer.held
        if isinstance(op, PatchThread)
        and isinstance(op.patch.metadata, dict)
        and ARTIFACTS_META_KEY in op.patch.metadata
    ]


async def test_each_call_is_one_frame_and_one_record(
    ctx: Any, session: Session, writer: SessionWriter
) -> None:
    await cl.Artifacts.set_limits(topics=3, searches=6, artifacts=20)
    await cl.Artifacts.upsert_topic("T1", "Phone")
    await cl.Artifacts.upsert("A1", topic="T1", kind="search_photo", title="Phone")
    await cl.Artifacts.select("T1", "A1")
    await cl.Artifacts.clear_selection()
    await cl.Artifacts.remove("A1")

    sent = frames(session)
    assert len(sent) == 6
    assert len(records(writer)) == 6
    # Each frame is the model as it stood; the last one is the model now.
    assert [frame.rev for frame in sent] == sorted({frame.rev for frame in sent})
    assert sent[-1].rev == session.artifacts.rev
    assert records(writer)[-1] == artifacts_meta(session.artifacts)
    assert sent[2].limits is not None
    assert sent[2].limits.searches.used == 1


async def test_the_frame_carries_the_address_and_the_counts(
    ctx: Any, session: Session
) -> None:
    await cl.Artifacts.set_limits(searches=2)
    await cl.Artifacts.upsert_topic("T1", "Phone")
    await cl.Artifacts.upsert(
        "A1", topic="T1", kind="search_photo", title="Phone", select=True
    )

    frame = frames(session)[-1]
    assert frame.active == cl.ArtifactAddress(topic="T1", aid="A1")
    assert cl.Artifacts.address() == frame.active
    assert frame.limits is not None
    assert (frame.limits.searches.used, frame.limits.searches.max) == (1, 2)
    assert cl.Artifacts.state() is session.artifacts


async def test_a_refusal_sends_nothing_and_writes_nothing(
    ctx: Any, session: Session, writer: SessionWriter
) -> None:
    await cl.Artifacts.set_limits(searches=1)
    await cl.Artifacts.upsert_topic("T1", "Phone")
    await cl.Artifacts.upsert("A1", topic="T1", kind="k", title="x")
    before = (len(frames(session)), len(records(writer)), session.artifacts.rev)

    assert not cl.Artifacts.can_add(root=True)
    with pytest.raises(cl.ArtifactLimitError):
        await cl.Artifacts.upsert("A2", topic="T1", kind="k", title="y")
    with pytest.raises(ValueError, match="nothing to select"):
        await cl.Artifacts.select("T1", "A9")
    with pytest.raises(ValueError, match="no topic"):
        await cl.Artifacts.upsert("A3", topic="T9", kind="k", title="z")

    assert (len(frames(session)), len(records(writer)), session.artifacts.rev) == (
        before
    )


async def test_select_by_the_application_does_not_call_the_hook(
    ctx: Any, session: Session, test_config: Any
) -> None:
    """The application knows what it chose; the hook is for the user's choices."""
    called: List[Any] = []

    async def hook(address: Any, op: Any) -> None:  # pragma: no cover - must not run
        called.append((address, op))

    test_config.code.on_artifact_select = hook
    await cl.Artifacts.upsert_topic("T1", "Phone")
    await cl.Artifacts.upsert("A1", topic="T1", kind="k", title="x")  # no slot
    await cl.Artifacts.select("T1", "A1")

    assert called == []
    assert session.runner.artifact_selects == []  # type: ignore[union-attr]


async def test_replace_is_one_frame_and_keeps_the_limits(
    ctx: Any, session: Session, writer: SessionWriter
) -> None:
    await cl.Artifacts.set_limits(searches=6)
    await cl.Artifacts.replace(
        cl.ArtifactsState(
            topics=[cl.ArtifactTopic(id="T1", title="Phone")],
            artifacts=[cl.ArtifactNode(id="A1", topic="T1", kind="k", title="x")],
            active=cl.ArtifactAddress(topic="T1"),
        )
    )
    frame = frames(session)[-1]
    assert [node.id for node in frame.artifacts] == ["A1"]
    assert frame.limits is not None
    assert frame.limits.searches.max == 6
    assert frame.active == cl.ArtifactAddress(topic="T1")
    assert len(frames(session)) == len(records(writer)) == 2


async def test_suggested_ids(ctx: Any, session: Session) -> None:
    assert cl.Artifacts.next_topic_id() == "T1"
    await cl.Artifacts.upsert_topic("T1", "Phone")
    assert cl.Artifacts.next_id() == "A1"
    await cl.Artifacts.upsert("A1", topic="T1", kind="k", title="x")
    assert cl.Artifacts.next_id() == "A2"
    assert cl.Artifacts.next_id("A1") == "A1.1"


def _created(session: Session, aid: str) -> Any:
    node = session.artifacts.node(aid)
    assert node is not None
    return node.created


async def test_created_is_the_applications_or_stamped_once(
    ctx: Any, session: Session
) -> None:
    """The topic's tab shows when each artifact was made (owner 23.12)."""
    await cl.Artifacts.upsert_topic("T1", "Router")
    await cl.Artifacts.upsert("A1", topic="T1", kind="search", title="Router")
    stamped = _created(session, "A1")
    assert stamped is not None
    assert stamped.endswith("Z")
    # A restatement keeps it; the application's own word wins.
    await cl.Artifacts.upsert(
        "A1", topic="T1", kind="search", title="Router", status="ready"
    )
    assert _created(session, "A1") == stamped
    await cl.Artifacts.upsert(
        "A2", topic="T1", kind="search", title="More", created="2026-12-23T10:00:00Z"
    )
    assert _created(session, "A2") == "2026-12-23T10:00:00Z"
