"""``cl.Artifacts`` -- the application's half of the topics-and-artifacts tree.

Every mutating method here is one change of ``session.artifacts`` (the model
lives in ``chainlit.ws.artifacts``, where the transport can reach it), one
metadata patch, and one ``artifacts.state`` frame read off the model. Nothing
here decides what an artifact *is*: the cards found, the files written, the
search behind a node are the application's, and this is the projection the
registry, the topic tab and the history draw.

The one piece of screen the engine draws for the application is an
artifact's **card** in the feed, and it is here because "one card per
artifact, updated in place" is an invariant, not a habit. The card is a step
the engine creates on the first ``upsert(card=...)`` and remembers on the
node; every later ``upsert`` is a state frame and nothing else, so the card
changes where it stands rather than reappearing at the bottom of the feed.
Where it stands is the turn being answered at its birth (``context``'s
open run, or the open step when there is no run): the card and the turn's
reply are siblings ordered by birth, live and after a resume alike. A card hung at the
root while the reply sat inside the turn came out *below* the reply that
announced it, however much later the reply was written.
The step is not a message: it does not enter ``chat_context`` -- a card is a
screen, not a line of the conversation an LLM should be fed back.

What the user does to the address -- a topic tapped in the history, an
artifact opened from the registry or its card -- never comes through here. It lands on the model straight from the socket
(``ws.artifacts.apply_user_op``), and the application reads the outcome off
``Artifacts.address()`` or ``message.address``; it hears about a choice
only through ``@cl.on_artifact_select``, and only when the panel half of
that choice needs it.
"""

from __future__ import annotations

import uuid
from typing import Optional, Sequence

import msgspec

from chainlit import persist
from chainlit.context import context
from chainlit.persistence.records import ARTIFACT_STEP_KEY
from chainlit.protocol.payloads import (
    ArtifactAddress,
    ArtifactCard,
    ArtifactFact,
    ArtifactNode,
    ArtifactStatus,
    ArtifactThumb,
    ArtifactTopic,
)
from chainlit.utils import utc_now
from chainlit.ws.artifacts import ArtifactLimitError, ArtifactsState, check_card

__all__ = [
    "ArtifactAddress",
    "ArtifactCard",
    "ArtifactFact",
    "ArtifactLimitError",
    "ArtifactNode",
    "ArtifactThumb",
    "ArtifactTopic",
    "Artifacts",
    "ArtifactsState",
]


class Artifacts:
    """Name the topics of this thread, the artifacts in them, and what is chosen.

    Ids are the application's: ``T1`` for a topic, ``A1`` for a search,
    ``A1.2`` for something built on it are a convention ``next_id`` and
    ``next_topic_id`` suggest, not a rule. Everything survives what a session
    survives -- a reload replays it, a cold resume rebuilds it from the
    thread row before ``on_chat_resume`` runs.
    """

    @staticmethod
    async def upsert_topic(id: str, title: str, *, related: Sequence[str] = ()) -> None:
        """Add a topic, or rename it and restate what it relates to.

        Raises:
            ArtifactLimitError: a *new* topic past ``topics``.
            ValueError: ``related`` names a topic that is not here.
        """
        context.session.artifacts.upsert_topic(id, title, related=related)
        _say()

    @staticmethod
    async def upsert(
        id: str,
        *,
        topic: str,
        kind: str,
        title: str,
        parent: Optional[str] = None,
        status: ArtifactStatus = "running",
        summary: str = "",
        slot: Optional[str] = None,
        badge: Optional[str] = None,
        created: Optional[str] = None,
        card: Optional[ArtifactCard] = None,
        select: bool = False,
    ) -> None:
        """Add an artifact or restate it; ``select=True`` also makes it the address.

        Stated whole, except ``card``: ``None`` keeps the card the node has.
        The first ``card`` given puts the artifact's card in the feed, once;
        every later one replaces it where it stands. ``summary`` is cut to
        200 characters. ``slot`` is the panel tab choosing the artifact
        brings forward -- the application fills it with ``cl.Sidebar``.
        ``created`` (ISO 8601) is when the artifact was made; ``None`` keeps
        the node's, and a new node without one is stamped now.

        A card's ``actions`` are ``cl.Action`` buttons routed by ``name`` to
        an ``@cl.action_callback`` like any other; put the artifact id in
        their ``payload``. Opening the artifact is not one of them: tapping
        the card's title or a thumbnail does that by itself.

        Raises:
            ArtifactLimitError: a *new* artifact past ``artifacts``, or a new
                root past ``searches``. Ask ``can_add`` before spending
                anything on the work.
            ValueError: no such topic; a parent that is missing or in
                another topic; an existing artifact moved to another topic
                or parent; a card past its bounds (four facts, four
                thumbnails, three actions, ``progress`` in ``[0, 1]``, a
                thumbnail URL that is ``data:``).
        """
        session = context.session
        state = session.artifacts
        checked = check_card(card) if card is not None else None
        before = state.node(id)
        previous_text = _card_text(state, before) if before is not None else None

        node = state.upsert(
            id,
            topic=topic,
            kind=kind,
            title=title,
            parent=parent,
            status=status,
            summary=summary,
            slot=slot,
            badge=badge,
            created=created if created is not None or before is not None else utc_now(),
            card=checked,
            select=select,
        )
        # Claimed before anything is sent and with no await in between: the
        # id on the node is what makes the next upsert find this card rather
        # than add a second one.
        born = node.card is not None and node.card_step is None
        if born:
            node.card_step = str(uuid.uuid4())
        _say()

        if born:
            _send_card_step(node)
        elif node.card_step is not None and _card_text(state, node) != previous_text:
            _rewrite_card_text(node)

    @staticmethod
    async def remove(id: str) -> None:
        """Take an artifact away, and its card out of the feed with it.

        Raises:
            ValueError: no such artifact, or it has children -- remove those
                first; whether a shortlist dies with its search is the
                application's call.
        """
        node = context.session.artifacts.remove(id)
        _say()
        if node.card_step is not None:
            _drop_card_step(node.card_step)

    @staticmethod
    async def select(topic: str, aid: Optional[str] = None) -> None:
        """Move the address -- the agent deciding what the conversation is about.

        The history marks the topic. ``@cl.on_artifact_select`` is *not*
        called: the application knows what it just chose, and fills the tab
        itself if it wants one.

        Raises:
            ValueError: no such topic, or no such artifact in it.
        """
        if not context.session.artifacts.select(topic, aid):
            raise ValueError(f"nothing to select at {topic!r}/{aid!r}")
        _say()

    @staticmethod
    async def clear_selection() -> None:
        """The address points at nothing: the next message is about the whole chat."""
        context.session.artifacts.clear_selection()
        _say()

    @staticmethod
    async def set_limits(
        *,
        topics: Optional[int] = None,
        searches: Optional[int] = None,
        artifacts: Optional[int] = None,
    ) -> None:
        """The maxima, stated whole. ``None`` is no limit; all ``None`` hides the counter.

        A *search* is a root artifact. Lowering a maximum below what is
        already there is allowed and refuses nothing that exists -- only
        adding past it.
        """
        context.session.artifacts.set_limits(
            topics=topics, searches=searches, artifacts=artifacts
        )
        _say()

    @staticmethod
    async def replace(state: ArtifactsState) -> None:
        """Say the whole tree again, from the application's own record.

        For when that record and the engine's have parted. Limits are not
        checked: the tree is what exists. ``state.limits`` replaces the
        limits only when it is not ``None``; ``state.rev`` and every
        ``card_step`` are ignored -- the engine keeps which step draws which
        card, by artifact id, so a card survives being stated again and the
        card of an artifact that is gone leaves the feed with it.

        Raises:
            ValueError: the tree breaks an invariant -- a node under a topic
                or parent that is not there, an id stated twice.
        """
        model = context.session.artifacts
        orphaned = model.replace(state)
        born = [
            node
            for node in model.artifacts
            if node.card is not None and node.card_step is None
        ]
        for node in born:
            node.card_step = str(uuid.uuid4())
        _say()
        for step_id in orphaned:
            _drop_card_step(step_id)
        for node in born:
            _send_card_step(node)

    @staticmethod
    async def pin_registry_tab() -> None:
        """Pin «Всё в этом чате» to the element panel, as its last tab.

        The tab holds no element: the client draws the registry from this
        tree, so it is current with every ``upsert`` and costs nothing to
        keep. It cannot be closed from the browser -- its tab has no cross -- nor by
        ``cl.Sidebar.close_slot`` or ``clear``; only ``unpin_registry_tab``
        takes it away. Pinning neither selects the tab nor raises the panel,
        and it is remembered with the panel, so a reload and a cold resume
        bring it back without ``on_chat_resume``. Pinning twice is once.
        """
        _say_panel(context.session.sidebar.pin_registry())

    @staticmethod
    async def unpin_registry_tab() -> None:
        """Take the registry tab off the panel. Unpinned already is a no-op."""
        _say_panel(context.session.sidebar.unpin_registry())

    @staticmethod
    def can_add(*, root: bool, new_topic: bool = False) -> bool:
        """Whether one more artifact fits -- a root (a search) if ``root``, in a new topic if asked.

        Every artifact counts against ``artifacts``; a root against
        ``searches`` too; ``new_topic`` against ``topics``. Ask before a paid
        action, not after.
        """
        return context.session.artifacts.can_add(root=root, new_topic=new_topic)

    @staticmethod
    def next_id(parent: Optional[str] = None) -> str:
        """``A3`` after ``A2``; ``A1.2`` after ``A1.1``. A suggestion, not a rule."""
        return context.session.artifacts.next_id(parent)

    @staticmethod
    def next_topic_id() -> str:
        """``T3`` after ``T2``. A suggestion, not a rule."""
        return context.session.artifacts.next_topic_id()

    @staticmethod
    def address() -> Optional[ArtifactAddress]:
        """What the address points at now -- moved by the user or by ``select``.

        For a message, prefer ``message.address``: it is what the address
        was when that message was sent, which an agent's switch in the
        meantime cannot change.
        """
        return context.session.artifacts.active

    @staticmethod
    def state() -> ArtifactsState:
        """The model, live. Synchronous: it is read off the session. Do not mutate it."""
        return context.session.artifacts


def _say() -> None:
    """Write the tree down, then show it -- once per call."""
    persist.patch_artifacts(context.session)
    context.emitter.artifacts_state()


def _say_panel(moved: bool) -> None:
    """Write the panel down and show it -- the registry tab is the panel's, not the tree's.

    Nothing when nothing moved: a second pin in ``on_chat_start`` and in
    ``on_chat_resume`` should not cost a write and a frame each.
    """
    if not moved:
        return
    persist.patch_sidebar(context.session)
    context.emitter.sidebar_state()


def _card_text(state: ArtifactsState, node: ArtifactNode) -> str:
    """The card as one line of plain text: "A1 · Photo search · Phone — 20 cards".

    What the feed shows where there is no tree to draw the card from -- a
    shared thread, the moment between a reload's steps and its state frame
    -- and what the history search finds, since it searches ``output``.
    """
    label = (node.card.kind_label if node.card else "") or node.kind
    text = f"{node.id} · {label} · {node.title}"
    return f"{text} — {node.summary}" if node.summary else text


def _card_step(node: ArtifactNode) -> dict:
    from chainlit.config import config

    assert node.card_step is not None
    now = utc_now()
    # The turn, not a tool step inside it: the card is the turn's result,
    # and the client draws a run's lines in place, where a tool step's
    # would be lifted out after its block.
    parent = context.current_run or context.current_step
    return {
        "id": node.card_step,
        "threadId": context.session.thread_id,
        "parentId": parent.id if parent else None,
        "type": "assistant_message",
        "name": config.ui.name,
        "output": _card_text(context.session.artifacts, node),
        "createdAt": now,
        "start": now,
        "end": now,
    }


def _send_card_step(node: ArtifactNode) -> None:
    """Put the card in the feed: a step that names the artifact and nothing more.

    After the state frame, which is what the client draws it from. Placed
    off the same chain as ``cl.Message`` (``chainlit.context.local_steps``),
    one level higher: under the open turn rather than a tool step inside it
    (the open step when there is no turn). Not a message: that would be fed
    to ``chat_context``. The row carries the
    mark in its metadata, the wire carries ``artifact``; neither carries the
    card.
    """
    step = _card_step(node)
    persist.save_step({**step, "metadata": {ARTIFACT_STEP_KEY: node.id}})
    context.emitter.send_step({**step, "artifact": node.id})


def _rewrite_card_text(node: ArtifactNode) -> None:
    """Keep the plain-text card current, without a frame.

    The client draws the live card from the tree and ignores ``output``, so
    nothing is sent; the transcript entry and the row are what a reload, a
    shared link and the history search read, and they are what would
    otherwise say "running" forever. The mark goes with every write: the
    step upsert overwrites ``metadata`` whole and carries only the buttons'
    key across.
    """
    session = context.session
    text = _card_text(session.artifacts, node)
    for entry in session.transcript:
        if entry.step.id == node.card_step:
            entry.step = msgspec.structs.replace(entry.step, output=text)
            break
    persist.save_step(
        {
            "id": node.card_step,
            "threadId": session.thread_id,
            "type": "assistant_message",
            "output": text,
            "metadata": {ARTIFACT_STEP_KEY: node.id},
        }
    )


def _drop_card_step(step_id: str) -> None:
    persist.delete_step(step_id)
    context.emitter.delete_step(step_id)
