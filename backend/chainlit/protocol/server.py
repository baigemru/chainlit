"""Server → client messages.

One ``msgspec.Struct`` per message, gathered into the ``ServerMsg`` tagged
union discriminated on ``t``. Decoding an unknown tag raises
``msgspec.ValidationError`` instead of silently producing the wrong type,
which is the whole point of replacing socket.io's untyped event names.
"""

from __future__ import annotations

from typing import Any, Literal, Union, get_args

import msgspec

from chainlit.protocol.payloads import (
    Action,
    ArtifactAddress,
    ArtifactLimits,
    ArtifactNode,
    ArtifactTopic,
    AskSpec,
    Element,
    SidebarSlotRef,
    Step,
    StepPatch,
    Thread,
    ToastType,
)

__all__ = [
    "SERVER_TAGS",
    "AccountBadge",
    "ActionAdd",
    "ActionRemove",
    "ArtifactsState",
    "AskEnd",
    "AskEndReason",
    "AskStart",
    "ComposerState",
    "ElementRemove",
    "ElementUpsert",
    "Error",
    "Heartbeat",
    "Reload",
    "ServerMsg",
    "SessionHandoff",
    "SessionReady",
    "SidebarState",
    "StepDelete",
    "StepStreamStart",
    "StepStreamToken",
    "StepUpdate",
    "StepUpsert",
    "TaskIndicator",
    "ThreadFirstInteraction",
    "ThreadOpen",
    "ThreadParent",
    "ThreadRenamed",
    "ThreadResume",
    "Toast",
]

AskEndReason = Literal["answered", "timeout", "cancelled", "superseded", "stale"]


class _Msg(msgspec.Struct, tag_field="t", rename="camel", omit_defaults=True):
    """Base of every server message. ``t`` carries the tag."""


# --------------------------------------------------------------------------
# Lifecycle
# --------------------------------------------------------------------------


class SessionReady(_Msg, tag="session.ready"):
    """The handshake is complete and the session may be used.

    New in this protocol. socket.io had no such message: the client emitted
    ``connection_successful`` and then guessed, which is why the old
    ``switch_chat_profile`` and ``ask_reply`` handlers both had to park on
    an internal ``connection_inited`` gate.
    """

    session_id: str
    thread_id: str | None = None
    chat_profile: str | None = None
    restored: bool = False
    heartbeat_interval_ms: int = 20000


class Error(_Msg, tag="error"):
    """A refusal or failure the client can act on.

    New in this protocol: the old wire signalled failures either by
    silence, by a socket.io ``ConnectionRefusedError`` string, or by an
    ``ErrorMessage`` step in the transcript.
    """

    code: str
    message: str = ""
    detail: dict[str, Any] | None = None
    fatal: bool = False


class Heartbeat(_Msg, tag="hb"):
    """Liveness probe. The client answers with ``hb.ack``. New."""

    seq: int = 0


class Reload(_Msg, tag="reload"):
    """The dev file-watcher rebuilt the app; drop the session and reload."""


# --------------------------------------------------------------------------
# Steps
# --------------------------------------------------------------------------


class StepUpsert(_Msg, tag="step.upsert"):
    """Insert the step, or merge it into the one already stored by id."""

    step: Step


class StepUpdate(_Msg, tag="step.update"):
    """Merge a partial update into an existing step.

    Kept separate from ``step.upsert`` on purpose, and the payload is a
    ``StepPatch`` rather than a ``Step`` for the same reason: the client's
    merge semantics differ. An upsert *creates* the step when the id is
    unknown and states the whole object, so its value defaults are the
    value; an update addresses a step that must already exist, its absence
    is a no-op rather than a new bubble at the bottom of the feed, and it
    must be able to say "streaming is now false" without also restating —
    or silently clearing — every field it does not mention. Only the fields
    present in the frame are written; ``wait: null`` ends wait mode, an
    absent ``wait`` leaves it alone.
    """

    step: StepPatch


class StepDelete(_Msg, tag="step.delete"):
    step_id: str


class StepStreamStart(_Msg, tag="step.stream.start"):
    step: Step


class StepStreamToken(_Msg, tag="step.stream.token"):
    id: str
    token: str
    is_sequence: bool = False
    is_input: bool = False


# --------------------------------------------------------------------------
# Elements and actions
# --------------------------------------------------------------------------


class ElementUpsert(_Msg, tag="element.upsert"):
    element: Element


class ElementRemove(_Msg, tag="element.remove"):
    id: str


class ActionAdd(_Msg, tag="action.add"):
    action: Action


class ActionRemove(_Msg, tag="action.remove"):
    id: str


# --------------------------------------------------------------------------
# Asks
# --------------------------------------------------------------------------


class AskStart(_Msg, tag="ask.start"):
    """Put the composer into ask mode and render the form."""

    spec: AskSpec
    step: Step


class AskEnd(_Msg, tag="ask.end"):
    """Leave ask mode.

    Collapses the old ``ask_timeout`` and ``clear_ask``, which differed
    only in why the ask ended — and the client treated them almost
    identically. ``step_id`` addresses the ask being ended: the old
    messages were unaddressed, which is the sole reason the server had to
    choreograph "never clear over a live successor ask". An addressed end
    lets the client drop a stale one itself.
    """

    step_id: str
    reason: AskEndReason = "cancelled"


# --------------------------------------------------------------------------
# Task indicator
# --------------------------------------------------------------------------


class TaskIndicator(_Msg, tag="task.indicator"):
    """Two level-triggered booleans about the session's work.

    ``running`` collapses ``task_start``/``task_end``: they were one
    level-triggered signal split across two event names, and every resync in
    the old code had to pick which of the two to emit.

    ``accepting`` is whose turn it is to speak, which used to be the same
    boolean upside down and is not any more. An application may declare a run
    background (``cl.run_in_background``), and then the work is shown as
    running while the composer stays open and the next message starts its own
    turn beside it. Two fields rather than a tri-state because the client asks
    the two questions in two different places -- the spinner reads one, the
    send button reads the other.
    """

    running: bool
    accepting: bool = True


# --------------------------------------------------------------------------
# Threads
# --------------------------------------------------------------------------


class ThreadResume(_Msg, tag="thread.resume"):
    """A full snapshot of the resumed thread; replaces the client's feed."""

    thread: Thread


class ThreadFirstInteraction(_Msg, tag="thread.first_interaction"):
    """The thread row now exists; adopt its id."""

    interaction: str
    thread_id: str
    #: The session resumed this thread rather than opened it. Said, not
    #: guessed from ``interaction``: a thread may well be *called* "resume".
    resume: bool = False


class ThreadRenamed(_Msg, tag="thread.renamed"):
    """The application named the thread (``cl.name_thread``): the history
    row takes the name where it stands, nothing is refetched."""

    thread_id: str
    name: str


class ThreadParent(_Msg, tag="thread.parent"):
    """The thread the current one descends from, for the return button."""

    parent_thread_id: str


class ThreadOpen(_Msg, tag="thread.open"):
    """Navigate to an existing thread of this user."""

    thread_id: str
    keep_transcript: bool = True


# --------------------------------------------------------------------------
# Profile handoff and sidebar
# --------------------------------------------------------------------------


class SessionHandoff(_Msg, tag="session.handoff"):
    """Tear this session down and connect a new one on ``chat_profile``.

    The old name was ``set_chat_profile``, one letter away from the
    in-place ``switch_chat_profile`` while doing something entirely
    different. ``next_thread_id`` is minted server-side and the transit
    record is parked under it; the browser opens ``/thread/<id>`` and the
    server recognises the handoff by the record, not by anything the
    client says.
    """

    chat_profile: str
    next_thread_id: str | None = None
    keep_transcript: bool = False
    has_transit_message: bool = False


class SidebarState(_Msg, tag="sidebar.state"):
    """The element panel, whole, as the session holds it.

    Replaces ``sidebar.set``, which was not a state at all but the last
    thing anybody said about the panel: one slot, no way to ask for it
    back once the user closed it, and a ``key`` whose only power was to
    forbid updates. The panel is now ``session.sidebar`` and this frame is
    a projection of it, so it is idempotent, states every field, and is
    safe to send again on a reconnect or after a refused operation.

    Full rather than partial for the reason ``thread.resume`` is: a client
    that has just reconnected does not know what it missed, and "replace
    everything" is the one reducer with no edge cases.
    """

    #: Raise the panel even where the screen would rather it stayed put.
    #: ``visible`` says where the panel belongs; this says how hard. On a
    #: phone the panel is a full-screen sheet over the feed, and the feed is
    #: where everything that wants an answer lives -- a question, a counter,
    #: a plan notice -- so a frame that merely *raises* the panel there is
    #: applied without the raise and declined (``sidebar.user decline``).
    #: Set by the application's ``Sidebar.show()``/``activate="force"`` and
    #: on the frame answering the person's own ``show``/``preview``/``topic``.
    #: The screen is the client's to judge and it judges by the viewport, not
    #: by the ``device`` a hello carried: ``?device=pc`` pins that label
    #: against the layout, and a server branching on it would cover a phone's
    #: feed with the sheet this rule exists to keep off it. So the server says
    #: what it wants and how badly, and never where it is being read.
    force: bool = False
    slots: list[SidebarSlotRef] = []
    #: The tab on screen. ``None`` only while there are no slots.
    active: str | None = None
    #: ``False`` means the contents are still here and the panel is put
    #: away -- the distinction the old wire could not draw, which is why
    #: closing the panel used to destroy what was in it.
    visible: bool = False
    #: Which revision of the panel this is. The client quotes it back in
    #: ``sidebar.user`` so the server can tell an operation made against
    #: what is on screen from one made against a screen a frame already in
    #: flight has replaced. Monotonic per session, never reset.
    rev: int = 0


class ComposerState(_Msg, tag="composer.state"):
    """What the composer says in this conversation, whole.

    New in this protocol. The placeholder was a translation and the line
    under the field a property of the chat profile, drawn only on the empty
    screen -- neither could say "this thread is running something, and here
    is what typing now does", which changes inside one conversation and more
    than once. So it is session state, like the element panel: the
    application sets it, the session holds it, and this frame is its
    projection -- full, idempotent, and said again on every reconnect.

    Both fields absent is the default, not a blank: the client falls back
    to its translated placeholder and to the profile's ``composer_hint``.
    An empty string is an answer, and means "nothing here".
    """

    #: Replaces the translated placeholder of the input.
    placeholder: str | None = None
    #: Markdown under the composer, in the register of ``composer_hint``.
    hint: str | None = None


class ArtifactsState(_Msg, tag="artifacts.state"):
    """The topics and artifacts of this thread, whole, as the session holds them.

    New in this protocol, and modelled on ``sidebar.state`` rather than on
    ``composer.state``: the active address is changed by both sides -- the
    user through the chip, the application through its agent -- so the
    frame carries a ``rev`` the client quotes back in ``artifacts.user``,
    and a stale quote is answered with this frame again. Full and
    idempotent for the same reason as the panel: it is sent on every
    reconnect, and a client that does not know what it missed needs
    "replace everything".

    Nothing here says "flash the chip". The client decides that from the
    change of ``active`` between two frames of one session; a field for it
    would flash again on every replay after a reload.
    """

    topics: list[ArtifactTopic] = []
    #: In creation order. The tree is drawn from ``parent``, not from the
    #: position, so a child never has to follow its parent here.
    artifacts: list[ArtifactNode] = []
    #: What the next message is about. ``None`` is "nothing in particular"
    #: -- the user cleared the chip -- and is an answer, not an absence.
    active: ArtifactAddress | None = None
    #: ``None`` means the application set no limits, and the client draws no
    #: counter: a counter against no maximum is a number nobody asked for.
    limits: ArtifactLimits | None = None
    #: Monotonic per session; restarts at 0 on a cold resume, as the
    #: panel's does. Bumped by the application's mutations only: an
    #: ``artifacts.user`` applied in silence leaves it where it was (the
    #: client does not bump its copy either), and a stale one is answered
    #: with this frame whole, at the current number.
    rev: int = 0


# --------------------------------------------------------------------------
# Misc
# --------------------------------------------------------------------------


class Toast(_Msg, tag="toast"):
    message: str
    type: ToastType = "info"


class AccountBadge(_Msg, tag="account.badge"):
    """How many things the account page holds that the user has not seen.

    New in this protocol, and pushed rather than polled: the count is the
    application's to know, it changes because of work in the chat, and a
    client asking for it on a timer is wrong for the length of the
    interval. Sent on every hello, after the account page is read, and
    whenever a session says the number moved.
    """

    count: int


ServerMsg = Union[
    SessionReady,
    Error,
    Heartbeat,
    Reload,
    StepUpsert,
    StepUpdate,
    StepDelete,
    StepStreamStart,
    StepStreamToken,
    ElementUpsert,
    ElementRemove,
    ActionAdd,
    ActionRemove,
    AskStart,
    AskEnd,
    TaskIndicator,
    ThreadResume,
    ThreadFirstInteraction,
    ThreadParent,
    ThreadRenamed,
    ThreadOpen,
    SessionHandoff,
    SidebarState,
    ComposerState,
    ArtifactsState,
    Toast,
    AccountBadge,
]

SERVER_TAGS: frozenset[str] = frozenset(
    str(branch.__struct_config__.tag) for branch in get_args(ServerMsg)
)
