"""Client → server messages.

One ``msgspec.Struct`` per message, gathered into the ``ClientMsg`` tagged
union discriminated on ``t`` — the same tag field the server union uses, so
a transport can dispatch both directions with one decoder shape.
"""

from __future__ import annotations

from typing import Literal, Union, get_args

import msgspec

from chainlit.protocol.payloads import ArtifactAddress, AskReplyValue, FileRef, Step

__all__ = [
    "CLIENT_TAGS",
    "ArtifactsOp",
    "ArtifactsUser",
    "AskReply",
    "ClientMsg",
    "HeartbeatAck",
    "Hello",
    "MessageSend",
    "SessionClear",
    "SidebarOp",
    "SidebarUser",
    "Stop",
]


class _Msg(msgspec.Struct, tag_field="t", rename="camel", omit_defaults=True):
    """Base of every client message. ``t`` carries the tag."""


# --------------------------------------------------------------------------
# Lifecycle
# --------------------------------------------------------------------------


class Hello(_Msg, tag="hello"):
    """The handshake, as the first frame on an open socket.

    Collapses socket.io's ``connect`` auth dict and the separate
    ``connection_successful`` event into one message. Splitting them was
    the source of the ordering hazard the old code works around all over
    ``socket.py``: the client flushed its send buffer *before* emitting
    ``connection_successful``, so buffered events could reach a
    half-initialised session.
    """

    # No session id: the server mints it and names it in ``session.ready``.
    # The thread is the identity a client may offer, and only a thread.
    client_type: Literal["webapp", "teams", "slack", "discord"] = "webapp"
    #: The screen class the client computed for itself, for cutting the
    #: funnel by device. Analytics only: nothing on the server branches on
    #: it, and a client that never sends it is a client with no funnel, not
    #: a client with less of a session.
    device: Literal["mobile", "pc"] | None = None
    thread_id: str | None = None
    chat_profile: str | None = None
    user_env: dict[str, str] = {}
    # True only on the first connect after a full page load: the browser is
    # holding nothing, so the replay must rebuild the whole screen. The
    # session itself survives a reload either way -- it is keyed by thread.
    page_load: bool = False
    protocol_version: int = 1


class HeartbeatAck(_Msg, tag="hb.ack"):
    """Answer to a server ``hb``. New in this protocol."""

    seq: int = 0


class SessionClear(_Msg, tag="session.clear"):
    """Drop the session on disconnect instead of keeping it warm."""


class Stop(_Msg, tag="stop"):
    """Cancel the running task, the hooks and any pending ask."""


# --------------------------------------------------------------------------
# Messages
# --------------------------------------------------------------------------


class MessageSend(_Msg, tag="message.send"):
    message: Step
    file_references: list[FileRef] = []
    #: What the address chip showed when the user pressed send -- the
    #: client's claim, not the server's model. Taken from the screen because
    #: the agent may have moved the address with a frame still in flight,
    #: and a message belongs to what the user was looking at. A field rather
    #: than a key in ``message.metadata``: the server checks it against the
    #: session's tree and drops an address that names nothing, and that
    #: dict is the application's to receive untouched. ``None`` is "about
    #: nothing in particular" -- the chip cleared, or no tree at all.
    address: ArtifactAddress | None = None


# --------------------------------------------------------------------------
# Asks
# --------------------------------------------------------------------------


class AskReply(_Msg, tag="ask.reply"):
    """The user's answer to ``ask.start``.

    A plain message, never a request/response ack: it must survive being
    buffered across a reconnect, which a socket.io ack (bound to the socket
    id) does not.
    """

    step_id: str
    value: AskReplyValue


# --------------------------------------------------------------------------
# The element panel
# --------------------------------------------------------------------------


SidebarOp = Literal["hide", "show", "activate", "close", "preview", "topic", "decline"]


class SidebarUser(_Msg, tag="sidebar.user"):
    """Something the user did to the element panel.

    New, and the half the old wire never had: the panel was a frame the
    server sent and forgot, so "closed" was spelled by the client throwing
    its own copy away, and "open it again" could not be spelled at all.

    The server answers it by *silence* when the operation only moves a
    scalar -- ``hide``, ``show``, ``activate``. The client has already
    applied those, and an echo would redraw the intermediate state of a
    fast hide-then-show. ``close`` and ``preview`` change the slot list, and
    so does every refusal, and both answer with the whole ``sidebar.state``.

    ``slot`` addresses ``activate`` and ``close``; ``elementId`` addresses
    ``preview`` and names an element of the conversation, which the server
    resolves for itself rather than trusting a payload from the browser;
    ``topic`` addresses ``topic`` -- the person tapped a topic in the
    history, and its tab (``ws/sidebar.topic_slot``) opens or replaces the
    previous topic's; ``rev`` says which state the user was looking at when
    they acted. ``topic`` is structural, like ``preview``.
    """

    op: SidebarOp
    slot: str | None = None
    element_id: str | None = None
    topic: str | None = None
    #: The ``rev`` of the last ``sidebar.state`` this client was shown. A
    #: scalar operation is answered with silence only while it still
    #: matches: otherwise the click was made against a screen a frame in
    #: flight has already replaced, and silence would leave the two sides
    #: parted with nothing left to correct them.
    rev: int = 0


# --------------------------------------------------------------------------
# Topics and artifacts
# --------------------------------------------------------------------------


ArtifactsOp = Literal["select", "open"]


class ArtifactsUser(_Msg, tag="artifacts.user"):
    """The user moved the address: by the registry, the history tree or an
    artifact's card in the feed.

    New. Answered the way ``sidebar.user`` answers a scalar move: by
    silence while ``rev`` is still the session's, because the client has
    already drawn the result; a stale ``rev`` or an address that names
    nothing is answered with the whole ``artifacts.state``.

    As with the panel, a move applied in silence does **not** bump ``rev``:
    the client does not move its own revision for a local op, so a bump on
    the server would make the next tap look stale and cost a full frame.
    ``rev`` moves only on the application's mutations.

    ``open`` is ``select`` as far as the address goes. It differs in what
    the client does to the panel by itself -- activate *and* raise -- and in
    what the application hook is told. The panel half is deliberately not
    the server's: an answer without ``force`` is not allowed to raise the
    panel on a phone, so a server-driven "open" would open nothing there.
    No ``sidebar.state`` is ever sent in reply to this.
    """

    op: ArtifactsOp
    topic: str | None = None
    aid: str | None = None
    #: The ``rev`` of the last ``artifacts.state`` this client was shown --
    #: unchanged by its own silent moves, which do not bump it on either side.
    rev: int = 0


ClientMsg = Union[
    Hello,
    HeartbeatAck,
    SessionClear,
    Stop,
    MessageSend,
    AskReply,
    SidebarUser,
    ArtifactsUser,
]

CLIENT_TAGS: frozenset[str] = frozenset(
    str(branch.__struct_config__.tag) for branch in get_args(ClientMsg)
)
