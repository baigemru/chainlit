"""What an application reaches the engine with when it is not in a session.

Everything else in the ``cl.*`` API is written for code the engine itself
launched: ``on_message``, a step, an action callback. They read the context
variable and that is how they know which conversation they are in. An
application also has code the engine never launched -- a route of its own, a
webhook a background service calls back on, a scheduled job -- and until this
module existed the only way in from there was to import the transport's
internals and assemble a step by hand, which is what the one consumer did:
five private imports, two hand-built copies of one message, and a comment
recording the ordering rule between a thread's owner and its first step.

So this is the seam, and it is deliberately narrow. Five entries, each of
which answers a question the application cannot answer for itself:

- ``in_thread`` -- run ``cl.*`` code in a conversation the caller is not
  in: the live session when somebody holds the thread, a detached one
  built from the database when nobody does. ``cl.Message``, ``cl.Sidebar``,
  ``cl.Artifacts``, ``cl.user_session`` work the same on both roads; on the
  second, what they would have sent is written down instead and the next
  resume shows it.
- ``deliver_to_thread`` -- where does a message go when the chat may or may
  not be open? The one-message form of ``in_thread``, which also creates a
  thread that does not exist yet. That depends on the session registry,
  which is transport state.
- ``refresh_account_badge`` -- which sockets belong to this user? Same.
- ``persistence`` / ``uow`` -- the engine's own database session, so an
  application storing something of its own next to a thread does it in one
  unit of work with the engine's rows rather than through a second pool.

What is *not* here is a way to reach the runner itself. ``current_runner``
stays in ``chainlit.runner`` and is not exported: an application that holds
the runner holds the transport, and every method on it is a promise this
fork has not made.
"""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import TYPE_CHECKING, Any, AsyncIterator, Mapping, Optional, Sequence

import msgspec

from chainlit.context import drawn_for
from chainlit.runner import current_runner

if TYPE_CHECKING:
    from chainlit.action import Action
    from chainlit.element import Element
    from chainlit.persistence.config import Persistence, UnitOfWork

__all__ = [
    "ThreadScope",
    "deliver_to_thread",
    "in_thread",
    "persistence",
    "refresh_account_badge",
    "uow",
]


class ThreadScope(msgspec.Struct, frozen=True):
    """Where ``in_thread`` put the caller.

    ``live`` is the one thing worth branching on, and rarely: a toast or a
    sound makes sense only when somebody is there to see it. Everything the
    ``cl.*`` API draws is drawn on both roads.
    """

    thread_id: str
    #: A session holds the thread: frames go out now. ``False``: a detached
    #: session wrote rows, and the next resume of the thread shows them.
    live: bool
    user_identifier: Optional[str] = None


def in_thread(
    thread_id: str,
    *,
    user_identifier: Optional[str] = None,
    turn: Optional[str] = None,
    graph: Optional[str] = None,
) -> "AbstractAsyncContextManager[ThreadScope]":
    """Run ``cl.*`` code inside a conversation from outside any session.

    ``async with cl.host.in_thread(tid) as scope:`` -- and inside it
    ``cl.Message(...).send()``, ``cl.Sidebar.set_slot``,
    ``cl.Artifacts.upsert``, ``cl.user_session`` behave as they do in
    ``on_message`` of that thread. Two roads, chosen by the engine:

    - **a session holds the thread** (connected, or inside its disconnect
      grace): the scope is bound to it, so the panel and the artifacts change
      on screen now, in the transcript a reload replays, in the session's
      ordered writer. A session still in the middle of its resume is waited
      for first, so nothing is written into a model the resume replaces;
    - **nobody does**: a detached session is built from the stored thread
      exactly as a cold resume builds one -- transcript, panel, composer,
      artifacts, ``user_session`` -- and the scope is bound to it. Frames
      are refused on the spot (there is no socket); the rows, the panel's
      ``__sidebar`` and elements (``forId`` NULL), the ``__artifacts`` tree
      and the steps are written through its writer, which is drained on the
      way out. The thread is held against every other writer that goes
      around a session while the scope is open, a resume arriving meanwhile
      included -- it waits and reads what the scope wrote. **Keep the body
      short**: a person opening the thread is waiting on it.

    Inside the thread already (its own ``on_message``, or a scope opened
    higher up), the scope in force is reused, so nesting cannot deadlock.

    ``user_identifier``, when given, must own the thread (``PermissionError``
    otherwise) -- the check an HTTP route acting on somebody's behalf owes.

    ``graph`` is the graph whose run the block works for -- an agent's
    operation passes the one its grant names (``GrantClaims.graph``). The
    messages the block draws are that run's tool output, in the graph's
    history already, and its feed journal never tells them back
    (``AGENT_MARK``) -- in a turn or at the root alike.

    ``turn`` places what the block draws in the feed: the step id of the
    turn the work belongs to -- an agent's operation passes the one its run
    grant names (``GrantClaims.turn``). While that turn is still being
    answered in the session, the block's cards and messages are lines of
    it, ordered by birth beside the turn's own; otherwise, and without
    ``turn``, they go to the root. Inside the thread already, the steps in
    force are kept and ``turn`` is not read.

    Raises:
        LookupError: nobody holds the thread and it is not in the database.
        RuntimeError: nobody holds it and there is no persistence.
    """
    scope = current_runner().in_thread(
        thread_id, user_identifier=user_identifier, turn=turn
    )
    return _drawing_for(scope, graph) if graph else scope


@asynccontextmanager
async def _drawing_for(
    scope: "AbstractAsyncContextManager[ThreadScope]", graph: str
) -> AsyncIterator[ThreadScope]:
    token = drawn_for.set(graph)
    try:
        async with scope as bound:
            yield bound
    finally:
        drawn_for.reset(token)


async def deliver_to_thread(
    thread_id: str,
    content: str,
    *,
    author: Optional[str] = None,
    id: Optional[str] = None,
    metadata: Optional[Mapping[str, Any]] = None,
    user_identifier: Optional[str] = None,
    actions: Optional[Sequence["Action"]] = None,
    elements: Optional[Sequence["Element"]] = None,
) -> str:
    """Put a message in a conversation from outside any session.

    Whether the person is sitting in that chat right now is not the caller's
    question -- it is the registry's, and the answer changes between the
    moment a job starts and the moment it finishes. Pass the message and let
    the engine take whichever road exists:

    - a session is holding the thread (connected, or inside its disconnect
      grace): the message goes out on the socket, into the transcript the
      reconnect replays, and into that session's ordered writer;
    - nobody is: the row is written on its own, with the thread's owner
      patched in first so the conversation shows up in their history, and
      the thread's ``updatedAt`` bumped so it sorts as of now.

    ``id`` is the caller's handle on repetition. A webhook that may be
    delivered twice should mint the same id both times: the step is upserted,
    so the second delivery replaces the first instead of doubling it.
    ``metadata`` reaches the row and the client verbatim -- ``{"anchor":
    "none"}`` is how a result that arrives mid-conversation lands without
    dragging the view away from what the person is reading. ``actions`` go
    under the message on either road: on screen now, or with the row, to be
    drawn when the thread is next opened. ``elements`` do the same, as
    rows filed under the message by their own ids -- a ``CustomElement``
    delivered into a closed tab is there when the thread is opened, and a
    later ``update()`` of the same id replaces it. Only a ``CustomElement``
    or an element given a ``url`` is accepted: there is no session to
    upload a blob through, and a refusal that depended on whether the tab
    was open would be a bug found in production.

    Returns ``"live"`` or ``"stored"``, for a caller that logs which road it
    took. Raises ``RuntimeError`` when there is neither a session nor
    persistence, rather than answering "delivered" about a dropped message,
    and ``ValueError`` for an element that needs a blob uploaded.

    Args:
        thread_id (str): The conversation to deliver into.
        content (str): The message text.
        author (Optional[str]): The name it is shown under; the app's own by default.
        id (Optional[str]): A stable step id, for a delivery that may repeat.
        metadata (Optional[Mapping[str, Any]]): Stored and sent as given.
        user_identifier (Optional[str]): The thread's owner, when the caller knows it.
        actions (Optional[Sequence[Action]]): Buttons under the message.
        elements (Optional[Sequence[Element]]): Elements under the message.

    Returns:
        str: ``"live"`` if a session was told, ``"stored"`` if a row was written.
    """
    return await current_runner().deliver_to_thread(
        thread_id,
        content,
        author=author,
        id=id,
        metadata=metadata,
        user_identifier=user_identifier,
        actions=actions,
        elements=elements,
    )


async def refresh_account_badge(user: Any) -> None:
    """Recount the account badge for ``user`` and push it to every session.

    ``cl.context.emitter.refresh_account_badge()`` is the same thing from
    inside a session. This is the form for code that has a user and no
    session -- the job that granted the thing the badge is counting.

    Silent when the application declared no ``@cl.on_account_badge``: there
    is no number, so there is no frame. Raises whatever the hook raises.

    Args:
        user (Any): The user whose sessions should be told; only ``.identifier`` is read.
    """
    await current_runner().refresh_account_badge(user)


def persistence() -> Optional["Persistence"]:
    """The engine's database wiring, or ``None`` if it is running without one.

    For an application that needs the storage client or the SQLAlchemy config
    itself. For reading and writing rows, ``uow()`` is the shorter road.

    Returns:
        Optional[Persistence]: The wiring, or ``None``.
    """
    return current_runner().persistence


def uow() -> "AbstractAsyncContextManager[UnitOfWork]":
    """One database session with the engine's five services bound to it.

    ``async with cl.uow() as unit:`` -- ``unit.threads``, ``unit.steps``,
    ``unit.elements``, ``unit.users``, ``unit.feedbacks``. Commits on a clean
    exit, rolls back on an exception, and owns the connection: this is the
    form for code outside a request, which is all of this module's callers.

    An application's own tables go in an application's own session. What this
    is for is reading or amending the engine's rows -- a thread's metadata, a
    step somebody's job produced -- without a second pool and without a
    second copy of the schema.

    Raises ``RuntimeError`` when the application runs without persistence.

    Returns:
        AbstractAsyncContextManager[UnitOfWork]: The unit of work, unentered.
    """
    wiring = current_runner().persistence
    if wiring is None:
        raise RuntimeError(
            "This Chainlit application runs without persistence, so there is "
            "no unit of work to open."
        )
    return wiring.uow()
