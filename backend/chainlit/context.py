"""The per-coroutine context every ``cl.*`` call reads.

A context variable, because the application's callbacks run as tasks the
transport creates, and the session those tasks belong to has to travel with
them without being passed through every signature. Whoever launches a
callback sets it (see ``chainlit.runner``); nothing else may.
"""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from typing import TYPE_CHECKING, Optional, Tuple

if TYPE_CHECKING:
    from chainlit.emitter import Emitter
    from chainlit.step import Step
    from chainlit.ws.session import Session

__all__ = [
    "CL_RUN_NAMES",
    "ChainlitContext",
    "ChainlitContextException",
    "context",
    "context_var",
    "get_context",
    "init_context",
    "local_steps",
    "open_run",
    "open_step",
]

CL_RUN_NAMES = ["on_chat_start", "on_message"]


class ChainlitContextException(Exception):
    def __init__(self, msg: str = "Chainlit context not found", *args: object):
        super().__init__(msg, *args)


class ChainlitContext:
    """One session and its emitter, as seen from inside a callback."""

    __slots__ = ("emitter", "loop", "session")

    def __init__(self, session: "Session", emitter: "Emitter") -> None:
        self.loop = asyncio.get_running_loop()
        self.session = session
        self.emitter = emitter

    @property
    def current_step(self) -> Optional["Step"]:
        return open_step()

    @property
    def current_run(self) -> Optional["Step"]:
        return open_run()


context_var: ContextVar[ChainlitContext] = ContextVar("chainlit")

#: The steps this coroutine is inside, outermost first -- where what it
#: draws goes in the feed. A tuple, replaced and never changed in place: a
#: task inherits its creator's chain by ``contextvars`` copy, and a list
#: changed in place by the creator (a step closing) moved the child's lines
#: from one parent to another depending on which task ran first.
local_steps: ContextVar[Tuple["Step", ...]] = ContextVar("local_steps", default=())

#: The graph whose run this coroutine draws for -- an operation of the run,
#: through ``in_thread(graph=...)``. What it draws is the graph's tool output,
#: in its history already: the lines carry ``AGENT_MARK`` so its feed journal
#: never tells them back, whichever turn (or none) they land in.
drawn_for: ContextVar[Optional[str]] = ContextVar("drawn_for", default=None)


def open_step() -> Optional["Step"]:
    """The innermost step of the chain that is still open: the parent of a new line.

    The one rule of place in the feed. A closed step -- its ``end`` set by
    its block, its turn answered or stopped -- is skipped: a line drawn
    after it closed (a background task the turn launched, an operation that
    came late) is not part of it, and goes to the next open step out, or to
    the root, in the order it was drawn.
    """
    for step in reversed(local_steps.get()):
        if step.end is None:
            return step
    return None


def open_run() -> Optional["Step"]:
    """The open turn of the chain -- the ``on_message``/``on_chat_start`` run -- if any."""
    for step in local_steps.get():
        if step.end is None and step.name in CL_RUN_NAMES and step.type == "run":
            return step
    return None


def init_context(
    session: "Session", emitter: Optional["Emitter"] = None
) -> ChainlitContext:
    """Bind the current task to ``session``. Returns what it bound."""
    if emitter is None:
        from chainlit.emitter import Emitter

        emitter = Emitter(session)
    ctx = ChainlitContext(session, emitter)
    context_var.set(ctx)
    return ctx


def get_context() -> ChainlitContext:
    try:
        return context_var.get()
    except LookupError as error:
        raise ChainlitContextException from error


class _ContextProxy:
    """``cl.context`` -- resolves the variable on every attribute access.

    A proxy rather than a module-level object, because the object differs
    per task and a module-level name is bound once. Ten lines that replace a
    dependency.
    """

    __slots__ = ()

    def __getattr__(self, name: str) -> object:
        return getattr(get_context(), name)

    def __repr__(self) -> str:
        return "<chainlit.context>"


context: ChainlitContext = _ContextProxy()  # type: ignore[assignment]
