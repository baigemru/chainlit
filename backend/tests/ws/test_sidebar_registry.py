"""The pinned registry tab: the one slot that is empty, unclosable and last.

``REGISTRY_SLOT`` breaks two of the panel's invariants on purpose -- no
empty slot, the last slot closing hides the panel -- and adds one of its
own, "always the last tab". Each case here guards one of those against the
code paths that used to enforce the opposite: ``set_slot``'s append, the
empty-list close, ``state_from_meta``'s drop of an empty slot, ``clear``,
and the user's cross.
"""

from __future__ import annotations

import pytest
import pytest_asyncio

from chainlit.artifacts import Artifacts
from chainlit.protocol.payloads import TextElement
from chainlit.protocol.server import SidebarState as SidebarStateFrame
from chainlit.sidebar import Sidebar
from chainlit.ws.sidebar import (
    REGISTRY_SLOT,
    SidebarState,
    apply_user_op,
    sidebar_meta,
    state_frame,
    state_from_meta,
)
from tests.conftest import bind_context
from tests.test_sidebar import (
    eid,
    last_state,
    op,
    patches,
    text,
    writer_for,
)


@pytest_asyncio.fixture
async def ctx(session):
    async with bind_context(session) as bound:
        yield bound


def order(session) -> list[str]:
    return [slot.id for slot in session.sidebar.slots]


class TestPin:
    async def test_pinning_adds_an_empty_unclosable_tab_and_says_so(self, ctx, session):
        writer = writer_for(session)
        await Artifacts.pin_registry_tab()

        [slot] = session.sidebar.slots
        assert slot.id == REGISTRY_SLOT
        assert slot.elements == []
        assert slot.closable is False
        # Not a raise: pinning says the tab exists, not "look at it now".
        assert session.sidebar.visible is False
        frame = last_state(session)
        assert [(s.id, s.element_ids, s.closable) for s in frame.slots] == [
            (REGISTRY_SLOT, [], False)
        ]
        assert frame.visible is False
        # Written down, so a cold resume brings it back.
        assert patches(writer)[-1]["slots"][0]["id"] == REGISTRY_SLOT

    async def test_pinning_twice_is_once(self, ctx, session):
        await Artifacts.pin_registry_tab()
        rev, frames = session.sidebar.rev, len(session.outbound.pending_frames)
        await Artifacts.pin_registry_tab()
        assert order(session) == [REGISTRY_SLOT]
        assert session.sidebar.rev == rev
        assert len(session.outbound.pending_frames) == frames

    async def test_unpin_takes_it_away(self, ctx, session):
        await Artifacts.pin_registry_tab()
        await Artifacts.unpin_registry_tab()
        assert session.sidebar.slots == []
        assert last_state(session).slots == []


class TestAlwaysLast:
    async def test_a_new_slot_goes_before_the_registry(self, ctx, session):
        await Artifacts.pin_registry_tab()
        await Sidebar.set_slot("cards", [text("a", eid("e1"))])
        await Sidebar.set_slot("report", [text("b", eid("e2"))])
        assert order(session) == ["cards", "report", REGISTRY_SLOT]
        assert [s.id for s in last_state(session).slots][-1] == REGISTRY_SLOT

    async def test_a_preview_from_the_feed_goes_before_it_too(self, ctx, session):
        await Artifacts.pin_registry_tab()
        await Sidebar.set_slot("cards", [text("a", eid("e1"))])
        clicked = session.sidebar.slots[0].elements[0]
        assert apply_user_op(session, op(session, op="preview", element_id=clicked.id))
        assert order(session) == ["cards", "preview", REGISTRY_SLOT]

    def test_a_record_with_the_registry_first_comes_back_with_it_last(self):
        cards = TextElement(id=eid("e1"), name="cards")
        record = {
            "slots": [
                {"id": REGISTRY_SLOT, "title": "", "elementIds": []},
                {"id": "cards", "title": "Cards", "elementIds": [cards.id]},
            ],
            "active": "cards",
            "visible": True,
        }
        state = state_from_meta(record, [cards])
        assert [slot.id for slot in state.slots] == ["cards", REGISTRY_SLOT]


class TestCannotBeClosed:
    async def test_the_users_cross_is_refused_with_the_whole_state(self, ctx, session):
        await Artifacts.pin_registry_tab()
        await Sidebar.set_slot("cards", [text("a", eid("e1"))])
        assert apply_user_op(session, op(session, op="close", slot=REGISTRY_SLOT))
        assert REGISTRY_SLOT in order(session)

    async def test_the_application_cannot_close_or_fill_it_through_sidebar(
        self, ctx, session
    ):
        await Artifacts.pin_registry_tab()
        frames = len(session.outbound.pending_frames)
        with pytest.raises(ValueError, match="pinned artifact registry"):
            await Sidebar.close_slot(REGISTRY_SLOT)
        with pytest.raises(ValueError, match="pinned artifact registry"):
            await Sidebar.set_slot(REGISTRY_SLOT, [text("a", eid("e1"))])
        with pytest.raises(ValueError, match="pinned artifact registry"):
            await Sidebar.set_slot(REGISTRY_SLOT, [])
        # Refused before anything went out -- no element, no frame.
        assert len(session.outbound.pending_frames) == frames
        assert order(session) == [REGISTRY_SLOT]

    def test_the_models_close_and_empty_set_leave_it_standing(self):
        state = SidebarState()
        state.pin_registry()
        assert state.close_slot(REGISTRY_SLOT) == []
        with pytest.raises(ValueError, match="pinned artifact registry"):
            state.set_slot(REGISTRY_SLOT, [])
        assert [slot.id for slot in state.slots] == [REGISTRY_SLOT]

    async def test_clear_puts_the_panel_away_but_keeps_the_pin(self, ctx, session):
        await Artifacts.pin_registry_tab()
        await Sidebar.set_slot("cards", [text("a", eid("e1"))])
        await Sidebar.clear()
        assert order(session) == [REGISTRY_SLOT]
        assert session.sidebar.visible is False
        assert session.sidebar.active == REGISTRY_SLOT

    async def test_closing_the_last_other_tab_leaves_the_panel_on_the_registry(
        self, ctx, session
    ):
        await Artifacts.pin_registry_tab()
        await Sidebar.set_slot("cards", [text("a", eid("e1"))])
        assert session.sidebar.visible is True
        await Sidebar.close_slot("cards")
        assert order(session) == [REGISTRY_SLOT]
        assert session.sidebar.active == REGISTRY_SLOT
        # Not "contents", so it does not count as the panel emptying.
        assert session.sidebar.visible is True


class TestRecord:
    def test_the_record_keeps_it_and_a_cold_resume_rebuilds_it(self):
        state = SidebarState()
        state.pin_registry()
        record = sidebar_meta(state)
        # Defaults are omitted on the wire; what is left is the id and the pin.
        assert record["slots"] == [{"id": REGISTRY_SLOT, "closable": False}]
        # No rows at all, and still a tab: the empty-slot drop skips it.
        back = state_from_meta(record, [])
        assert [slot.id for slot in back.slots] == [REGISTRY_SLOT]
        assert back.slots[0].closable is False
        assert back.rev == 0

    def test_a_hand_edited_record_cannot_make_it_closable(self):
        back = state_from_meta(
            {"slots": [{"id": REGISTRY_SLOT, "elementIds": [], "closable": True}]},
            [],
        )
        assert back.slots[0].closable is False

    def test_a_reload_replays_it_as_a_slot_with_no_elements(self):
        state = SidebarState()
        state.pin_registry()
        frame = state_frame(state)
        assert isinstance(frame, SidebarStateFrame)
        [slot] = frame.slots
        assert (slot.id, slot.element_ids, slot.closable) == (
            REGISTRY_SLOT,
            [],
            False,
        )
