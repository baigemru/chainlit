"""The topics and artifacts of one thread, as state the session owns.

One thread now holds many searches and whatever was built on them, and three
places of the client draw that tree: the registry, the topic tab, the
thread history. So the tree joins the element panel and the
composer -- it lives on the ``Session``, every mutation happens here, the
``artifacts.state`` frame is read off it, and a reconnect is handed it back.

It is a *projection*. The artifacts themselves -- the cards found, the files
written -- are the application's and stay where the application keeps them;
what lives here is the shape of the tree, the line each node shows, and the
one fact both sides change: the active address. When the application's truth
and this record part, the application says the whole tree again
(``replace``); there is no merge, because there are not two truths.

The model is the panel's and not the composer's for one reason: the active
address is moved by the user (the history, the registry, a card) and by the
application (its agent) alike, so it needs a revision the client quotes back
and the answer rule that goes with it (``apply_user_op``). ``Composer.set``
replacing the state whole would erase the user's choice on every call.

Transport-side for the reason ``ws/sidebar.py`` is: ``cl.Artifacts`` reaches
for ``chainlit.context``, and ``ws/session.py`` cannot import its own
importer. Nothing here reads the current context, and the one reach upward
into ``chainlit.persist`` is late-bound for the same reason as the panel's.
"""

from __future__ import annotations

import re
from typing import (
    TYPE_CHECKING,
    Any,
    Dict,
    List,
    Literal,
    Mapping,
    Optional,
    Sequence,
    Tuple,
    get_args,
)

import msgspec

from chainlit.logger import logger
from chainlit.protocol.payloads import (
    ArtifactAddress,
    ArtifactCard,
    ArtifactCount,
    ArtifactLimits,
    ArtifactNode,
    ArtifactStatus,
    ArtifactTopic,
)
from chainlit.protocol.server import ArtifactsState as ArtifactsStateFrame

if TYPE_CHECKING:  # pragma: no cover - typing only
    from chainlit.protocol.client import ArtifactsUser
    from chainlit.ws.session import Session

__all__ = [
    "ARTIFACTS_META_KEY",
    "ArtifactLimitError",
    "ArtifactsState",
    "UserOpOutcome",
    "apply_user_op",
    "artifacts_from_meta",
    "artifacts_meta",
    "artifacts_tree_meta",
    "check_card",
    "state_frame",
]

ARTIFACTS_META_KEY = "__artifacts"
"""Where the thread row remembers its tree.

Dunder-prefixed and one of ``persist.ENGINE_METADATA_KEYS``, like
``__sidebar`` and ``__composer``: it shares a dict with the application's
``user_session``, and an application key of the same name must neither
shadow it on the way out nor be handed it on the way back in.
"""

SUMMARY_LIMIT = 200
"""How much of a summary a node keeps.

The tree rides thread metadata, and metadata rides the history list; a
summary is one line in the registry, and a paragraph there is somebody's
report pasted into the wrong field.
"""

MAX_FACTS = 4
MAX_THUMBS = 4
MAX_ACTIONS = 3

_STATUSES = frozenset(get_args(ArtifactStatus))

LimitName = Literal["topics", "searches", "artifacts"]


class ArtifactLimitError(Exception):
    """Adding this would go past a maximum the application set.

    Raised only on *adding*: a new topic, a new root (a search), a new node.
    ``used > max`` is a legal state -- a thread begun under a larger limit --
    and everything else on such a thread still works: updating its nodes,
    lowering the limit further, restoring it, replacing it whole.
    """

    def __init__(self, which: LimitName, used: int, maximum: int) -> None:
        self.which: LimitName = which
        self.used = used
        self.max = maximum
        super().__init__(f"{which}: {used} of {maximum} used, no room for another")


class ArtifactsState(msgspec.Struct):
    """The whole tree, the address, the limits. Empty is the default.

    Invariants, each one a screen the client could not draw:

    * a node's ``topic`` exists -- a node under no topic has no row in the
      registry;
    * a node's ``parent`` exists, is in the same topic, and a node never
      moves: neither its topic nor its parent changes after it is created,
      because a child left in the old topic would be the first case again;
    * ``active`` is ``None`` or names a topic that exists, and an ``aid``
      that exists in that topic -- an address pointing at nothing is a
      message addressed to nothing;
    * ``limits.*.used`` is the count of the tree, recomputed on every
      mutation and never taken from anyone: topics, roots, nodes.

    ``card_step`` on a node is this model's and nobody else's: it is the
    feed step drawing the node's card, the thing "one card per artifact"
    hangs on. ``upsert`` and ``replace`` never take it from a caller.
    """

    topics: List[ArtifactTopic] = []
    #: In creation order. The client draws the tree from ``parent``.
    artifacts: List[ArtifactNode] = []
    active: Optional[ArtifactAddress] = None
    #: ``None`` until the application sets a limit; then the counts ride
    #: along in every frame. The maxima are the application's, the ``used``
    #: numbers this model's.
    limits: Optional[ArtifactLimits] = None
    #: Bumped by every mutation the application makes and carried in every
    #: frame; the client quotes it in ``artifacts.user``. A user's own move,
    #: applied in silence, does *not* bump it -- see ``apply_user_op``.
    rev: int = 0

    # ----------------------------------------------------------- reading

    def topic(self, topic_id: str) -> Optional[ArtifactTopic]:
        for topic in self.topics:
            if topic.id == topic_id:
                return topic
        return None

    def node(self, aid: str) -> Optional[ArtifactNode]:
        for node in self.artifacts:
            if node.id == aid:
                return node
        return None

    def children(self, aid: str) -> List[ArtifactNode]:
        return [node for node in self.artifacts if node.parent == aid]

    def counts(self) -> Tuple[int, int, int]:
        """``(topics, searches, artifacts)`` -- the one definition of each.

        A search is a root: what starts a branch. Whether a root is "really"
        a search is the application's call, made before it adds one.
        """
        roots = sum(1 for node in self.artifacts if node.parent is None)
        return len(self.topics), roots, len(self.artifacts)

    def resolve(self, address: Optional[ArtifactAddress]) -> Optional[ArtifactAddress]:
        """The address if it names something here, else ``None``.

        Whole or nothing: an ``aid`` that is gone, or that lives in another
        topic, does not degrade to the topic. The user chose a pair, and
        half of it is an address they never chose.
        """
        if address is None or self.topic(address.topic) is None:
            return None
        if address.aid is None:
            return ArtifactAddress(topic=address.topic)
        node = self.node(address.aid)
        if node is None or node.topic != address.topic:
            return None
        return ArtifactAddress(topic=address.topic, aid=address.aid)

    def can_add(self, *, root: bool, new_topic: bool = False) -> bool:
        """Whether one more node -- a root if ``root`` -- fits, in a new topic if asked.

        Every node counts against ``artifacts``, a child as much as a root;
        a root counts against ``searches`` as well, and ``new_topic`` against
        ``topics``. The question an application asks *before* it spends
        anything on the work the node will stand for.
        """
        return self._refusal(root=root, new_topic=new_topic) is None

    def next_id(self, parent: Optional[str] = None) -> str:
        """The next id by the convention: ``A3`` for a root, ``A1.2`` under ``A1``.

        A suggestion. Ids are the application's to choose; this counts past
        the highest number of that shape still in the tree, so a gap left by
        a removal in the middle is not refilled.
        """
        if parent is None:
            pattern, prefix = re.compile(r"^A(\d+)$"), "A"
        else:
            pattern, prefix = (
                re.compile(rf"^{re.escape(parent)}\.(\d+)$"),
                f"{parent}.",
            )
        taken = [
            int(match.group(1))
            for node in self.artifacts
            if (match := pattern.match(node.id))
        ]
        return f"{prefix}{max(taken, default=0) + 1}"

    def next_topic_id(self) -> str:
        """``T3`` after ``T2``, by the same convention and the same rule."""
        pattern = re.compile(r"^T(\d+)$")
        taken = [
            int(match.group(1))
            for topic in self.topics
            if (match := pattern.match(topic.id))
        ]
        return f"T{max(taken, default=0) + 1}"

    def card_steps(self) -> Dict[str, str]:
        """``{step id: artifact id}`` of every card in the feed.

        The only authority on which step is a card. The ``__artifact`` key in
        a stored step's metadata marks the row, but ``message.metadata`` is
        the browser's to fill, so the key alone proves nothing; a step is a
        card because a node of this tree says so.
        """
        return {
            node.card_step: node.id
            for node in self.artifacts
            if node.card_step is not None
        }

    # ---------------------------------------------------------- mutating

    def upsert_topic(
        self, topic_id: str, title: str, *, related: Sequence[str] = ()
    ) -> None:
        if not topic_id:
            raise ValueError("a topic needs an id")
        for other in related:
            if other == topic_id or self.topic(other) is None:
                raise ValueError(
                    f"topic {topic_id!r} cannot relate to {other!r}: no such topic"
                )
        existing = self.topic(topic_id)
        if existing is None:
            refusal = self._refusal(root=False, new_topic=True, node=False)
            if refusal is not None:
                raise refusal
            self.topics.append(
                ArtifactTopic(id=topic_id, title=title, related=list(related))
            )
        else:
            # A new object rather than an edit in place: a frame already
            # queued holds the old one, and must say what it said.
            self.topics[self.topics.index(existing)] = ArtifactTopic(
                id=topic_id, title=title, related=list(related)
            )
        self._settle()

    def upsert(
        self,
        aid: str,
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
    ) -> ArtifactNode:
        """Add the node or restate it, and hand back the node as held.

        Every field is stated whole except ``card`` and ``created``: ``None``
        keeps what the node has -- a node is made once. ``None`` keeps the card
        the node has, because a status change ("running" -> "ready") must not
        cost the application a card it would have to build again. A card
        that is given replaces the old one whole, as ``composer.state`` does.
        ``card`` is expected checked (``check_card``) by the caller.
        """
        if not aid:
            raise ValueError("an artifact needs an id")
        if status not in _STATUSES:
            raise ValueError(
                f"status must be one of {sorted(_STATUSES)}, got {status!r}"
            )
        if self.topic(topic) is None:
            raise ValueError(f"artifact {aid!r}: no topic {topic!r}")
        if parent is not None:
            above = self.node(parent)
            if parent == aid or above is None:
                raise ValueError(f"artifact {aid!r}: no parent {parent!r}")
            if above.topic != topic:
                raise ValueError(
                    f"artifact {aid!r} is in {topic!r}, its parent {parent!r} "
                    f"in {above.topic!r}"
                )

        existing = self.node(aid)
        if existing is not None and (
            existing.topic != topic or existing.parent != parent
        ):
            raise ValueError(
                f"artifact {aid!r} cannot move: it is under "
                f"{existing.topic!r}/{existing.parent!r}"
            )
        if existing is None:
            refusal = self._refusal(root=parent is None, new_topic=False)
            if refusal is not None:
                raise refusal

        node = ArtifactNode(
            id=aid,
            topic=topic,
            kind=kind,
            title=title,
            parent=parent,
            status=status,
            summary=summary[:SUMMARY_LIMIT],
            slot=slot,
            badge=badge,
            created=created
            if created is not None
            else (existing.created if existing else None),
            card=card if card is not None else (existing.card if existing else None),
            card_step=existing.card_step if existing else None,
        )
        if existing is None:
            self.artifacts.append(node)
        else:
            self.artifacts[self.artifacts.index(existing)] = node
        if select:
            self.active = ArtifactAddress(topic=topic, aid=aid)
        self._settle()
        return node

    def remove(self, aid: str) -> ArtifactNode:
        """Take a leaf away, and hand it back so its card can follow it.

        A node with children is refused: removing a search would leave its
        shortlist under nothing, and choosing for the application whether the
        shortlist goes too is not this model's call.
        """
        node = self.node(aid)
        if node is None:
            raise ValueError(f"no artifact {aid!r}")
        if self.children(aid):
            raise ValueError(f"artifact {aid!r} has children; remove them first")
        self.artifacts.remove(node)
        if self.active is not None and self.active.aid == aid:
            # The topic stays chosen: the user was talking about the
            # phone, not about one search of it that no longer exists.
            self.active = ArtifactAddress(topic=node.topic)
        self._settle()
        return node

    def select(self, topic: str, aid: Optional[str] = None) -> bool:
        """Point the address at ``topic`` (and ``aid``); ``False`` if it names nothing."""
        address = self.resolve(ArtifactAddress(topic=topic, aid=aid))
        if address is None:
            return False
        self.active = address
        self._settle()
        return True

    def clear_selection(self) -> None:
        self.active = None
        self._settle()

    def set_limits(
        self,
        *,
        topics: Optional[int] = None,
        searches: Optional[int] = None,
        artifacts: Optional[int] = None,
    ) -> None:
        """The maxima, whole. ``None`` is "no limit"; all three ``None`` is no counter.

        Never refused, and never refuses what is already there: a maximum
        below the count is how a thread begun under older numbers looks.
        """
        for name, value in (
            ("topics", topics),
            ("searches", searches),
            ("artifacts", artifacts),
        ):
            if value is not None and value < 0:
                raise ValueError(f"{name}: a limit cannot be negative, got {value}")
        if topics is None and searches is None and artifacts is None:
            self.limits = None
        else:
            self.limits = ArtifactLimits(
                topics=ArtifactCount(max=topics),
                searches=ArtifactCount(max=searches),
                artifacts=ArtifactCount(max=artifacts),
            )
        self._settle()

    def replace(self, other: "ArtifactsState") -> List[str]:
        """Take ``other``'s tree and address as this one's; name the orphaned card steps.

        What the application says when its own record and this one have
        parted -- after a crash between its write and its call here, say, in
        ``on_chat_resume``. Checked for the invariants and never for the
        limits: the tree is what exists, and refusing it would refuse the
        truth.

        ``card_step`` is carried over *by id* from this model and never read
        from ``other``: the application rebuilding its tree does not know
        which feed step draws which card, and dropping that knowledge would
        put a second card in the feed on the next ``upsert``. The steps of
        nodes that did not survive are returned for the caller to delete.

        ``other.limits`` replaces the limits only when it is not ``None``:
        a tree rebuilt from the application's storage has no opinion about
        maxima, and ``set_limits`` is where they are said.
        """
        held = {node.id: node for node in self.artifacts}
        fresh = ArtifactsState(
            limits=(
                msgspec.structs.replace(other.limits)
                if other.limits is not None
                else self.limits
            )
        )
        for topic in other.topics:
            if fresh.topic(topic.id) is not None:
                raise ValueError(f"topic {topic.id!r} is stated twice")
            fresh.topics.append(msgspec.structs.replace(topic))
        for topic in fresh.topics:
            for related in topic.related:
                if related == topic.id or fresh.topic(related) is None:
                    raise ValueError(
                        f"topic {topic.id!r} cannot relate to {related!r}: no such topic"
                    )
        for node in other.artifacts:
            if fresh.node(node.id) is not None:
                raise ValueError(f"artifact {node.id!r} is stated twice")
            if node.status not in _STATUSES:
                raise ValueError(f"artifact {node.id!r}: bad status {node.status!r}")
            if fresh.topic(node.topic) is None:
                raise ValueError(f"artifact {node.id!r}: no topic {node.topic!r}")
            fresh.artifacts.append(
                msgspec.structs.replace(
                    node,
                    summary=node.summary[:SUMMARY_LIMIT],
                    card=check_card(node.card) if node.card is not None else None,
                    card_step=held[node.id].card_step if node.id in held else None,
                )
            )
        for node in fresh.artifacts:
            if node.parent is None:
                continue
            above = fresh.node(node.parent)
            if node.parent == node.id or above is None or above.topic != node.topic:
                raise ValueError(f"artifact {node.id!r}: bad parent {node.parent!r}")

        kept = {node.id for node in fresh.artifacts}
        orphaned = [
            node.card_step
            for node in self.artifacts
            if node.card_step is not None and node.id not in kept
        ]
        self.topics = fresh.topics
        self.artifacts = fresh.artifacts
        self.limits = fresh.limits
        # Re-resolved rather than trusted: the address may name a node the
        # new tree no longer has.
        self.active = self.resolve(other.active)
        self._settle()
        return orphaned

    # ----------------------------------------------------------- internal

    def _refusal(
        self, *, root: bool, new_topic: bool, node: bool = True
    ) -> Optional[ArtifactLimitError]:
        if self.limits is None:
            return None
        topics, searches, artifacts = self.counts()
        checks: List[Tuple[LimitName, bool, int, Optional[int]]] = [
            ("topics", new_topic, topics, self.limits.topics.max),
            ("searches", node and root, searches, self.limits.searches.max),
            ("artifacts", node, artifacts, self.limits.artifacts.max),
        ]
        for which, applies, used, maximum in checks:
            if applies and maximum is not None and used + 1 > maximum:
                return ArtifactLimitError(which, used, maximum)
        return None

    def _settle(self) -> None:
        """Recount, re-check the address, and move the revision."""
        self._recount()
        self.active = self.resolve(self.active)
        self.rev += 1

    def _recount(self) -> None:
        # Rebuilt, not edited: the limits object of a frame already queued
        # must keep the counts it was sent with.
        if self.limits is None:
            return
        topics, searches, artifacts = self.counts()
        self.limits = ArtifactLimits(
            topics=ArtifactCount(used=topics, max=self.limits.topics.max),
            searches=ArtifactCount(used=searches, max=self.limits.searches.max),
            artifacts=ArtifactCount(used=artifacts, max=self.limits.artifacts.max),
        )


def check_card(card: Any) -> ArtifactCard:
    """The card as the wire will carry it, or ``ValueError`` saying why not.

    Normalised through the wire struct first: the application builds its
    buttons with ``cl.Action``, a dataclass, and a card holding one would
    serialise today and break the first reader that expects the struct.
    Then the bounds the types cannot say: four facts, four thumbnails, three
    actions, a progress inside ``[0, 1]``, no ``data:`` thumbnail -- the
    card lives in thread metadata, metadata rides the history list, and an
    inline image there is shipped once per thread per page.
    """
    try:
        checked = msgspec.convert(msgspec.to_builtins(card), ArtifactCard)
    except (msgspec.ValidationError, TypeError) as error:
        raise ValueError(f"not an artifact card: {error}") from error
    if len(checked.facts) > MAX_FACTS:
        raise ValueError(f"a card holds at most {MAX_FACTS} facts")
    if len(checked.thumbs) > MAX_THUMBS:
        raise ValueError(f"a card holds at most {MAX_THUMBS} thumbnails")
    if len(checked.actions) > MAX_ACTIONS:
        raise ValueError(f"a card holds at most {MAX_ACTIONS} actions")
    if checked.progress is not None and not 0.0 <= checked.progress <= 1.0:
        raise ValueError(f"progress is a fraction of 1, got {checked.progress}")
    if checked.more < 0:
        raise ValueError(f"more cannot be negative, got {checked.more}")
    for thumb in checked.thumbs:
        if thumb.url.strip().lower().startswith("data:"):
            raise ValueError(
                "a card thumbnail is a URL, never data: -- the card rides "
                "thread metadata into the history list"
            )
    # The buttons hang off the card, not off a step: a ``forId`` left over
    # from a ``cl.Action`` that was once sent would file the button under a
    # message in the client.
    checked.actions = [
        msgspec.structs.replace(action, for_id=None) for action in checked.actions
    ]
    return checked


def state_frame(state: ArtifactsState) -> ArtifactsStateFrame:
    """The tree as the wire says it: the model, field for field."""
    return ArtifactsStateFrame(
        topics=list(state.topics),
        artifacts=list(state.artifacts),
        active=state.active,
        limits=state.limits,
        rev=state.rev,
    )


def artifacts_meta(state: ArtifactsState) -> Optional[Dict[str, Any]]:
    """The tree as the thread row remembers it, or ``None`` when there is none.

    The wire frame less its tag and ``rev``: ``rev`` counts one session's
    mutations, and a stored one would make the first click of a resumed
    session look stale. ``None`` for an empty state, because a metadata
    patch deletes a key mapped to ``None`` and a thread that never had a
    tree should read back exactly as one whose tree was cleared.
    """
    record = msgspec.to_builtins(state_frame(state))
    record.pop("t", None)
    record.pop("rev", None)
    return record or None


def artifacts_tree_meta(meta: Any) -> Any:
    """The stored record without the cards' weight: what the history list carries.

    The list hands every thread's metadata to the client, a page at a time,
    and the cards -- facts, thumbnails, buttons -- are most of the record's
    weight and none of the tree -- only a card's ``kindLabel`` stays, as
    ``card: {kindLabel}``, because it names the node. ``cardStep`` goes: it names a
    step of a feed the list is not showing. Anything that is not a record of
    the expected shape passes through untouched; the list is no place to
    validate it.
    """
    if not isinstance(meta, Mapping) or not isinstance(meta.get("artifacts"), list):
        return meta
    return {
        **meta,
        "artifacts": [
            _tree_node(node) if isinstance(node, Mapping) else node
            for node in meta["artifacts"]
        ],
    }


def _tree_node(node: Mapping[str, Any]) -> Dict[str, Any]:
    """One node of the history's tree: no card but its ``kindLabel``.

    The label is what names the node -- "A1 Photo search · 20" -- in the live
    tree, which has the card; without it here the same node would read
    differently in an inactive thread's tree.
    """
    listed = {k: v for k, v in node.items() if k not in ("card", "cardStep")}
    card = node.get("card")
    if isinstance(card, Mapping) and isinstance(card.get("kindLabel"), str):
        listed["card"] = {"kindLabel": card["kindLabel"]}
    return listed


def artifacts_from_meta(meta: Optional[Mapping[str, Any]]) -> ArtifactsState:
    """The tree a cold resume rebuilds, out of what was written down.

    Never refused for its limits: a thread begun when a maximum was larger
    comes back with ``used > max``, and only adding to it is closed. The
    counts are recomputed rather than read -- the record's numbers are the
    last session's, and the tree is the authority on its own size. ``rev``
    starts at 0, as every new session's does.

    A record that does not parse is an empty tree and a warning, not an
    error: it would surface inside the handshake, and a thread that cannot be
    resumed over a hand-edited row is a worse outcome than one that comes
    back without its registry.
    """
    if not meta:
        return ArtifactsState()
    try:
        frame = msgspec.convert(dict(meta), ArtifactsStateFrame)
    except msgspec.ValidationError, TypeError, ValueError:
        logger.warning("Ignoring an artifacts record that does not parse: %r", meta)
        return ArtifactsState()
    state = ArtifactsState(
        topics=frame.topics,
        artifacts=frame.artifacts,
        active=frame.active,
        limits=frame.limits,
    )
    state._recount()
    state.active = state.resolve(state.active)
    return state


class UserOpOutcome(msgspec.Struct, frozen=True):
    """What one ``artifacts.user`` asks of the caller.

    ``answer`` -- send the whole ``artifacts.state``. ``hook`` -- the address
    the application must be told about, because the panel half of the move
    cannot be made without it (see ``apply_user_op``); ``None`` when there is
    nothing to tell.
    """

    answer: bool
    hook: Optional[ArtifactAddress] = None


def apply_user_op(session: "Session", message: "ArtifactsUser") -> UserOpOutcome:
    """Apply one inbound move of the address, and say what to do about it.

    The answer rule is ``sidebar.user``'s for a scalar move. The client has
    already moved its address, so an op made against the revision the server is
    holding is applied in **silence** -- an echo would redraw the middle of a
    fast select-then-type. An op quoting an older revision was made against a
    screen a frame in flight has already replaced, and is answered with the
    whole state, which lands after that frame and settles it. A refusal --
    a topic or an artifact that is not here -- is answered the same way: the
    client is showing something the server is not.

    A silent move does **not** bump ``rev``, and here the panel's precedent
    is deliberately not followed. The client does not move its own revision
    for a local op, so a server that bumped would make the *next* click look
    stale and answer it with a redraw -- every second tap in the tree would
    cost a frame and a re-render for nothing. The server's state after a
    silent op is exactly the client's, at the same number.

    ``open`` is ``select`` as far as the address goes; the panel half
    (activate the slot, raise it) is the client's own, and no
    ``sidebar.state`` is ever sent from here. The application hook is wanted
    only when that client half cannot succeed: the op named an artifact, and
    the artifact has no slot or its slot is not open in the panel -- the
    tab was closed, and only the application can fill it again. Never for a
    topic alone (its tab is the engine's, ``sidebar.user topic``), never
    for a refusal.

    Written down on every applied move, ``select`` included: the address is
    what the next message is about, and losing it to a crash costs more
    than a write.
    """
    state = session.artifacts
    current = message.rev == state.rev

    address = state.resolve(
        ArtifactAddress(topic=message.topic or "", aid=message.aid)
        if message.topic
        else None
    )
    if address is None:
        return UserOpOutcome(answer=True)

    state.active = address
    _persist().patch_artifacts(session)

    hook: Optional[ArtifactAddress] = None
    if address.aid is not None:
        node = state.node(address.aid)
        if node is not None and (
            node.slot is None or session.sidebar.slot(node.slot) is None
        ):
            hook = address
    return UserOpOutcome(answer=not current, hook=hook)


def _persist() -> Any:
    """``chainlit.persist``, fetched at the call rather than at import.

    For ``ws/sidebar.py``'s reason: ``chainlit.persist`` reaches for
    ``chainlit.context``, and this package must hold a conversation with no
    application in it at all.
    """
    from chainlit import persist

    return persist
