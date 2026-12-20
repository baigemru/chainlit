"""What one ``artifacts.user`` does, through the door it arrives by.

Driven through ``_dispatch`` -- the reader's own branch -- with a recording
runner, so what is asserted is what the socket would do: which frame goes
out, what the model holds, what was written down, and whether the
application was called.

The rule in one line: the client has already moved its chip, so an op made
against the current revision is applied in silence and does not move the
revision; a stale one, or one naming nothing, is answered with the whole
state; ``sidebar.state`` is never the answer.
"""

from __future__ import annotations

from typing import Any, List, Optional
from unittest.mock import Mock

import msgspec
import pytest

from chainlit.persistence.writer import PatchThread, SessionWriter, WriterRegistry
from chainlit.protocol.client import ArtifactsUser
from chainlit.protocol.payloads import ArtifactAddress, Element
from chainlit.protocol.server import ArtifactsState as ArtifactsFrame, SidebarState
from chainlit.ws.artifacts import ARTIFACTS_META_KEY
from chainlit.ws.connection import _dispatch
from chainlit.ws.session import Session


@pytest.fixture
def held(session: Session) -> Session:
    """A tree with one artifact in an open tab and one with no tab at all."""
    state = session.artifacts
    state.upsert_topic("T1", "Phone")
    state.upsert_topic("T2", "Cases")
    state.upsert("A1", topic="T1", kind="search", title="Phone", slot="art-A1")
    state.upsert("A1.1", topic="T1", kind="shortlist", title="Best", parent="A1")
    state.upsert("A2", topic="T2", kind="search", title="Cases", slot="art-A2")
    session.sidebar.set_slot(
        "art-A1",
        [msgspec.convert({"id": "el-1", "type": "text", "name": "el-1"}, Element)],
    )
    _MARK[id(session)] = len(session.outbound.pending_frames)
    return session


def op(
    session: Session,
    kind: str,
    topic: Optional[str] = None,
    aid: Optional[str] = None,
    *,
    rev: Optional[int] = None,
) -> ArtifactsUser:
    return ArtifactsUser(
        op=kind,  # type: ignore[arg-type]
        topic=topic,
        aid=aid,
        rev=session.artifacts.rev if rev is None else rev,
    )


_MARK: dict = {}
"""How many frames the fixture's own setup queued, per session."""


def sent(session: Session) -> List[Any]:
    """What was queued after the fixture -- the dispatch's own frames."""
    return list(session.outbound.pending_frames[_MARK.get(id(session), 0) :])


def hooks(session: Session) -> List[Any]:
    return session.runner.artifact_selects  # type: ignore[union-attr]


class TestTheAnswer:
    @pytest.mark.parametrize(
        ("kind", "topic", "aid"),
        [("select", "T1", "A1"), ("open", "T1", "A1"), ("select", "T2", None)],
    )
    async def test_a_current_op_is_applied_in_silence(
        self, held: Session, kind: str, topic: str, aid: Optional[str]
    ) -> None:
        rev = held.artifacts.rev
        await _dispatch(held, op(held, kind, topic, aid))

        assert held.artifacts.active == ArtifactAddress(topic=topic, aid=aid)
        assert sent(held) == []
        # Not moved: the client did not move its own, and its next tap must
        # not look stale for it.
        assert held.artifacts.rev == rev

    async def test_two_taps_in_a_row_are_both_silent(self, held: Session) -> None:
        await _dispatch(held, op(held, "select", "T2"))
        await _dispatch(held, op(held, "select", "T1", "A1"))
        await _dispatch(held, op(held, "clear"))
        assert sent(held) == []
        assert held.artifacts.active is None

    async def test_a_stale_op_is_applied_and_answered_with_the_whole_state(
        self, held: Session
    ) -> None:
        stale = held.artifacts.rev
        # The application moved on; its frame is in flight.
        held.artifacts.upsert("A3", topic="T2", kind="search", title="More")

        await _dispatch(held, op(held, "select", "T1", "A1", rev=stale))

        [frame] = sent(held)
        assert isinstance(frame, ArtifactsFrame)
        assert frame.active == ArtifactAddress(topic="T1", aid="A1")
        assert frame.rev == held.artifacts.rev

    async def test_a_stale_clear_is_answered_too(self, held: Session) -> None:
        held.artifacts.select("T1")
        stale = held.artifacts.rev - 1
        await _dispatch(held, op(held, "clear", rev=stale))
        [frame] = sent(held)
        assert isinstance(frame, ArtifactsFrame)
        assert frame.active is None

    @pytest.mark.parametrize(
        ("topic", "aid"),
        [("T9", None), ("T1", "A9"), ("T2", "A1"), (None, "A1")],
    )
    async def test_an_address_naming_nothing_is_refused_with_the_state(
        self, held: Session, topic: Optional[str], aid: Optional[str]
    ) -> None:
        held.artifacts.select("T2", "A2")
        before = held.artifacts.active

        await _dispatch(held, op(held, "select", topic, aid))

        [frame] = sent(held)
        assert isinstance(frame, ArtifactsFrame)
        assert held.artifacts.active == before == frame.active
        assert hooks(held) == []

    async def test_the_panel_is_never_the_answer(self, held: Session) -> None:
        for message in (
            op(held, "open", "T1", "A1.1"),
            op(held, "select", "T1", "A1", rev=0),
            op(held, "open", "T9"),
            op(held, "clear"),
        ):
            await _dispatch(held, message)
        assert not any(isinstance(frame, SidebarState) for frame in sent(held))
        # And the panel model was not touched by any of it.
        assert [slot.id for slot in held.sidebar.slots] == ["art-A1"]


class TestTheHook:
    async def test_not_called_when_the_tab_is_open(self, held: Session) -> None:
        await _dispatch(held, op(held, "open", "T1", "A1"))
        await _dispatch(held, op(held, "select", "T1", "A1"))
        assert hooks(held) == []

    @pytest.mark.parametrize("kind", ["select", "open"])
    async def test_called_with_the_op_when_there_is_no_tab(
        self, held: Session, kind: str
    ) -> None:
        # A2's slot is named but not open; A1.1 has no slot at all.
        await _dispatch(held, op(held, kind, "T2", "A2"))
        await _dispatch(held, op(held, kind, "T1", "A1.1"))
        assert hooks(held) == [
            (ArtifactAddress(topic="T2", aid="A2"), kind),
            (ArtifactAddress(topic="T1", aid="A1.1"), kind),
        ]
        # Silent all the same: the hook is the application's business.
        assert sent(held) == []

    async def test_not_called_for_a_topic_or_a_clear(self, held: Session) -> None:
        await _dispatch(held, op(held, "open", "T2"))
        await _dispatch(held, op(held, "clear"))
        assert hooks(held) == []

    async def test_a_closed_tab_brings_the_hook_back(self, held: Session) -> None:
        held.sidebar.close_slot("art-A1")
        await _dispatch(held, op(held, "open", "T1", "A1"))
        assert hooks(held) == [(ArtifactAddress(topic="T1", aid="A1"), "open")]


class TestTheRecord:
    async def test_every_applied_move_is_written_down(self, held: Session) -> None:
        writer = SessionWriter(
            Mock(storage=None),
            held.thread_id or "",
            registry=WriterRegistry(),
            hold_until_interaction=True,
        )
        held.writer = writer

        await _dispatch(held, op(held, "select", "T1", "A1"))
        await _dispatch(held, op(held, "clear"))
        await _dispatch(held, op(held, "select", "T9"))  # refused: nothing

        records = [
            item.patch.metadata[ARTIFACTS_META_KEY]
            for item in writer.held
            if isinstance(item, PatchThread)
            and isinstance(item.patch.metadata, dict)
            and ARTIFACTS_META_KEY in item.patch.metadata
        ]
        assert [record.get("active") for record in records] == [
            {"topic": "T1", "aid": "A1"},
            None,
        ]
