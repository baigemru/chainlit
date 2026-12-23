"""A topic's tab: the user's tap on a topic in the history (owner 23.12).

No elements -- the client draws the topic's artifacts from the tree -- one at
a time, replaced where it stands, never written down, and never an
application's to fill.
"""

from __future__ import annotations

import pytest
import pytest_asyncio

from chainlit.artifacts import Artifacts
from chainlit.sidebar import Sidebar
from chainlit.ws.sidebar import (
    REGISTRY_SLOT,
    SidebarState,
    apply_user_op,
    sidebar_meta,
    topic_slot,
)
from tests.conftest import bind_context
from tests.test_sidebar import eid, op, patches, text, writer_for


@pytest_asyncio.fixture
async def ctx(session):
    async with bind_context(session) as bound:
        await Artifacts.upsert_topic("T1", "Router")
        await Artifacts.upsert_topic("T2", "Cable")
        yield bound


def order(session) -> list[str]:
    return [slot.id for slot in session.sidebar.slots]


async def test_a_tap_opens_the_topic_tab_at_the_front_and_answers(ctx, session):
    await Artifacts.pin_registry_tab()
    await Sidebar.set_slot("cards", [text("a", eid("e1"))], activate=False)

    assert apply_user_op(session, op(session, op="topic", topic="T1")) is True

    assert order(session) == ["cards", topic_slot("T1"), REGISTRY_SLOT]
    slot = session.sidebar.slot(topic_slot("T1"))
    assert slot.elements == []
    assert slot.closable
    assert not slot.persisted
    assert session.sidebar.active == topic_slot("T1")
    assert session.sidebar.visible is True


async def test_another_topic_replaces_it_where_it_stands(ctx, session):
    await Sidebar.set_slot("cards", [text("a", eid("e1"))], activate=False)
    apply_user_op(session, op(session, op="topic", topic="T1"))
    await Sidebar.set_slot("more", [text("b", eid("e2"))], activate=False)

    apply_user_op(session, op(session, op="topic", topic="T2"))

    assert order(session) == ["cards", topic_slot("T2"), "more"]
    assert session.sidebar.active == topic_slot("T2")


async def test_an_unknown_topic_is_refused_with_the_state(ctx, session):
    rev = session.sidebar.rev
    assert apply_user_op(session, op(session, op="topic", topic="T9")) is True
    assert session.sidebar.slots == []
    assert session.sidebar.rev == rev


async def test_never_written_down(ctx, session):
    writer = writer_for(session)
    await Sidebar.set_slot("cards", [text("a", eid("e1"))])
    apply_user_op(session, op(session, op="topic", topic="T1"))
    assert patches(writer)  # the app's tab was
    assert [s["id"] for s in sidebar_meta(session.sidebar)["slots"]] == ["cards"]


async def test_the_user_closes_it_like_a_preview(ctx, session):
    apply_user_op(session, op(session, op="topic", topic="T1"))
    apply_user_op(session, op(session, op="close", slot=topic_slot("T1")))
    assert session.sidebar.slots == []
    assert session.sidebar.visible is False


async def test_the_model_refuses_to_fill_it(ctx):
    state = SidebarState()
    with pytest.raises(ValueError, match="topic's tab"):
        state.set_slot(topic_slot("T1"), [text("a", eid("e1"))])


async def test_an_application_cannot_fill_it(ctx, session):
    elements = [text("a", eid("e1"))]
    with pytest.raises(ValueError, match="topic's tab"):
        await Sidebar.set_slot(topic_slot("T1"), elements)
