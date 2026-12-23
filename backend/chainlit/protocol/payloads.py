"""Shared wire payloads for the Chainlit websocket protocol.

Pure data: this module imports nothing from the rest of ``chainlit``, so
the protocol can be reviewed, versioned and tested on its own.

Conventions
-----------
* Every struct is ``rename="camel"`` — the wire is camelCase, the Python
  side stays snake_case.
* Every struct is ``omit_defaults=True`` — absent means "default", which
  keeps frames small and makes adding optional fields backward compatible.
* A *patch* struct (``StepPatch``) is the one deviation: its fields default
  to ``msgspec.UNSET``, so absent means "no opinion" and an explicitly
  encoded ``false`` / ``""`` / ``null`` is an instruction to write that
  value. A value default would make the two indistinguishable on the wire.
* Unions are *tagged*. The tag field is spelled out explicitly on every
  branch so a decoder never has to guess, and so a payload belonging to a
  sibling branch is rejected instead of silently coerced.
"""

from __future__ import annotations

from typing import Any, Literal, Union

import msgspec
from msgspec import UNSET, UnsetType

__all__ = [
    "Action",
    "ArtifactAddress",
    "ArtifactCard",
    "ArtifactCount",
    "ArtifactFact",
    "ArtifactLimits",
    "ArtifactNode",
    "ArtifactStatus",
    "ArtifactThumb",
    "ArtifactTopic",
    "AskActionReply",
    "AskActionSpec",
    "AskElementReply",
    "AskElementSpec",
    "AskFileReply",
    "AskFileSpec",
    "AskReplyValue",
    "AskSpec",
    "AskTextReply",
    "AskTextSpec",
    "AudioElement",
    "Command",
    "CustomElement",
    "DataframeElement",
    "Element",
    "ElementDisplay",
    "ElementSize",
    "Feedback",
    "FileElement",
    "FileRef",
    "ImageElement",
    "PdfElement",
    "PlotlyElement",
    "SidebarSlotRef",
    "Step",
    "StepPatch",
    "StepType",
    "TasklistElement",
    "TextElement",
    "Thread",
    "VideoElement",
    "Wait",
]

# --------------------------------------------------------------------------
# Scalars
# --------------------------------------------------------------------------

StepType = Literal[
    "assistant_message",
    "user_message",
    "system_message",
    "run",
    "tool",
    "llm",
    "embedding",
    "retrieval",
    "rerank",
    "undefined",
]

ElementDisplay = Literal["inline", "side", "page"]
ElementSize = Literal["small", "medium", "large"]

ToastType = Literal["info", "success", "warning", "error"]


# --------------------------------------------------------------------------
# Steps
# --------------------------------------------------------------------------


class Wait(msgspec.Struct, rename="camel", omit_defaults=True):
    """Transient "waiting" presentation for a step.

    Never persisted: it rides the wire on ``step.upsert`` / ``step.update``
    only. On an upsert — a full statement of the step — its absence ends
    wait mode. On a ``step.update`` the step is a ``StepPatch``, so absence
    means "leave wait mode as it is" and an explicit ``wait: null`` ends it.
    """

    texts: list[str] = []
    interval_ms: int = 5000
    loop: bool = False


class Feedback(msgspec.Struct, rename="camel", omit_defaults=True):
    """A thumbs up/down left on a step.

    ``value`` and ``for_id`` are required, as they are on the legacy
    ``types.Feedback`` dataclass, and deliberately have no defaults: ``0``
    is a thumbs-*down*, so a default would make ``Feedback()`` a silent
    negative rating of nothing at all.
    """

    value: Literal[0, 1]
    for_id: str
    id: str | None = None
    thread_id: str | None = None
    comment: str | None = None


class Step(msgspec.Struct, rename="camel", omit_defaults=True):
    """One node of the conversation tree.

    The wire shape of a step, not its persistence shape — ``wait`` is
    transient and ``steps`` only appears in a thread snapshot.
    """

    id: str
    output: str = ""
    name: str = ""
    type: StepType = "undefined"
    thread_id: str | None = None
    parent_id: str | None = None
    input: str = ""
    created_at: str | None = None
    start: str | None = None
    end: str | None = None
    is_error: bool = False
    streaming: bool = False
    wait_for_answer: bool = False
    show_input: Union[bool, str] = False
    default_open: bool = False
    auto_collapse: bool = False
    language: str | None = None
    icon: str | None = None
    command: str | None = None
    tags: list[str] | None = None
    metadata: dict[str, Any] | None = None
    generation: dict[str, Any] | None = None
    feedback: Feedback | None = None
    wait: Wait | None = None
    steps: list["Step"] | None = None
    #: The artifact this step is the feed card of, by id. Set only on the
    #: step the engine creates for ``cl.Artifacts.upsert(card=...)``; the
    #: card itself is not here but on the node in ``artifacts.state``, so
    #: an update of the card is one state frame rather than a step rewrite
    #: plus an element blob. ``output`` stays a plain-text rendering of the
    #: card for every reader that has no such state -- a shared thread, the
    #: history search.
    artifact: str | None = None


class StepPatch(msgspec.Struct, rename="camel", omit_defaults=True):
    """A partial update of a step already on the client — ``step.update``.

    Every field but ``id`` defaults to ``UNSET`` and is therefore left out
    of the frame entirely. That is the whole point: under ``omit_defaults``
    a value default (``output=""``, ``streaming=False``) encodes to nothing
    as well, so "stop streaming" and "no opinion about streaming" would
    travel as the same bytes and the client could never be told to turn a
    boolean off. An explicit ``False`` / ``""`` *is* encoded and means
    "write this value"; for the nullable fields an explicit ``null`` means
    "clear it".

    Mirrors ``Step`` field for field except ``steps``: a patch of the child
    list has no meaning — children arrive as their own upserts, and the
    nested list only ever appears in a thread snapshot.
    """

    id: str
    output: Union[str, UnsetType] = UNSET
    name: Union[str, UnsetType] = UNSET
    type: Union[StepType, UnsetType] = UNSET
    thread_id: Union[str, UnsetType, None] = UNSET
    parent_id: Union[str, UnsetType, None] = UNSET
    input: Union[str, UnsetType] = UNSET
    created_at: Union[str, UnsetType, None] = UNSET
    start: Union[str, UnsetType, None] = UNSET
    end: Union[str, UnsetType, None] = UNSET
    is_error: Union[bool, UnsetType] = UNSET
    streaming: Union[bool, UnsetType] = UNSET
    wait_for_answer: Union[bool, UnsetType] = UNSET
    show_input: Union[bool, str, UnsetType] = UNSET
    default_open: Union[bool, UnsetType] = UNSET
    auto_collapse: Union[bool, UnsetType] = UNSET
    language: Union[str, UnsetType, None] = UNSET
    icon: Union[str, UnsetType, None] = UNSET
    command: Union[str, UnsetType, None] = UNSET
    tags: Union[list[str], UnsetType, None] = UNSET
    metadata: Union[dict[str, Any], UnsetType, None] = UNSET
    generation: Union[dict[str, Any], UnsetType, None] = UNSET
    feedback: Union[Feedback, UnsetType, None] = UNSET
    wait: Union[Wait, UnsetType, None] = UNSET
    # Mirrored for the patch's own invariant rather than for use: the engine
    # never re-points a card step, the card's data travels in
    # ``artifacts.state``. Left out, the field would be the one ``Step``
    # field a patch cannot state, and the mirror test is there so that is
    # never an accident.
    artifact: Union[str, UnsetType, None] = UNSET


# --------------------------------------------------------------------------
# Elements
# --------------------------------------------------------------------------


class _ElementBase(msgspec.Struct, rename="camel", omit_defaults=True):
    """Fields every element branch genuinely carries.

    Per-type fields (``props``, ``page``, ``autoPlay``, ``playerConfig``,
    ``size``, ``language``) deliberately live on their own branch: a flat
    base would let ``pdf`` carry ``autoPlay`` and make the union useless as
    a contract.
    """

    id: str
    name: str = ""
    display: ElementDisplay = "inline"
    thread_id: str | None = None
    for_id: str | None = None
    url: str | None = None
    chainlit_key: str | None = None
    object_key: str | None = None
    path: str | None = None
    mime: str | None = None


class ImageElement(_ElementBase, tag_field="type", tag="image"):
    size: ElementSize | None = None


class TextElement(_ElementBase, tag_field="type", tag="text"):
    language: str | None = None


class PdfElement(_ElementBase, tag_field="type", tag="pdf"):
    page: int | None = None


class AudioElement(_ElementBase, tag_field="type", tag="audio"):
    auto_play: bool = False


class VideoElement(_ElementBase, tag_field="type", tag="video"):
    size: ElementSize | None = None
    player_config: dict[str, Any] | None = None


class FileElement(_ElementBase, tag_field="type", tag="file"):
    pass


class PlotlyElement(_ElementBase, tag_field="type", tag="plotly"):
    pass


class DataframeElement(_ElementBase, tag_field="type", tag="dataframe"):
    pass


class CustomElement(_ElementBase, tag_field="type", tag="custom"):
    props: dict[str, Any] = {}


class TasklistElement(_ElementBase, tag_field="type", tag="tasklist"):
    pass


Element = Union[
    ImageElement,
    TextElement,
    PdfElement,
    AudioElement,
    VideoElement,
    FileElement,
    PlotlyElement,
    DataframeElement,
    CustomElement,
    TasklistElement,
]


# --------------------------------------------------------------------------
# The element panel
# --------------------------------------------------------------------------


class SidebarSlotRef(msgspec.Struct, rename="camel", omit_defaults=True):
    """One tab of the element panel, naming its contents rather than carrying them.

    By reference on purpose. The panel's frame is a full state and goes out
    again on every structural change and every reconnect; carrying the
    elements would re-send a fifty-card composer each time somebody closed a
    preview tab next to it. The elements travel once, as ``element.upsert``
    ahead of the frame on the session's single FIFO queue, so an id named
    here is an id the client already has.
    """

    id: str
    title: str = ""
    element_ids: list[str] = []
    closable: bool = True
    #: Drawn without a frame or a header, the way a canvas is. A field, not
    #: the old ``title == "canvas"`` convention, which made a panel titled
    #: "canvas" in any language a different widget.
    canvas: bool = False


# --------------------------------------------------------------------------
# Actions
# --------------------------------------------------------------------------


class Action(msgspec.Struct, rename="camel", omit_defaults=True):
    id: str
    name: str
    payload: dict[str, Any] = {}
    label: str = ""
    tooltip: str = ""
    icon: str | None = None
    for_id: str | None = None
    #: How the button asks to be drawn. Weight, not colour: the palette is
    #: the client's. ``chip`` is the odd one out -- a pill carrying a
    #: question ("weight of the box?"), which the client lays out in its own
    #: wrapping row rather than in the row of commands.
    #:
    #: ``omit_defaults`` keeps ``"default"`` off the wire, so the client has
    #: to read a missing field as ``default``.
    variant: Literal["default", "primary", "secondary", "chip"] = "default"
    #: Faded and not pressable: its work has started (``Action.disabled``).
    disabled: bool = False


# --------------------------------------------------------------------------
# Topics and artifacts of one thread
# --------------------------------------------------------------------------
#
# One thread holds many searches and what was built on them. The engine keeps
# a projection of that tree -- not the application's data, which stays the
# application's -- because three places of the client draw it (the address
# chip, the registry, the thread history) and it has to survive a reload and
# a cold resume without ``on_chat_resume``, the way the panel and the
# composer do.

ArtifactStatus = Literal["running", "ready", "partial", "failed"]


class ArtifactAddress(msgspec.Struct, rename="camel", omit_defaults=True):
    """What a message is about: a topic, and optionally one artifact in it.

    The one piece of this state both sides change -- the user by the chip,
    the application by its agent -- which is why it travels with
    ``message.send`` as what the chip showed, and is checked against the
    session's tree on arrival rather than stamped from it.
    """

    topic: str
    aid: str | None = None


class ArtifactTopic(msgspec.Struct, rename="camel", omit_defaults=True):
    id: str
    title: str
    #: Topics this one was started from ("cases for the phone in T1"), for
    #: drawing the link. Ids, not a tree: a topic may relate to several.
    related: list[str] = []


class ArtifactFact(msgspec.Struct, rename="camel", omit_defaults=True):
    """One labelled number on a card: "cards 20", "prices ¥410-980"."""

    label: str
    value: str


class ArtifactThumb(msgspec.Struct, rename="camel", omit_defaults=True):
    """A thumbnail on a card, by URL.

    A URL and never a ``data:`` one: the card lives in thread metadata, and
    metadata rides the history list, so an inline image would be shipped
    once per thread per page of it. The engine refuses one before it gets
    here.
    """

    url: str
    price: str = ""
    label: str = ""


class ArtifactCard(msgspec.Struct, rename="camel", omit_defaults=True):
    """The feed card of an artifact, stated whole.

    Stated whole for the reason ``composer.state`` is: a new card replaces
    the old one, so a fact the application dropped is gone rather than
    merged back in. The engine bounds the lists (four facts, four thumbs,
    three actions) and ``progress`` to ``[0, 1]``; the types here cannot.
    """

    #: The human name of ``ArtifactNode.kind``, which is a machine string.
    kind_label: str = ""
    #: ``None`` is "no bar", which is not the same thing as an empty one.
    progress: float | None = None
    progress_text: str = ""
    facts: list[ArtifactFact] = []
    thumbs: list[ArtifactThumb] = []
    #: How many thumbnails were left out, drawn as "+N" after the last one.
    more: int = 0
    #: Ordinary actions: they are routed by ``name`` to an
    #: ``@cl.action_callback`` through the existing HTTP route, and the
    #: application puts the artifact id in ``payload`` itself. Opening the
    #: artifact is not one of them -- it is the card's own gesture.
    actions: list[Action] = []


class ArtifactNode(msgspec.Struct, rename="camel", omit_defaults=True):
    """One artifact: a search, or something built on one.

    ``parent is None`` is a root, and a root is what the search limit
    counts. The engine checks that ``topic`` exists and that a parent is in
    the same topic; nothing here can.
    """

    id: str
    topic: str
    #: The application's own word for what this is (``search_photo``,
    #: ``shortlist``). Machine-readable; ``card.kind_label`` is the human one.
    kind: str
    title: str
    parent: str | None = None
    status: ArtifactStatus = "running"
    summary: str = ""
    #: The panel slot choosing this artifact activates.
    slot: str | None = None
    #: The short number shown next to it in the tree ("20").
    badge: str | None = None
    #: When the artifact was made, ISO 8601 UTC. The application's word when
    #: it has one (its own record); else stamped by ``cl.Artifacts.upsert``
    #: on the node's first upsert. Drawn in a topic's tab.
    created: str | None = None
    card: ArtifactCard | None = None
    #: The id of the feed step that draws ``card``. Kept on the node, and
    #: persisted with it, so that "one card per artifact" survives a cold
    #: resume: an upsert after it finds the step instead of adding a second.
    card_step: str | None = None


class ArtifactCount(msgspec.Struct, rename="camel", omit_defaults=True):
    """One limit: how many there are, and how many the application allows.

    ``used`` is the engine's count, computed from the tree; the client draws
    it and never recounts. ``used > max`` is a legal state -- a thread
    started under a larger limit -- and only adding more is refused.
    """

    used: int = 0
    #: ``None`` is "no limit", not zero.
    max: int | None = None


class ArtifactLimits(msgspec.Struct, rename="camel", omit_defaults=True):
    # Factories rather than ``ArtifactCount()`` instances: msgspec refuses a
    # mutable struct as a default, and freezing the count would make every
    # recount build a new limits object for no reader's benefit.
    topics: ArtifactCount = msgspec.field(default_factory=ArtifactCount)
    #: Roots of the tree: a search is what starts a branch.
    searches: ArtifactCount = msgspec.field(default_factory=ArtifactCount)
    artifacts: ArtifactCount = msgspec.field(default_factory=ArtifactCount)


# --------------------------------------------------------------------------
# Asks
# --------------------------------------------------------------------------


class _AskSpecBase(msgspec.Struct, rename="camel", omit_defaults=True):
    step_id: str
    timeout: int = 90


class AskTextSpec(_AskSpecBase, tag_field="type", tag="text"):
    pass


class AskFileSpec(_AskSpecBase, tag_field="type", tag="file"):
    accept: Union[list[str], dict[str, list[str]]] = []
    max_files: int = 1
    max_size_mb: int = 2


class AskActionSpec(_AskSpecBase, tag_field="type", tag="action"):
    keys: list[str] = []


class AskElementSpec(_AskSpecBase, tag_field="type", tag="element"):
    element_id: str = ""


AskSpec = Union[AskTextSpec, AskFileSpec, AskActionSpec, AskElementSpec]


class FileRef(msgspec.Struct, rename="camel", omit_defaults=True):
    id: str


class AskTextReply(
    msgspec.Struct, tag_field="kind", tag="text", rename="camel", omit_defaults=True
):
    step: Step


class AskFileReply(
    msgspec.Struct, tag_field="kind", tag="file", rename="camel", omit_defaults=True
):
    files: list[FileRef] = []


class AskActionReply(
    msgspec.Struct, tag_field="kind", tag="action", rename="camel", omit_defaults=True
):
    action: Action


class AskElementReply(
    msgspec.Struct, tag_field="kind", tag="element", rename="camel", omit_defaults=True
):
    """Reply of a custom-element ask.

    The old wire spread the element's own props over the top level
    (``{**props, "submitted": True}``), which no closed struct can hold and
    which let an app prop shadow a protocol field. They are nested now.
    """

    submitted: bool = False
    props: dict[str, Any] = {}


AskReplyValue = Union[AskTextReply, AskFileReply, AskActionReply, AskElementReply]


# --------------------------------------------------------------------------
# Threads
# --------------------------------------------------------------------------


class Thread(msgspec.Struct, rename="camel", omit_defaults=True):
    id: str
    created_at: str = ""
    name: str | None = None
    user_id: str | None = None
    user_identifier: str | None = None
    parent_thread_id: str | None = None
    tags: list[str] | None = None
    metadata: dict[str, Any] | None = None
    steps: list[Step] = []
    elements: list[Element] = []


# --------------------------------------------------------------------------
# Composer vocabulary
# --------------------------------------------------------------------------


class Command(msgspec.Struct, rename="camel", omit_defaults=True):
    id: str
    icon: str = ""
    description: str = ""
    button: bool = False
    persistent: bool = False
    selected: bool = False
