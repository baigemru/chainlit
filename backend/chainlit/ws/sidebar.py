"""The element panel, as state the session owns.

Until this module the panel was not a state at all: the server sent
``sidebar.set`` and forgot it, the browser kept the last frame in an atom,
and the user closing the panel wrote ``undefined`` over it. Everything the
application worked around followed from that -- one slot, "close" meaning
"destroy", nothing surviving a reload, and a ``key`` whose only power was to
forbid updates. So the panel joins the transcript and the pending question:
it lives on the ``Session``, every mutation happens here, and the frame is a
projection of the model rather than the model being whatever was last sent.

Deliberately transport-side, for the same reason ``ws/session.py`` is. The
``cl.Sidebar`` API in ``chainlit/sidebar.py`` reaches for ``chainlit.context``
and through it for the session -- so the model cannot live there without
``ws/session.py`` importing its own importer. What lives here is the model,
its invariants, what one inbound ``sidebar.user`` frame does to it, and what
the panel writes down when it moves; nothing here reads the current context,
and the one reach upward into ``chainlit.persist`` is late-bound for that
reason (see ``_persist``).
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Sequence, Union

import msgspec

from chainlit.logger import logger
from chainlit.protocol.payloads import Element, SidebarSlotRef
from chainlit.protocol.server import (
    ElementRemove,
    ElementUpsert,
    SidebarState as SidebarStateFrame,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from chainlit.protocol.client import SidebarUser
    from chainlit.ws.session import Session

__all__ = [
    "PREVIEW_SLOT",
    "REGISTRY_SLOT",
    "SIDEBAR_META_KEY",
    "TOPIC_SLOT_PREFIX",
    "SidebarSlot",
    "SidebarState",
    "apply_user_op",
    "forget_element",
    "release",
    "row_id",
    "sidebar_meta",
    "state_frame",
    "state_from_meta",
    "topic_slot",
]

PREVIEW_SLOT = "preview"
"""The slot a click in the feed lands in.

One address, not one per element: a preview is "show me this, now", and a
second click replaces the first rather than growing a row of tabs nobody
asked for.
"""

REGISTRY_SLOT = "__artifacts"
"""The pinned tab that draws «Всё в этом чате» -- the artifact registry.

The one slot with no elements: what it shows is the engine's own tree
(``session.artifacts``), drawn by a component of the client, and an element
standing in for it would be a second copy of the tree that goes stale on the
next ``upsert``. So it breaks two invariants on purpose and nothing else:
it may be empty, and it is never closable. It is always the *last* tab --
the owner's decision of 20.12 -- so a new tab, a preview included, is put
before it rather than after. Only ``unpin_registry`` takes it away; a
``close`` from the browser, ``cl.Sidebar.close_slot`` and ``clear`` all
leave it standing. Dunder-spelled like the metadata keys, because it is the
engine's address and an application slot must not be able to collide with it.
"""

TOPIC_SLOT_PREFIX = "__topic:"
"""The tab a topic tapped in the history opens: ``__topic:T1``.

What a topic *is* -- its artifacts, what each found, how it stands -- drawn
by the client from the same tree as the registry, read-only: no slot of its
own elements, for the registry's reason. One at a time, like ``preview``: a
tap on another topic replaces it where it stands, and the topic's id is in
the slot's id so the client knows which topic to draw without a field the
wire does not have. Never persisted: it is where the user is looking now,
and a resume a day later is not that. Dunder-spelled, so an application slot
cannot collide with it.
"""


def topic_slot(topic: str) -> str:
    """The slot id of a topic's tab."""
    return f"{TOPIC_SLOT_PREFIX}{topic}"


SIDEBAR_META_KEY = "__sidebar"
"""Where the thread row remembers its panel.

Dunder-prefixed because it shares a dict with whatever the application put
in ``user_session``, and because it must never come back out into one: it is
one of ``persist.ENGINE_METADATA_KEYS``, which ``thread_state`` writes from
the engine's own state and ``split_engine_metadata`` takes back out before a
resume hands the rest to the application.
"""


class SidebarSlot(msgspec.Struct):
    """One tab, with the elements it is showing.

    Holds the wire payloads rather than the ``cl.Element`` objects the
    application built them from: what the panel is showing is what the
    client was sent, and the live objects are free to be garbage by the
    time a reconnect has to say it again.
    """

    id: str
    title: str = ""
    elements: List[Element] = []
    closable: bool = True
    canvas: bool = False
    #: Whether this slot's elements are rows. Model-only, never on the wire:
    #: the client does not care, but everything that writes or deletes a row
    #: asks, and asking the model is the one answer that cannot drift -- a
    #: guess from an id's spelling, or a route that writes whatever it is
    #: handed, would bring a throw-away loader back a day later.
    persisted: bool = True


SLOT_NAMESPACE = uuid.UUID("5b0f6d1e-3c1a-4c7e-9d2b-7f1e2a9c4b60")
"""The namespace a slot element's row id is minted in.

``elements.id`` is a uuid column and the *sole* primary key of the table,
so the id an application chooses -- ``"cards"``, stable on purpose so a
refresh updates in place -- cannot be the row's id: it is neither a uuid nor
unique across threads, and a stable id shared by every user of a deployment
is one row that each of them overwrites in turn. So the engine mints the
row id from the thread and the application's id, and the application never
learns there was a rule. Not from the slot as well: one element may be shown
in two tabs, and that is one row, not two.
"""


def row_id(thread_id: str, app_id: str) -> str:
    """The row id of a panel element, the same on every call for the same two."""
    return str(uuid.uuid5(SLOT_NAMESPACE, f"{thread_id}:{app_id}"))


class SidebarState(msgspec.Struct):
    """The whole panel. Empty, hidden and with nothing active is the default.

    Five invariants, and each one is a state the old panel could reach:

    * ``active`` is either ``None`` or the id of a slot that exists -- a tab
      strip pointing at a slot that was closed renders nothing;
    * no slot is empty: ``set_slot(id, [])`` is ``close_slot(id)``, because
      an empty tab is a promise of content that is not coming;
    * the last slot closing puts the panel away, so ``visible`` never
      survives its contents by accident;
    * activating a slot puts the panel on screen: "bring this to the front"
      and "and leave it where nobody can see it" cannot both be true;
    * ``show`` is the one way to an empty visible panel, and it is allowed:
      the handle at the edge of the feed opens the panel whether or not
      anything is in it, and a button that sometimes does nothing is worse
      than an empty frame.

    A topic's tab (``TOPIC_SLOT_PREFIX``) is the other exception to the
    second: drawn from the tree like the registry, it holds no elements.
    The pinned registry (``REGISTRY_SLOT``) is the one exception to the
    second and third: it is empty by design -- the client draws it from the
    artifact tree -- and it is not "contents", so a panel left holding only
    it stays where it was. It is also always the last tab.

    Every mutation goes through a method here rather than through a caller
    that knows better. The one rule that used to live in ``cl.Sidebar`` --
    "a *new* slot opens the panel" -- read the model before an ``await`` and
    acted on it after, so a ``close`` arriving in that window decided it.
    """

    slots: List[SidebarSlot] = []
    active: Optional[str] = None
    visible: bool = False
    #: Bumped by every mutation but the user's silent scalar moves (the
    #: client holds those at the number it quoted, see ``apply_user_op``),
    #: and carried in every frame. The client
    #: quotes the last one it saw in each ``sidebar.user``, which is the
    #: only way the server can tell an operation made against the state it
    #: is holding from one made against a state a frame already in flight
    #: has replaced. See ``apply_user_op``.
    rev: int = 0

    # ----------------------------------------------------------- reading

    def slot(self, slot_id: str) -> Optional[SidebarSlot]:
        for slot in self.slots:
            if slot.id == slot_id:
                return slot
        return None

    def element_ids(self) -> List[str]:
        """Every element the panel holds, in slot order, deduplicated."""
        seen: Dict[str, None] = {}
        for slot in self.slots:
            for element in slot.elements:
                seen.setdefault(element.id, None)
        return list(seen)

    # ---------------------------------------------------------- mutating

    def set_slot(
        self,
        slot_id: str,
        elements: Sequence[Element],
        *,
        title: Optional[str] = None,
        activate: Union[bool, str] = True,
        closable: bool = True,
        canvas: bool = False,
        persisted: bool = True,
    ) -> List[str]:
        """Put ``elements`` in the slot, and name the ones that leave it.

        The returned ids are the caller's cue to send ``element.remove``:
        the model drops them here, and only the caller can put a frame on
        the wire. An empty ``elements`` closes the slot outright.

        ``persisted`` is recorded on the slot and nowhere else; see
        ``SidebarSlot.persisted``.

        ``activate`` selects the slot **and** puts the panel on screen, on a
        slot being created and on one being refreshed alike. The application
        asking for a slot to be at the front is the application asking for
        it to be seen; a refresh that quietly did nothing because the user
        had once put the panel away is the shape of bug nobody reports.
        ``activate=False`` is the way to fill a slot without taking the
        screen, and it touches neither ``active`` nor ``visible``.

        A slot being created goes in before the pinned registry, which is
        always last; the registry itself is not filled here
        (``pin_registry``).

        Anything truthy activates. ``"force"`` is one of the truthy values
        and means the same thing to the model; the difference it makes is on
        the frame, and it is the caller's to carry there.
        """
        if slot_id == REGISTRY_SLOT:
            raise ValueError(
                f"{REGISTRY_SLOT!r} is the pinned artifact registry; "
                f"it holds no elements and is pinned with pin_registry()"
            )
        if slot_id.startswith(TOPIC_SLOT_PREFIX):
            raise ValueError(
                f"{slot_id!r} is a topic's tab; it holds no elements and is "
                f"opened by the user's tap (open_topic())"
            )
        if not elements:
            return self.close_slot(slot_id)

        existing = self.slot(slot_id)
        incoming = {element.id for element in elements}
        removed = (
            [e.id for e in existing.elements if e.id not in incoming]
            if existing
            else []
        )

        if existing is None:
            self._insert(
                SidebarSlot(
                    id=slot_id,
                    title=title or "",
                    elements=list(elements),
                    closable=closable,
                    canvas=canvas,
                    persisted=persisted,
                )
            )
        else:
            existing.elements = list(elements)
            # ``None`` keeps the title: an application refreshing a slot's
            # contents has no opinion about its heading, and making it
            # restate one every time is how the panel ended up titled after
            # whichever file was last sent.
            if title is not None:
                existing.title = title
            existing.closable = closable
            existing.canvas = canvas
            existing.persisted = persisted

        if activate:
            self.active = slot_id
            self.visible = True
        self._settle_active()
        self.rev += 1
        return removed

    def pin_registry(self) -> bool:
        """Pin the registry tab, last; say whether anything moved.

        Neither activates it nor shows the panel: pinning is the application
        saying the tab exists from now on, not that the user should look at
        it now -- and on a phone the panel is a sheet over the feed.
        """
        if self.slot(REGISTRY_SLOT) is not None:
            return False
        self.slots.append(SidebarSlot(id=REGISTRY_SLOT, closable=False, persisted=True))
        self._settle_active()
        self.rev += 1
        return True

    def open_topic(self, topic: str) -> None:
        """Open a topic's tab, at the front and on screen.

        Replaces the previous topic's tab where it stood, so a row of taps
        is one tab that follows them. A tab of no elements, like the
        registry's, and closable like a preview.
        """
        slot_id = topic_slot(topic)
        index = next(
            (
                i
                for i, slot in enumerate(self.slots)
                if slot.id.startswith(TOPIC_SLOT_PREFIX)
            ),
            None,
        )
        fresh = SidebarSlot(id=slot_id, closable=True, persisted=False)
        if index is None:
            self._insert(fresh)
        else:
            self.slots[index] = fresh
        self.active = slot_id
        self.visible = True
        self.rev += 1

    def unpin_registry(self) -> bool:
        """Take the registry tab away; say whether it was there.

        The one way it goes. It holds no elements, so there is nothing to
        release; the panel settles as for any closed tab.
        """
        return self._drop(REGISTRY_SLOT) is not None

    def close_slot(self, slot_id: str) -> List[str]:
        """Drop the slot, and name the elements that went with it.

        Not the registry: it is pinned, and closing it is ``unpin_registry``
        or nothing. Every closing path -- the user's cross, the application's
        ``close_slot``, ``clear`` tab by tab -- lands here.
        """
        if slot_id == REGISTRY_SLOT:
            return []
        slot = self._drop(slot_id)
        return [element.id for element in slot.elements] if slot else []

    def _drop(self, slot_id: str) -> Optional[SidebarSlot]:
        index = next(
            (i for i, slot in enumerate(self.slots) if slot.id == slot_id), None
        )
        if index is None:
            return None
        slot = self.slots.pop(index)
        if self.active == slot_id:
            # The neighbour, not the first tab: closing the third of four and
            # landing on the first is the browser's oldest annoyance. The
            # previous one, or the one that slid into this index when there
            # was no previous.
            self.active = (
                self.slots[index - 1].id
                if index > 0
                else (self.slots[0].id if self.slots else None)
            )
        self._settle_active()
        self.rev += 1
        return slot

    def clear(self) -> List[str]:
        """Every tab away, and the panel with them -- except the pinned registry.

        The registry outlives ``clear`` because ``clear`` is the
        application tidying *its* tabs; the registry is pinned until
        ``unpin_registry`` says otherwise. The panel is still put away.
        """
        removed = self.element_ids()
        self.slots = [slot for slot in self.slots if slot.id == REGISTRY_SLOT]
        self.active = None
        self.visible = False
        self._settle_active()
        self.rev += 1
        return removed

    def forget(self, element_id: str) -> bool:
        """Take one element out of every tab it is in; say whether anything moved.

        A tab left empty closes, like any other empty tab. This is what a
        delete from the browser does to the panel: the row is gone, and a
        slot still naming it would put a card back on the next reload that
        a cold resume could not.
        """
        touched = False
        for slot in list(self.slots):
            kept = [element for element in slot.elements if element.id != element_id]
            if len(kept) == len(slot.elements):
                continue
            touched = True
            if kept:
                slot.elements = kept
            else:
                self.close_slot(slot.id)
        if touched:
            self._settle_active()
            self.rev += 1
        return touched

    def activate(self, slot_id: str) -> bool:
        if self.slot(slot_id) is None:
            return False
        self.active = slot_id
        self.rev += 1
        return True

    def show(self) -> None:
        self.visible = True
        self.rev += 1

    def hide(self) -> None:
        self.visible = False
        self.rev += 1

    def _insert(self, slot: SidebarSlot) -> None:
        """Add a new tab at the end -- which is before the pinned registry."""
        index = next(
            (i for i, s in enumerate(self.slots) if s.id == REGISTRY_SLOT),
            len(self.slots),
        )
        self.slots.insert(index, slot)

    def _settle_active(self) -> None:
        """Keep ``active`` pointing at something, and hide an empty panel.

        A panel holding only the pinned registry is not empty: closing the
        last other tab leaves it on the registry, on screen if it was. The
        client's optimistic ``close`` reaches the same answer by the same
        rule (any slot left keeps ``visible``).
        """
        if not self.slots:
            self.active = None
            self.visible = False
            return
        if self.slot(self.active or "") is None:
            self.active = self.slots[0].id


def state_frame(sidebar: SidebarState, *, force: bool = False) -> SidebarStateFrame:
    """The panel as the wire says it: slots by reference, elements by id.

    ``force`` is the one thing in the frame that is not a projection of the
    model, and it is not one on purpose: it describes *this* instruction, not
    the panel -- the application's, or the person's own (``answer_frame``). A replay reads the model and so never forces -- which is what
    keeps a reload from putting a phone's sheet back over the feed.
    """
    return SidebarStateFrame(
        force=force,
        slots=[
            SidebarSlotRef(
                id=slot.id,
                title=slot.title,
                element_ids=[element.id for element in slot.elements],
                closable=slot.closable,
                canvas=slot.canvas,
            )
            for slot in sidebar.slots
        ],
        active=sidebar.active,
        visible=sidebar.visible,
        rev=sidebar.rev,
    )


def sidebar_meta(sidebar: SidebarState) -> Dict[str, Any]:
    """The panel as the thread row remembers it: the wire frame, less two things.

    One shape in both directions -- ``state_from_meta`` reads this back with
    ``msgspec.convert`` -- so there is no second schema to keep honest, and
    element *ids* only, never props: the rows are the props, and a copy of
    them here would be a second truth that goes stale on the first
    ``updateElement``.

    What is dropped is dropped because it belongs to a session, not to a
    thread:

    * ``rev`` counts one session's mutations and starts again at 0 in the
      next one; stored, it would make the first click on a resumed panel
      look stale to ``apply_user_op`` and be answered with a redraw;
    * a slot that is not ``persisted`` has no rows, so a record naming it
      would name a tab with nothing behind it. The ``preview`` slot is one
      such: it holds whatever the user last clicked in the feed -- an
      element of the transcript, which the resume replays anyway -- and
      reopening that tab a day later is not resuming a conversation.
    """
    frame = msgspec.to_builtins(state_frame(sidebar))
    frame.pop("rev", None)
    written = {slot.id for slot in sidebar.slots if slot.persisted}
    if "slots" in frame:
        frame["slots"] = [slot for slot in frame["slots"] if slot.get("id") in written]
    return frame


def state_from_meta(
    meta: Optional[Mapping[str, Any]], elements: Sequence[Element]
) -> SidebarState:
    """The panel a cold resume rebuilds, out of what was written down.

    Neither half is a panel on its own: the meta says which tabs there were
    and what was in each, the rows carry the elements. So a slot keeps only
    the ids it has a row for and an empty slot is dropped -- a tab whose
    contents did not survive is a promise of content that is not coming --
    and a row nothing names is *ignored* rather than shown, which is what
    keeps a ``forId NULL`` row written before this feature out of a panel it
    never belonged to.

    ``rev`` starts at 0, like any other new session's: the client is told
    the whole state in the replay before it may quote a revision back.

    A record that does not parse is an empty panel and a warning, not an
    error: it would have surfaced inside the handshake, and a thread that
    cannot be resumed because of a hand-edited row is a worse outcome than a
    thread that comes back without its tabs.
    """
    if not meta:
        return SidebarState()
    try:
        frame = msgspec.convert(dict(meta), SidebarStateFrame)
    except msgspec.ValidationError, TypeError, ValueError:
        logger.warning("Ignoring an element-panel record that does not parse: %r", meta)
        return SidebarState()
    by_id = {element.id: element for element in elements}
    slots: List[SidebarSlot] = []
    registry = False
    for ref in frame.slots:
        if ref.id == REGISTRY_SLOT:
            # Empty by design, and pinned: rebuilt from the model's own
            # rule rather than from what the record says about it, so a
            # hand-edited ``closable`` or a stray element id cannot make it a
            # different tab -- and put last below, whatever order was stored.
            registry = True
            continue
        held = [
            by_id[element_id] for element_id in ref.element_ids if element_id in by_id
        ]
        if not held:
            continue
        slots.append(
            SidebarSlot(
                id=ref.id,
                title=ref.title,
                elements=held,
                closable=ref.closable,
                canvas=ref.canvas,
            )
        )
    state = SidebarState(slots=slots, active=frame.active, visible=frame.visible)
    if registry:
        state.pin_registry()
        state.rev = 0
    # The stored ``active`` may name a slot that did not come back -- the
    # preview tab is never stored at all -- and a tab strip pointing at
    # nothing renders nothing.
    state._settle_active()
    return state


def apply_user_op(session: "Session", message: "SidebarUser") -> bool:
    """Apply one inbound panel operation, and say whether to answer with state.

    The answer rule is the whole of the protocol here. A **scalar** move --
    ``hide``, ``show``, ``activate`` -- the client has already made locally,
    and echoing it would redraw the middle of a fast hide-then-show; it is
    applied in silence, at the same ``rev``. ``decline`` -- the phone's, not
    the person's -- is never answered: stale, it is dropped. A **structural** move (``close``, ``preview``) and
    every refusal answer with the full state, which is idempotent and
    overwrites whatever the client guessed. ``topic`` is structural too: it
    opens a topic's tab (``SidebarState.open_topic``), refused for a topic
    the tree does not have.

    Silence is conditional on ``rev``, and that is what keeps the two sides
    from parting for good. The client quotes the revision it was last shown;
    if the panel has moved on since -- the application hid it, filled a slot,
    anything -- then the frame saying so is already on its way and the click
    was made against a screen that no longer exists. There is no correcting
    frame after a silent scalar, so that one is answered with the whole state
    instead, which lands *after* the frame in flight and settles it.

    There is no third party to tell: a thread holds exactly one live socket,
    so the sender is the only client there is.
    """
    sidebar = session.sidebar
    op = message.op
    # Read before the mutation: what the client knew when it acted.
    current = message.rev == sidebar.rev

    if op == "decline":
        # Not the person's move: a phone keeping a raise it was not asked
        # for (``hideOnMobile``) off the screen. It answers the frame it
        # quotes and only that one. Stale, it would put away whatever the
        # panel has become since -- typically the application's own forced
        # ``show`` right behind the raise it declines -- so it is dropped,
        # in silence: the frame in flight is already the answer.
        if current:
            sidebar.hide()
            sidebar.rev = message.rev
        return False

    if op in ("hide", "show", "activate"):
        if op == "hide":
            sidebar.hide()
        elif op == "show":
            sidebar.show()
        elif not sidebar.activate(message.slot or ""):
            # A refusal, not silence: the slot the client thinks it is on
            # does not exist, so it is showing something the server is not.
            return True
        if current:
            # Silent, and so at the same number: the client has made this
            # move itself and does not move its own revision for it. A bump
            # here would make its *next* move look stale -- "open" is an
            # ``activate`` and a ``show`` quoting one revision -- and answer
            # it with the whole state, the middle of which (still hidden)
            # lands first; a phone then reads the frame after it as the
            # server raising the panel and puts it away again
            # (``ws/artifacts.apply_user_op`` keeps its address the same way).
            sidebar.rev = message.rev
        return not current

    if op == "close":
        slot = sidebar.slot(message.slot or "")
        if slot is None or not slot.closable:
            return True
        release(session, sidebar.close_slot(slot.id), rows=slot.persisted)
        # A tab the user closed is a tab that must not be back tomorrow, so
        # this one move of theirs is written down -- after the deletes above,
        # which is what the queue's order is for.
        _persist().patch_sidebar(session)
        return True

    if op == "topic":
        topic = message.topic or ""
        if session.artifacts.topic(topic) is not None:
            # No metadata patch: the tab is not part of what the thread
            # remembers (``TOPIC_SLOT_PREFIX``).
            session.sidebar.open_topic(topic)
        return True

    element = session.find_element(message.element_id or "")
    if element is None:
        return True
    # Never rows: the preview holds an element that is somebody else's --
    # the feed's, or another tab's -- and the thread does not remember it.
    replaced = sidebar.set_slot(
        PREVIEW_SLOT,
        [element],
        title=element.name,
        closable=True,
        persisted=False,
    )
    # Through the same gate as ``close``: what a second preview displaces is
    # usually a feed element the panel was only borrowing, and taking that
    # off the client would blank the attachment in the message it hangs off.
    # No metadata patch follows: the preview slot is not part of what the
    # thread remembers, so this move changes nothing that is written down.
    release(session, replaced, rows=False)
    sidebar.show()
    # Ahead of the state frame, which names the element by id only. The
    # server keeps no model of what the client is holding -- the click
    # implies it holds this one, but an upsert is one small idempotent
    # frame and a dangling id is a hole in the panel.
    session.send(ElementUpsert(element=element))
    return True


#: The user's moves that raise the panel: their own request to see it.
USER_RAISES = frozenset({"show", "preview", "topic"})


def answer_frame(session: "Session", message: "SidebarUser") -> SidebarStateFrame:
    """The state frame that answers one ``sidebar.user`` (``apply_user_op``
    said it is owed).

    Forced when it answers the person's own request to see the panel: a
    phone keeps a raise it did not ask for off the screen (the client's
    ``hideOnMobile``), and without the mark this frame is indistinguishable
    from the application's. A stale ``show`` -- an application frame got
    there first, still saying "hidden" -- lands on a client that has just
    been told the panel is put away, so to it the answer *is* a raise; it
    must not be put away again. Nothing else is forced: an ``activate`` or
    a ``hide`` answered for staleness restates the panel, it raises nothing.
    """
    sidebar = session.sidebar
    return state_frame(sidebar, force=message.op in USER_RAISES and sidebar.visible)


def release(session: "Session", element_ids: Sequence[str], *, rows: bool) -> None:
    """Let go of the panel's leavings -- off the client and out of the table.

    Both halves or neither, and ``orphaned`` decides which ids get them. An
    element taken off the screen whose row survives is a card that comes back
    by itself on the next cold resume; a row deleted while a step still shows
    the element is a blank attachment in the middle of the feed. So an id
    still in another slot, or hanging off a step in the transcript, is left
    entirely alone -- what goes is only what the panel minted and nothing is
    showing any more.

    ``rows`` is the slot's own ``persisted`` flag, handed in by the caller
    because the slot is gone by the time this runs: the ids of a throw-away
    slot have no rows to delete, and a ``DeleteElement`` for a row that
    never was is a write the database has to refuse.
    """
    gone = orphaned(session, element_ids)
    for element_id in gone:
        session.send(ElementRemove(id=element_id))
    if rows:
        _persist().drop_elements(session, gone)


def forget_element(session: "Session", element_id: str) -> None:
    """The browser deleted an element's row; the panel lets go of it too.

    The other direction of ``release``: there the panel drops the row, here
    the row is already gone and the panel is told. Whatever moved is written
    down and shown, so a reload and a cold resume agree on the screen --
    without this the reload put the deleted card back and the resume did not.
    """
    if not session.sidebar.forget(element_id):
        return
    _persist().patch_sidebar(session)
    session.send(state_frame(session.sidebar))


def _persist() -> Any:
    """``chainlit.persist``, fetched at the call rather than at import.

    Imported late on purpose: ``chainlit.persist`` reaches for
    ``chainlit.context``, and this package is the half that must be able to
    hold a conversation with no application in it at all -- a module-level
    import here would pull the application's context variable into every
    ``import chainlit.ws.session``. The session is passed explicitly for the
    same reason: nothing here reads the current context.
    """
    from chainlit import persist

    return persist


def orphaned(session: "Session", element_ids: Sequence[str]) -> List[str]:
    """Of the ids a slot let go, the ones nothing else in the session holds.

    The gate on every ``element.remove`` the panel sends, and it exists
    because the panel does not always own what it shows. A ``preview`` slot
    holds an element of the *feed*; taking that off the client because a tab
    was closed would blank the attachment in the message it belongs to. So
    an id still in another slot, or hanging off a step in the transcript, is
    left alone -- what is removed is only what the panel minted and nothing
    is showing any more.
    """
    held = session.held_element_ids()
    return [element_id for element_id in element_ids if element_id not in held]
