"""The application, as the transport sees it.

``ChainlitPlugin`` builds one of these and hands it to the websocket in
three pieces: ``make_session`` for every id that arrives, ``on_arrival`` and
``on_ready`` around the handshake, ``on_disconnect`` after it. The session
holds it as its ``runner`` for everything the client can say afterwards.

Every entry into the application's code goes through ``_bind``: it sets the
context variable the ``cl.*`` API reads, and it is the *only* thing that
does. A callback that finds no context is a callback launched from
somewhere else, and that is the bug to fix.

What this module does not do is decide what a reconnect means. That is the
handshake's job (``chainlit.ws.handshake``); this module is told the outcome
and reacts to it.
"""

from __future__ import annotations

import asyncio
import uuid
from contextlib import asynccontextmanager
from typing import (
    TYPE_CHECKING,
    Any,
    AsyncIterator,
    Awaitable,
    Mapping,
    Optional,
    Sequence,
)

import msgspec

from chainlit import persist
from chainlit.account import decode_stored
from chainlit.account_badge import push_account_badge
from chainlit.context import CL_RUN_NAMES, context_var, init_context, local_steps
from chainlit.controllers.project import hide_resume_deleted
from chainlit.emitter import Emitter
from chainlit.logger import logger
from chainlit.persistence.config import isolated
from chainlit.persistence.records import (
    ElementRecord,
    StepRecord,
    ThreadDetail,
    ThreadPatch,
)
from chainlit.persistence.writer import (
    PatchThread,
    SaveStep,
    SessionWriter,
    WriterRegistry,
)
from chainlit.protocol.payloads import (
    Action as ActionPayload,
    ArtifactAddress,
    AskTextReply,
    AskTextSpec,
    Element,
    FileRef,
    Step,
)
from chainlit.utils import utc_now
from chainlit.ws.agent_runs import AGENT_RUNS_META_KEY, agent_runs_from_meta
from chainlit.ws.artifacts import ARTIFACTS_META_KEY, artifacts_from_meta
from chainlit.ws.composer import (
    COMPOSER_META_KEY,
    state_from_meta as composer_from_meta,
)
from chainlit.ws.handshake import Arrival
from chainlit.ws.registry import SessionRegistry
from chainlit.ws.session import PendingAsk, Session, TranscriptEntry
from chainlit.ws.sidebar import SIDEBAR_META_KEY, state_from_meta

if TYPE_CHECKING:
    from chainlit.action import Action
    from chainlit.element import Element as ElementObject
    from chainlit.host import ThreadScope
    from chainlit.persistence.config import Persistence
    from chainlit.protocol.client import Hello
    from chainlit.transit_store import TransitStore

__all__ = ["ApplicationRunner", "ThreadStoreAdapter"]

# How long a session survives its socket. The old default; a reload takes
# well under it and a closed tab is gone for good after it.
DEFAULT_SESSION_TIMEOUT = 300.0

NORMAL_CLOSURE = 1000
"""RFC 6455's ordinary goodbye, for a socket closed because its session was
released rather than because anything went wrong. Not in ``CloseCode``, which
is the private-use 4000-4999 range by definition and carries only the codes
this protocol invented."""

DEFAULT_INTERRUPTED_ASK_MESSAGE = (
    "The action was interrupted and has to be started again."
)
"""What the feed says where a question used to be.

English, and overridable in one line of ``config.toml``
(``project.interrupted_ask_message``), for the same reason
``"Task manually stopped."`` is: this is a row in somebody's thread, not a
label in the client bundle, so it cannot come from the browser's locale.
"""


DEFAULT_STOP_MESSAGE = "Task manually stopped."
"""What the feed says after Stop, unless ``project.stop_message`` says
otherwise. ``""`` there means the engine says nothing: the application's
``@cl.on_stop`` has its own words, and two lines about one stop is one too
many."""


def _identifier(user: Any) -> Optional[str]:
    return getattr(user, "identifier", None) if user is not None else None


def _disabled(session: Any, action_id: str) -> bool:
    """The button is on screen faded: the application has disabled it."""
    return any(
        a.id == action_id and a.disabled
        for entry in session.transcript
        for a in entry.actions
    )


def _is_text_answer(step: Step) -> bool:
    """A user message that can answer a text question, and nothing else.

    Narrow on purpose: it runs before ``on_message``, and a message carrying
    a command or an attachment is a message, not an answer.
    """
    return (
        step.type == "user_message"
        and step.command is None
        and isinstance(step.output, str)
    )


class ApplicationRunner:
    """Runs ``config.code`` on behalf of sessions."""

    def __init__(
        self,
        config: Any,
        *,
        registry: SessionRegistry,
        persistence: Optional["Persistence"] = None,
        transit: Optional["TransitStore"] = None,
        session_timeout: float = DEFAULT_SESSION_TIMEOUT,
    ) -> None:
        self.config = config
        self.registry = registry
        self.persistence = persistence
        self.transit = transit
        self.session_timeout = session_timeout
        self.writers = WriterRegistry()
        self._background: set["asyncio.Task[Any]"] = set()
        #: One lock per thread somebody is writing to without a session --
        #: ``in_thread``'s detached scope, ``deliver_to_thread``'s stored road
        #: -- and taken by the resume's read, so a thread is never read half
        #: written. ``[lock, holders]``, dropped when the last holder leaves.
        self._gates: dict[str, list[Any]] = {}
        # The process runs one application, so the functions an application
        # calls from outside a session -- an HTTP route of its own, a webhook
        # -- have somewhere to find it. Set here rather than by the plugin so
        # that constructing a runner is the whole of the wiring; a test that
        # builds a second one is the process's runner from then on, which is
        # what "the process's runner" has to mean.
        global _current
        _current = self

    # --------------------------------------------------------------- helpers

    @property
    def code(self) -> Any:
        return self.config.code

    def _bind(self, session: Session) -> Emitter:
        emitter = Emitter(session, transit=self.transit)
        init_context(session, emitter)
        return emitter

    def _launch(
        self, session: Session, coro: Awaitable[Any], *, slot: str = "current_task"
    ) -> "asyncio.Task[Any]":
        """Run application code as a task the session owns.

        The context is bound inside the task, so it travels with the
        coroutine and not with whoever created it. A callback starts in no
        step: its lines go to the root unless it opens one (``on_message``
        opens its turn).
        """

        async def run() -> Any:
            self._bind(session)
            local_steps.set(())
            try:
                return await coro
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Callback failed in session %s", session.id)
                return None

        task = asyncio.create_task(run())
        setattr(session, slot, task)
        # The spinner is level state derived from the session's tasks, and
        # the client only hears about it when told. Launching lit it; the
        # task ending has to put it out, or the composer stays locked for
        # as long as the session lives -- which is exactly what happened.
        task.add_done_callback(lambda _: self._resync_after(session))
        return task

    def launch_background(
        self, session: Session, coro: Awaitable[Any]
    ) -> "asyncio.Task[Any]":
        """Run application code as work that does not hold the composer shut.

        Same task, same bound context, same spinner as ``_launch`` -- the one
        difference is where the handle is kept. A foreground turn lives in a
        slot, so the next one replaces it, which is right: there is one
        current turn. Background work lives in a set, because the whole point
        is that a message arriving next starts its own ``on_message`` beside
        it. A slot here would silently drop the running task's handle, and a
        task nothing holds is one ``stop`` cannot cancel and teardown cannot
        reap -- it would keep running in a conversation nobody is in.

        Not detached from the session: a stop stops it, a release cancels it.
        Background means "the person may keep typing", not "outlives the
        chat". Work that has to outlive the chat belongs to the application,
        and comes back in through ``cl.deliver_to_thread``.

        Its place in the feed is its launcher's: the steps it was launched
        inside, taken now and fixed. While the launching turn is open, the
        work draws into it; once the turn is answered or stopped, into the
        root (``context.open_step``).
        """
        steps = local_steps.get()

        async def run() -> Any:
            self._bind(session)
            local_steps.set(steps)
            try:
                return await coro
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Background task failed in session %s", session.id)
                return None

        task = asyncio.create_task(run())
        session.background_tasks.add(task)
        task.add_done_callback(session.background_tasks.discard)
        task.add_done_callback(lambda _: self._resync_after(session))
        self._bind(session).resync_task_indicator()
        return task

    def _resync_after(self, session: Session) -> None:
        # Nobody to tell while the socket is gone: the reconnect's replay
        # ends with the spinner's current truth anyway, and a level frame
        # queued now would only arrive ahead of session.ready, stale.
        if session.outbound.closed or not session.connected:
            return
        Emitter(session, transit=self.transit).resync_task_indicator()

    # ---------------------------------------------------------- construction

    def make_session(
        self, thread_id: Optional[str], hello: "Hello", user: Any
    ) -> Session:
        """A session for a conversation the registry has decided is free.

        The handle is minted here and nowhere else: the client offers a
        thread, never a session id, so nothing it says can name an object
        the server is holding. With no thread to go into -- a first visit,
        or a thread that turned out to be somebody else's -- the
        conversation is minted too, and ``session.ready`` is what tells the
        browser which address it ended up at.
        """
        thread_id = thread_id or str(uuid.uuid4())
        session = Session(
            id=str(uuid.uuid4()),
            runner=self,
            user=user,
            thread_id=thread_id,
            chat_profile=hello.chat_profile,
            client_type=hello.client_type,
            device=hello.device,
            user_env=dict(hello.user_env or {}),
        )
        if self.persistence is not None:
            # Held until the first interaction: a session that never says
            # anything leaves no rows behind.
            session.writer = SessionWriter(
                self.persistence,
                thread_id,
                registry=self.writers,
                hold_until_interaction=True,
            ).start()
        return session

    def reload_clients(self) -> None:
        """Tell every connected client to drop its session and reload.

        The dev file-watcher's signal: the module was rebuilt, and whatever
        the sessions hold was built by the old one.
        """
        from chainlit.protocol.server import Reload

        for entry in list(self.registry):
            session = entry.session
            if isinstance(session, Session):
                session.send(Reload())

    # ------------------------------------------------------------- handshake

    async def on_arrival(self, arrival: Arrival) -> None:
        """Decide what this hello means. The one place that decides it.

        State only -- nothing here may send, because ``session.ready`` has
        not gone out yet -- and the decision is recorded on the ``Arrival``
        for ``on_ready`` to act on. Including ``chat_started``, which is set
        here and nowhere else: a reconnect of this session arrives as
        ``kept`` and returns on the first line, so a chat marked as started
        only when its hooks are launched would look unstarted to the next
        socket, and ``on_chat_start`` would run a fresh wizard under a
        conversation that was already restored.
        """
        try:
            await self._decide_arrival(arrival)
        finally:
            # Whatever was decided, the model is what it is going to be: from
            # here a write from outside lands on the state the client is
            # about to be shown, not on one the resume is about to replace.
            arrival.session.settled.set()

    async def _decide_arrival(self, arrival: Arrival) -> None:
        session = arrival.session
        if arrival.outcome.value == "kept":
            return

        # The handover is read first, and its presence is the answer to
        # "what is this connection?". A record parked under this thread was
        # minted by the switch the user just made, so the thread is theirs
        # by construction and there is nothing in the database to resume:
        # going to storage would find no rows and disown the conversation
        # the switch created a second ago.
        if not await self._claim_transit(session):
            if await self._resume(session, arrival):
                return
        if not session.chat_started and self.code.on_chat_start:
            # The flag is read as well as written: a session can reach this
            # branch already started -- one minted for a handover carries
            # the chat it was handed -- and a second beginning would put a
            # fresh greeting under a conversation already in progress.
            session.chat_started = True
            arrival.start_chat = True

    async def _claim_transit(self, session: Session) -> bool:
        """Take the record a profile switch parked under this thread.

        Returns whether there was one, which is how ``on_arrival`` tells a
        handover from a resume: the thread was minted by the switch, so it
        exists nowhere but here.
        """
        if self.transit is None or session.first_interaction or not session.thread_id:
            return False
        record = await self.transit.claim(session.thread_id, _identifier(session.user))
        if record is None:
            return False
        session.parent_thread_id = record.parent
        if record.value is None:
            return True
        session.state["transit_message"] = record.value
        name = record.value if isinstance(record.value, str) and record.value else None
        # Silently: this runs before ``session.ready``, and the replay
        # announces the first interaction itself.
        await persist.open_thread(
            session, name or session.chat_profile or "transit", announce=False
        )
        return True

    async def _resume(self, session: Session, arrival: Arrival) -> bool:
        """Load the thread this session was opened on, if it is the user's.

        Only ever reached for a conversation nobody is live in: one that is
        held is ``kept`` in the handshake and never gets here. So this is
        the cold path -- the reaper came and went, or the thread was opened
        from the history -- and every miss is final.

        Ownership is checked before anything else and regardless of which
        hooks the application registered: a session that keeps a thread id
        it does not own would write its next message into somebody else's
        conversation, so a refused thread is *disowned* -- the session gets a
        fresh id and a fresh writer -- not merely left unreplayed.

        Nothing here refuses out loud. A thread that is not in the database
        is a stale address or a name this connection has no business
        knowing about, and neither is worth an error frame: the session is
        disowned and ``session.ready`` names the thread it ended up with.
        """
        if self.persistence is None or session.first_interaction:
            return False
        thread_id = session.requested_thread_id
        identifier = _identifier(session.user)
        if not thread_id:
            # Nothing was asked for: the session keeps the thread it was
            # minted with, and there is nothing to look up or to miss.
            return False

        # Under the thread's gate: ``in_thread`` may be writing this thread
        # through a detached session right now, and the read has to see its
        # rows, not half of them. Released before the restore, which reads
        # only what was fetched here.
        async with self.thread_gate(thread_id):
            async with self.persistence.uow() as unit:
                detail = await unit.threads.get_detail(thread_id)
        if detail is None:
            # A conversation that is not there, and not one this connection
            # could be in the middle of: a live thread of this user's is
            # ``kept`` and never reaches here, so a miss is either a stale
            # address or a stranger's. Nothing is said about it: the session
            # is given a thread of its own and ``session.ready`` names it,
            # which is how the client learns the address it asked for is
            # not the one it got.
            # The error frame that used to go out instead told the client
            # something it could not act on and left it on a loader for a
            # thread that would never become current.
            await self._disown_thread(session)
            return False
        if identifier is None or detail.user_identifier != identifier:
            # Not found, not forbidden: whether somebody else's thread
            # exists is not this user's to learn. Silent for the same
            # reason -- a refusal is an answer about a row.
            await self._disown_thread(session)
            return False
        if not (self.code.on_chat_resume or self.code.on_thread_ready):
            # The app has nothing to resume *into*, so this is a fresh chat
            # -- but the session arrived bound to the requested thread, and
            # left that way its greeting and the user's next message would
            # quietly append to the old conversation's rows. Disowned, not
            # refused: the thread exists and is theirs, the application just
            # does not do resumes, which has always meant "start over".
            await self._disown_thread(session)
            return False

        # No record can be parked under this thread: transit keys are
        # threads now, ``on_arrival`` claims before it resumes, and a
        # claim that found something never reaches this method at all.

        cards = self._restore_into(session, detail)
        session.first_interaction = "resume"
        session.resumed_thread_id = thread_id
        # A resume *is* the start of this chat.
        session.chat_started = True
        if session.writer is not None:
            session.writer.open_gate()
        # The replay sends it as a snapshot; ``on_ready`` hands the same dict
        # to the hooks once the screen has been rebuilt from it.
        arrival.resumed_thread = _thread_dict(detail, cards)
        return True

    def _restore_into(self, session: Session, detail: ThreadDetail) -> dict[str, str]:
        """Rebuild a session's engine state from a stored thread, in place.

        The cold half of a resume, shared with ``in_thread``'s detached
        session: both have to hold exactly what a reload would show --
        transcript, panel, composer, artifacts, the agent runs, the
        application's ``user_session`` -- or a write made through one of
        them would be made against a different picture of the thread than
        the next reader gets. ``detail`` is filtered and split in place (the
        panel's rows leave ``elements``, the engine's keys leave
        ``metadata``), so the caller may build the hooks' dict from it
        afterwards. Returns the card steps, ``{step id: artifact id}``.
        """
        # Filtered before anything reads it: the hooks and the client both
        # get a thread already free of the steps a resume takes away.
        hide_resume_deleted(detail, self.registry)

        # The element panel's rows, taken out of the thread before anything
        # is built from it. They hang off no step, so ``forId`` is NULL and
        # that is what names them. Left in, a fifty-card panel would go out
        # twice -- once inside ``thread.resume``, once again as the upserts
        # ``restore()`` sends ahead of the panel frame -- and the dict
        # ``on_chat_resume`` receives would be mostly panel.
        # The lookup below is over *every* row, though: a feed element the
        # application put in a tab keeps its step, so its row is not a panel
        # row, and the tab still has to find it.
        all_rows = list(detail.elements)
        detail.elements = [row for row in detail.elements if row.for_id is not None]

        # The engine's half of the metadata is read here and goes no further:
        # the dict ``on_chat_resume`` receives is the same one the snapshot is
        # built from, and neither is the place for the panel's record.
        engine_metadata, metadata = persist.split_engine_metadata(detail.metadata)
        detail.metadata = metadata
        session.state.update(
            # ``device`` joins the excluded mirrors for the same reason: it
            # describes the connection reading the thread, not the thread. A
            # chat begun on a phone must not label a desktop resume "mobile".
            {
                k: v
                for k, v in metadata.items()
                if k not in ("env", "client_type", "device")
            }
        )
        if profile := metadata.get("chat_profile"):
            session.chat_profile = profile
        session.parent_thread_id = detail.parent_thread_id
        # Before the transcript, which needs it: a step is an artifact's card
        # because a node of this tree names it, not because its metadata
        # says so -- that dict is the browser's to fill.
        session.artifacts = artifacts_from_meta(engine_metadata.get(ARTIFACTS_META_KEY))
        cards = dict(session.artifacts.card_steps())
        session.transcript[:] = _transcript_of(detail, cards)
        # Only on this path. A session that is merely reconnecting is
        # ``kept`` and never reaches here, and its panel is the live model --
        # rebuilding it from rows would undo whatever the application has
        # done to it since.
        session.sidebar = state_from_meta(
            engine_metadata.get(SIDEBAR_META_KEY),
            [
                msgspec.convert(_present(msgspec.to_builtins(row)), Element)
                for row in all_rows
            ],
        )
        # Beside the panel and for its reason: what the composer said is the
        # engine's record, and an application that set it once should not
        # have to say it again in ``on_chat_resume``.
        session.composer = composer_from_meta(engine_metadata.get(COMPOSER_META_KEY))
        # Read here and acted on in ``_resume_hooks``: which runs this thread
        # still owes an ending is the engine's record, and nothing may talk to
        # the Agent Server before ``session.ready`` has gone out.
        session.agent_runs = agent_runs_from_meta(
            engine_metadata.get(AGENT_RUNS_META_KEY)
        )
        return cards

    async def _disown_thread(self, session: Session) -> None:
        """Give the session a thread of its own, and a writer to match."""
        session.thread_id = str(uuid.uuid4())
        self.registry.set_thread(session.id, session.thread_id)
        old = session.writer
        session.writer = None
        if isinstance(old, SessionWriter):
            await old.aclose()
        if self.persistence is not None:
            session.writer = SessionWriter(
                self.persistence,
                session.thread_id,
                registry=self.writers,
                hold_until_interaction=True,
            ).start()

    async def on_ready(self, arrival: Arrival) -> None:
        """The screen is rebuilt; now the application may speak.

        Carries out what ``on_arrival`` decided and decides nothing itself.
        Every branch is the same connection's arrival read back, so a
        reconnect -- which never reaches ``on_arrival``'s decision at all --
        lands here with an arrival that says: say nothing, start nothing.
        """
        session = arrival.session
        assert session is not None
        emitter = self._bind(session)

        if arrival.resumed_thread is not None:
            self._launch(session, self._resume_hooks(session, arrival.resumed_thread))
        elif arrival.start_chat:
            self._launch(session, self.code.on_chat_start())

        await self._push_account_badge(session)
        emitter.resync_task_indicator()

    async def _push_account_badge(self, session: Session) -> None:
        """The unread count, on every hello. Swallowed if the hook fails.

        The one of the three call sites that must not raise: an exception
        here escapes into ``_serve``'s task group, which cancels the reader
        and the heartbeat with it -- so a badge hook with a bad day would
        close the socket of every user who opened the app. Nobody asked for
        this number; it is offered, and an offer that fails is logged. The
        read below is inside the swallow for the same reason.

        No hook, no read: ``push_account_badge`` would return without sending
        anything, but the values are gathered to be passed *to* it, so the
        check has to happen before the argument is evaluated or every hello
        of an app that has an account page and no badge costs a query for a
        frame nobody sends.
        """
        if self.code.on_account_badge is None:
            return
        try:
            await push_account_badge(
                self.registry, session.user, await self.stored_account(session.user)
            )
        except Exception:
            logger.exception("account badge hook failed on hello")

    async def stored_account(self, user: Any) -> Any:
        """The account values as the row holds them, for a pushed badge.

        ``on_account_badge`` is handed what ``on_account_load`` would be
        handed, so a hook does not open a session of its own to count what is
        on the page. The runner is where this lives because the runner is
        what owns ``persistence`` -- the emitter reaches it through
        ``session.runner`` rather than growing a database of its own.

        ``isolated`` because both callers are inside the websocket's task
        group, where a re-delivered cancellation leaves an asyncpg connection
        out of the pool. ``None`` when the application declared no
        ``@cl.account``: there is no page, and nothing to hand over. The
        defaults when there is a page but nowhere to have stored anything,
        which is the same answer the route builds in that case.
        """
        cls = self.code.account
        if cls is None:
            return None
        identifier = _identifier(user)
        if self.persistence is None or identifier is None:
            return cls()
        return decode_stored(await isolated(self._account_row(identifier)), cls)

    async def _account_row(self, identifier: str) -> Any:
        assert self.persistence is not None
        async with self.persistence.uow() as unit:
            return await unit.users.get_account(identifier)

    async def _resume_hooks(self, session: Session, thread: Mapping[str, Any]) -> None:
        """The Agent Server's leftovers, ``on_chat_resume``, then ``on_thread_ready``.

        The thread's unfinished runs are settled first, so ``on_chat_resume``
        reads a thread in which a run that ended while nobody was there has
        been finished (``@on_end`` called, its reply drawn). A run that is
        still going, or waits on a question, comes back *after* the hook --
        rejoined or asked again as the session's own work, in the slot its
        graph's ``background`` names, so the composer is shut exactly when it
        would have been had the person never left.

        ``on_thread_ready`` runs even if ``on_chat_resume`` raised: a resume
        that crashed is still a resume, and the hook that waits on it has
        always been told.
        """
        follow_ups: list[Any] = []
        engine = _agent_engine()
        if engine is not None and session.agent_runs:
            try:
                follow_ups = await engine.on_resume(session)
            except Exception:
                logger.exception("Settling the agent runs of %s failed", session.id)
        try:
            if self.code.on_chat_resume:
                await self.code.on_chat_resume(thread)
        finally:
            foreground = []
            for graph, follow_up in follow_ups:
                if graph.background:
                    self.launch_background(session, follow_up())
                else:
                    foreground.append(follow_up)
            if foreground:
                # One slot, one task: two of them in ``current_task`` would
                # leave the first one held by nothing Stop can reach.
                self._launch(session, _in_turn(foreground))
            if self.code.on_thread_ready:
                self._launch(
                    session, self.code.on_thread_ready(thread), slot="thread_ready_task"
                )
            self._bind(session).resync_task_indicator()

    # ------------------------------------------------------------- lifecycle

    async def on_disconnect(self, session: Session) -> None:
        """The socket is gone. Persist what the thread remembers, then wait.

        Deliberately **not** the end of the chat. A socket drops on every
        reload, every tunnel blip and every profile handoff, and the session
        survives all three -- so ``on_chat_end`` here fired on conversations
        that were about to be handed straight back, which is what an F5 is.
        The hook belongs to ``release``, the one place whose whole meaning is
        that the conversation is over.

        The metadata patch stays, as insurance rather than as the record: it
        is one queued row and it costs a session nothing, and a process that
        dies between here and the reaper has at least written down what the
        application last put in ``user_session``.
        """
        self._bind(session)
        self._patch_thread_state(session)

        if session.reaper is not None and not session.reaper.done():
            session.reaper.cancel()
        if self.registry.get(session.id) is None:
            # Already released -- "New chat", or the thread deleted from
            # under it. The socket unwinding is the last thing that happens
            # to this session; there is nothing left to wait for, and a
            # reaper scheduled here would tear it down a second time five
            # minutes after it stopped existing.
            return
        session.reaper = asyncio.create_task(self._reap(session))

    async def _reap(self, session: Session) -> None:
        await asyncio.sleep(self.session_timeout)
        if session.connected:
            return
        await self.release(session)

    def relinquish(self, session: Session) -> bool:
        """Take the conversation out of the registry. Synchronous, and once.

        Returns whether *this* call was the one that did it, which is the
        whole of the end-of-chat guard: the reaper, ``session.clear`` and a
        thread deleted underneath a live session can all arrive at a release
        of the same conversation, and ``on_chat_end`` is a thing that
        happens to a chat rather than to a call. No flag was invented for
        it -- the registry entry already is the fact "this conversation is
        still going", and a flag would be a second copy of it to keep
        honest.

        Synchronous on purpose: the thread has to be free in the same turn.
        Pressing New chat and reopening the conversation from the history a
        moment later must find it in the database, not find the emptied live
        session still sitting on it.
        """
        entry = self.registry.get(session.id)
        if entry is None or entry.session is not session:
            return False
        return self.registry.discard(entry)

    async def release(self, session: Session) -> None:
        """Give up the conversation: out of the registry, ended, torn down.

        Three callers and the same fact behind all of them -- as far as the
        user is concerned this conversation is over. The reaper says it
        after the grace period; ``session.clear`` ("New chat", and the
        profile switch, which the client sends one for) says it outright;
        deleting the thread says it on the session's behalf.

        So this is where the chat *ends*, in the order the three steps have
        to happen in. ``on_chat_end`` first, because the application may
        still want to write something and its writer is alive until the
        teardown closes it. Then the metadata patch, which is the only
        write of end-of-session ``user_session`` state there is: the patch
        in ``open_thread`` fires once, at the first interaction, so
        everything the application stored after that lives nowhere but in
        memory until this line. It used to sit in ``on_disconnect`` only,
        where the reaper's path reached it -- the socket drops with the
        writer still alive -- but the two *deliberate* ends did not: there
        the teardown had already set ``writer`` to ``None`` and the submit
        was a silent no-op. So New chat and every profile switch threw the
        conversation's state away, which is the pair that happens daily.
        """
        await self._finish_release(session, ended=self.relinquish(session))

    def release_soon(self, session: Session) -> None:
        """Release as a task the runner owns, not inside a socket's group.

        ``session.clear`` is read by ``_read_loop``, which lives in
        ``_serve``'s ``anyio`` task group alongside the heartbeat. Awaiting
        the release there put the writer's drain -- up to ``DRAIN_TIMEOUT``
        of real database work -- inside a scope any sibling can cancel: one
        unanswered heartbeat during it and ``aclose`` dies mid-flush, taking
        the rows with it and skipping ``discard_files`` and the abort. The
        reaper has never had that problem because it is a plain
        ``asyncio`` task; this makes the other caller one too.

        The registry entry goes *before* the task is scheduled, so the
        thread is free in the same turn the frame was read -- and so the
        handler unwinding behind this schedules no reaper for a session that
        is already being torn down.
        """
        ended = self.relinquish(session)
        task = asyncio.create_task(self._finish_release(session, ended=ended))
        # Held, or the loop may collect it before it runs.
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _finish_release(self, session: Session, *, ended: bool) -> None:
        # One guard around both halves: on the ``release_soon`` path this is
        # a detached task, so anything that escaped would surface nowhere
        # but a garbage-collector warning -- and a failure in the end-of-chat
        # step must not cost the session its teardown.
        try:
            if ended:
                await self._end_chat(session)
        except Exception:
            logger.exception("Ending the chat of session %s failed", session.id)
        try:
            await self.teardown(session)
        except Exception:
            logger.exception("Releasing session %s failed", session.id)

    async def _end_chat(self, session: Session) -> None:
        """The chat is over: tell the application, then write down its state."""
        self._bind(session)
        if self.code.on_chat_end:
            try:
                await self.code.on_chat_end()
            except Exception:
                logger.exception("on_chat_end failed in session %s", session.id)
        self._patch_thread_state(session)

    def _patch_thread_state(self, session: Session) -> None:
        """Queue what the thread remembers of ``user_session``, if anything.

        A session with no first interaction has no row to patch -- the
        writer is still holding everything it was given.
        """
        if session.first_interaction and session.thread_id and session.writer:
            session.writer.submit(
                PatchThread(
                    session.thread_id,
                    ThreadPatch(metadata=persist.thread_state(session)),
                )
            )

    async def teardown(self, session: Session) -> None:
        """Stop the session's work and release what it holds. Idempotent."""
        # Read before the cancel, because the cancel is what makes it no
        # longer live: a trace decided afterwards is a trace never written.
        interrupted = session.pending_ask if session.has_live_ask else None
        session.cancel_work()
        if session.pending_ask is not None:
            Emitter(session).end_ask(session.pending_ask.step_id, "superseded")
        if interrupted is not None:
            self._record_interrupted_ask(session, interrupted)
        writer = session.writer
        session.writer = None
        if isinstance(writer, SessionWriter):
            try:
                await writer.aclose()
            except Exception:
                logger.exception(
                    "Writer for thread %s did not close cleanly", session.thread_id
                )
        session.discard_files()
        # Not ``INTERNAL``: nothing failed. The session was given up on
        # purpose -- New chat, a profile switch, a thread deleted -- and the
        # only honest thing to say to a socket that is somehow still there
        # is the ordinary goodbye. The client treats a non-terminal code as
        # "come back", which lands it on a conversation nobody is in and so
        # on a fresh chat: exactly where the release left it.
        session.outbound.abort(NORMAL_CLOSURE, "released")

    def _record_interrupted_ask(self, session: Session, ask: PendingAsk) -> None:
        """Leave a line in the thread where the question used to be.

        This session is being taken down with a form still on screen: the
        user pressed "New chat" on the question, or walked away and the
        reaper came. The coroutine that asked is gone either way, and the
        question itself is usually flagged ``resume="delete"`` -- so without
        this row the resume shows the turn simply stopping, which is the
        silence the consumer reported.

        Written through the dying session's writer, before ``aclose``
        drains it: the arriving session reads the thread immediately after
        this teardown returns, and a row queued anywhere else would not be
        in it yet. Deliberately unflagged and parentless -- it exists to be
        seen by the very resume that hides the question, so it must not
        hang off anything that resume takes away.
        """
        writer = session.writer
        if not isinstance(writer, SessionWriter) or not session.thread_id:
            return
        project = getattr(self.config, "project", None)
        configured = getattr(project, "interrupted_ask_message", None)
        text = DEFAULT_INTERRUPTED_ASK_MESSAGE if configured is None else configured
        if not text:
            return
        now = utc_now()
        writer.submit(
            SaveStep(
                StepRecord(
                    id=str(uuid.uuid4()),
                    type="assistant_message",
                    thread_id=session.thread_id,
                    # The voice the question was asked in. Anything else and
                    # the interruption arrives from a stranger.
                    name=ask.step.name or None,
                    output=text,
                    created_at=now,
                    start=now,
                    end=now,
                )
            )
        )

    # ---------------------------------------------------- CallbackRunner API

    async def on_message(
        self,
        session: Session,
        message: Step,
        file_references: Sequence[FileRef] = (),
        *,
        address: Optional[ArtifactAddress] = None,
    ) -> None:
        """A message from the composer: an answer if a text question is open.

        An answer ignores ``address``: it is about the question on screen,
        whatever the chip says.
        """
        ask = session.pending_ask
        if (
            ask is not None
            and not ask.future.done()
            and isinstance(ask.spec, AskTextSpec)
            and not file_references
            and _is_text_answer(message)
        ):
            # No await between the check and the result: a stop or a timeout
            # can cancel the future in any gap, and set_result on a
            # cancelled future raises out of the reader.
            ask.future.set_result(AskTextReply(step=message))
            return

        self._launch(session, self._process(session, message, file_references, address))

    def on_artifact_select(
        self, session: Session, address: ArtifactAddress, op: str
    ) -> None:
        """Run ``@cl.on_artifact_select`` as background work, if there is one.

        Background because choosing a topic must not lock the composer: the
        user picks the shortlist and keeps typing, and a hook rebuilding its
        tab runs beside that message's ``on_message``.
        """
        hook = self.code.on_artifact_select
        if hook is None:
            return
        self.launch_background(session, hook(address, op))

    async def _process(
        self,
        session: Session,
        message: Step,
        file_references: Sequence[FileRef],
        address: Optional[ArtifactAddress] = None,
    ) -> None:
        from chainlit.message import ErrorMessage

        emitter = self._bind(session)
        emitter.resync_task_indicator()
        try:
            user_message = await self.record_user_message(
                session, message, file_references=file_references, address=address
            )
            if self.code.on_message:
                await self.code.on_message(user_message)
        except asyncio.CancelledError:
            pass
        except Exception as error:
            logger.exception("on_message failed in session %s", session.id)
            await ErrorMessage(
                author="Error", content=str(error) or error.__class__.__name__
            ).send()
        finally:
            emitter.resync_task_indicator()

    async def record_user_message(
        self,
        session: Session,
        message: Step,
        *,
        file_references: Sequence[FileRef] = (),
        address: Optional[ArtifactAddress] = None,
    ) -> Any:
        """Transcript, persistence, first interaction -- not ``on_message``.

        ``address`` is checked here, against the tree as it stands when the
        message lands, and only the part of the claim that names something
        survives -- which is all or nothing. The browser said what its chip
        showed; the server decides whether that is anything.
        """
        from chainlit.chat_context import chat_context
        from chainlit.element import Element as ElementObject
        from chainlit.message import Message

        emitter = self._bind(session)
        step_dict = msgspec.to_builtins(message)
        user_message = Message.from_dict(step_dict)
        user_message.created_at = utc_now()
        user_message.address = session.artifacts.resolve(address)
        if address is not None and user_message.address is None:
            logger.warning(
                "Session %s: a message arrived addressed to %s/%s, which this "
                "thread does not have; delivered with no address",
                session.id,
                address.topic,
                address.aid,
            )
        chat_context.add(user_message)
        step_dict = await user_message._create()
        # In the transcript, not on the wire (the client drew it already):
        # the transcript is the conversation as the session holds it, and
        # the feed journal reads the person's messages from it as it reads
        # everything else.
        emitter.remember_step(step_dict)

        files = [
            session.files[ref.id] for ref in file_references if ref.id in session.files
        ]
        if not session.first_interaction:
            # The words, or nothing: a file's name is never the subject
            # ("IMG_1234.jpg"), and an application that knows it says so
            # with ``cl.name_thread``.
            await persist.open_thread(session, user_message.content)

        if files:
            user_message.elements = [
                ElementObject.from_dict(
                    {
                        "id": file["id"],
                        "name": file["name"],
                        "path": str(file["path"]),
                        "chainlitKey": file["id"],
                        "display": "inline",
                        "type": ElementObject.infer_type_from_mime(file["type"]),
                        "mime": file["type"],
                    }
                )
                for file in files
            ]
            for element in user_message.elements:
                await element.send(for_id=user_message.id)
        return user_message

    async def record_ask_files(
        self, session: Session, files: Sequence[Mapping[str, Any]], *, for_id: str
    ) -> None:
        from chainlit.element import File

        self._bind(session)
        for file in files:
            await File(
                id=file["id"],
                name=file["name"],
                path=str(file["path"]),
                mime=file["type"],
                chainlit_key=file["id"],
                for_id=for_id,
            )._create()
        if not session.first_interaction:
            await persist.open_thread(
                session, ",".join(str(file["name"]) for file in files)
            )

    async def on_stop(self, session: Session) -> None:
        """Cancel everything, then run ``on_stop`` -- as a task, not inline.

        The caller is the socket's reader. An ``on_stop`` that asks a
        question or awaits anything would hold the reader, and the reply it
        waits for arrives on the reader it is holding.
        """
        self._stop_work(session)
        task = asyncio.create_task(self._after_stop(session))
        # Held, or the loop may collect it before it runs.
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    def _stop_work(self, session: Session) -> None:
        emitter = self._bind(session)
        ask = session.pending_ask
        if ask is not None:
            ask.cancel()
            # Freed now, so a follow-up ask from on_stop is not refused
            # while the cancelled waiter's finally has yet to run.
            session.pending_ask = None
            emitter.end_ask(ask.step_id, "cancelled")

        for task in (session.current_task, session.thread_ready_task):
            if task is not None and not task.done():
                task.cancel()
        # "Stop" means stop. A background run is still this conversation's
        # work, and the button that says it is running is the same button.
        for task in list(session.background_tasks):
            if not task.done():
                task.cancel()

    async def _after_stop(self, session: Session) -> None:
        from chainlit.message import Message

        emitter = self._bind(session)
        # The tasks reading the Agent Server's runs were cancelled with the
        # rest, which stops the reading and nothing else -- teardown cancels
        # them too, and a closed tab must not kill a run. Stop is the one
        # thing that cancels the runs themselves.
        engine = _agent_engine()
        if engine is not None and session.agent_runs:
            try:
                await engine.on_stop(session)
            except Exception:
                logger.exception("Stopping the agent runs of %s failed", session.id)
        project = getattr(self.config, "project", None)
        configured = getattr(project, "stop_message", None)
        text = DEFAULT_STOP_MESSAGE if configured is None else configured
        if text:
            await Message(content=text).send()
        if self.code.on_stop:
            try:
                await self.code.on_stop()
            except Exception:
                logger.exception("on_stop failed in session %s", session.id)
        emitter.resync_task_indicator()

    async def call_action(self, session: Session, action: Mapping[str, Any]) -> Any:
        from chainlit.action import Action

        callback = self.code.action_callbacks.get(action.get("name", ""))
        if callback is None:
            raise LookupError(action.get("name", ""))
        if _disabled(session, str(action.get("id", ""))):
            # The screen already draws it faded; a click from a page that had
            # not caught up yet must not start the work a second time.
            return None
        self._bind(session)
        if not session.first_interaction:
            # A click is the user's first move as much as a message is. The
            # writer holds a fresh thread's rows until this moment and
            # forgets them if it never comes, so a conversation started from
            # a button (a form that uploads its file and calls an action)
            # ran to the end without ever reaching the history.
            await persist.open_thread(
                session, str(action.get("label") or action.get("name") or "action")
            )
        engine = _agent_engine()
        if engine is not None:
            # A click is something the person did in the conversation: the
            # graphs' history is told it with their next run.
            engine.record_click(session, action)
        return await callback(Action(**dict(action)))

    # ------------------------------------------------- delivery from outside

    async def deliver_to_thread(
        self,
        thread_id: str,
        content: str,
        *,
        author: Optional[str] = None,
        id: Optional[str] = None,
        metadata: Optional[Mapping[str, Any]] = None,
        user_identifier: Optional[str] = None,
        actions: Optional[Sequence["Action"]] = None,
        elements: Optional[Sequence["ElementObject"]] = None,
    ) -> str:
        """Put a message in a conversation from outside any session.

        For work that finishes somewhere the chat is not: a webhook, a job,
        a route of the application's own. The two cases a caller would
        otherwise have to tell apart are told apart here, because which one
        it is depends on transport state the application has no business
        reading.

        Live -- the registry holds a session on this thread -- means the
        message goes out the way every other message does: bound context,
        ``Message.send()``, so it lands on screen, in the transcript the
        reconnect replays and in the session's ordered writer. *Live* is not
        *connected*: a session inside its disconnect grace still owns the
        conversation, and the frame queued now is what the reload gets back.

        Otherwise there is nobody to tell and the row is all there is. It is
        written in one unit of work, owner first: ``steps.save`` creates the
        thread row behind a step whose thread does not exist yet, and a row
        created that way has no user, so the thread would never appear in
        anybody's history. ``user_identifier`` is what a caller that knows
        the owner passes; without it the existing row is left as it is.

        Returns ``"live"`` or ``"stored"``. Raises ``RuntimeError`` with no
        session and no persistence -- there would be nowhere at all for the
        message to go, and answering "delivered" to that is how a person ends
        up waiting for a result that was dropped.

        ``actions`` take either road with the message: sent under it on the
        live one, written into the row on the stored one, which is where the
        next resume reads a step's buttons from. A result delivered into a
        closed tab with its "what next" buttons dropped is a result the
        person reads and cannot act on.

        ``elements`` take the same two roads and land as the rows an element
        sent from ``on_message`` would have left: ``forId`` the delivered
        step, ``threadId`` the thread, ``id`` the element's own -- so the
        resume files them under the message, and a later ``update()`` (or a
        second delivery) of the same id overwrites the row instead of adding
        one. Only elements whose row is the whole element are accepted: a
        ``CustomElement`` (its props are what the client draws) or one given
        a ``url``. A blob element is refused on both roads, before either is
        taken -- the stored road has no session to spool it through, and a
        caller whose delivery works only while the tab happens to be open
        has a bug that shows up in production.

        What it does not do is decide whether the message should be sent
        twice. A caller retrying a webhook owns that question and the answer
        is its own: pass a deterministic ``id`` and the row is upserted
        rather than doubled.
        """
        from chainlit.element import CustomElement
        from chainlit.message import Message

        for element in elements or ():
            if not isinstance(element, CustomElement) and (
                not element.url
                or element.path is not None
                or element.content is not None
            ):
                raise ValueError(
                    f"deliver_to_thread cannot carry element {element.name!r}: "
                    "only a CustomElement or an element given a url can be "
                    "stored without a session to upload its blob through."
                )

        # Settled, not merely registered: a session whose resume is still
        # reading the thread would have this message replaced by the read.
        session = await self._settled_session(thread_id)
        if session is not None:
            self._bind(session)
            await Message(
                content=content,
                author=author or self.config.ui.name,
                id=id,
                metadata=dict(metadata) if metadata is not None else None,
                actions=list(actions) if actions else None,
                elements=list(elements) if elements else None,
            ).send()
            return "live"

        if self.persistence is None:
            raise RuntimeError(
                f"Nothing to deliver into: thread {thread_id} has no live "
                "session and this application has no persistence, so the "
                "message would be dropped."
            )

        moment = utc_now()
        step_id = id or str(uuid.uuid4())
        stored_metadata = dict(metadata) if metadata is not None else {}
        if actions:
            # Named in the incoming metadata, so the upsert writes this row
            # of buttons over whatever a first delivery of the same id left.
            stored_metadata[persist.STEP_ACTIONS_KEY] = [
                msgspec.to_builtins(
                    msgspec.convert(
                        {**action.to_dict(), "forId": step_id}, ActionPayload
                    )
                )
                for action in actions
            ]
            for action in actions:
                action.forId = step_id
        element_records: list[ElementRecord] = []
        for element in elements or ():
            # The caller's object is told where it landed, as the buttons
            # are: ``update()`` on it later re-sends under this step.
            element.for_id = step_id
            element.thread_id = thread_id
            # Absent rather than null for what the element does not have, so
            # a redelivery over a row a live session already wrote leaves
            # that row's blob columns alone.
            element_records.append(
                msgspec.convert(
                    {k: v for k, v in element.to_dict().items() if v is not None},
                    ElementRecord,
                )
            )
        record = StepRecord(
            id=step_id,
            type="assistant_message",
            thread_id=thread_id,
            name=author or self.config.ui.name,
            output=content,
            created_at=moment,
            start=moment,
            end=moment,
            metadata=stored_metadata,
        )
        async with self.thread_gate(thread_id):
            await isolated(
                self._store_delivery(
                    thread_id, record, user_identifier, element_records
                )
            )
        return "stored"

    # ------------------------------------------------------ thread scopes

    @asynccontextmanager
    async def thread_gate(self, thread_id: str) -> AsyncIterator[None]:
        """Hold ``thread_id`` against every other writer that goes around a session.

        In-process only, like the registry it complements: one replica owns
        a thread's sessions, so one replica's lock is the whole guard. The
        entry is dropped with its last holder, so the map is as big as the
        number of threads being written *right now*.
        """
        entry = self._gates.get(thread_id)
        if entry is None:
            entry = self._gates[thread_id] = [asyncio.Lock(), 0]
        entry[1] += 1
        try:
            async with entry[0]:
                yield
        finally:
            entry[1] -= 1
            if entry[1] == 0 and self._gates.get(thread_id) is entry:
                del self._gates[thread_id]

    @asynccontextmanager
    async def in_thread(
        self,
        thread_id: str,
        *,
        user_identifier: Optional[str] = None,
        turn: Optional[str] = None,
    ) -> AsyncIterator["ThreadScope"]:
        """Bind the caller to ``thread_id``: its live session, or a detached one.

        See ``chainlit.host.in_thread`` for the contract. The mechanics:

        - already inside that thread (the session's own task, or a scope
          opened further up the stack) -- the scope is the one in force;
          nothing is rebound, and a nested scope cannot deadlock on the gate
          its parent holds;
        - a session is registered on it -- wait until its arrival has
          settled, then bind to it;
        - nobody is -- take the thread's gate, build a session from the
          stored thread exactly as a resume would, bind to it, and on the
          way out drain its writer and release the gate. A session arriving
          meanwhile waits for the gate in its resume and reads what the
          scope wrote.

        ``turn`` is the step id of the turn the caller's work belongs to;
        ``_bound`` says where that puts what the scope draws.
        """
        from chainlit.host import ThreadScope

        current = context_var.get(None)
        if current is not None and current.session.thread_id == thread_id:
            yield ThreadScope(
                thread_id=thread_id,
                live=current.session.runner is self
                and self.registry.find_thread(thread_id) is current.session,
                user_identifier=_identifier(current.session.user),
            )
            return

        session = await self._settled_session(thread_id)
        if session is not None:
            async with self._bound(session, turn):
                yield ThreadScope(
                    thread_id=thread_id,
                    live=True,
                    user_identifier=_identifier(session.user),
                )
            return

        if self.persistence is None:
            raise RuntimeError(
                f"Nothing to write into: thread {thread_id} has no live session "
                "and this application has no persistence."
            )
        gate = self.thread_gate(thread_id)
        await gate.__aenter__()
        released = False
        try:
            live = self.registry.find_thread(thread_id)
            if live is not None:
                # Registered while we waited for the gate. Its resume is
                # queued behind it, so let go before waiting on it.
                released = True
                await gate.__aexit__(None, None, None)
                session = await self._settled_session(thread_id)
                if session is None:  # pragma: no cover - released in between
                    raise LookupError(f"thread {thread_id} lost its session")
                async with self._bound(session, turn):
                    yield ThreadScope(
                        thread_id=thread_id,
                        live=True,
                        user_identifier=_identifier(session.user),
                    )
                return
            detached = await self._detached_session(thread_id, user_identifier)
            app_state = dict(detached.state)
            try:
                async with self._bound(detached):
                    yield ThreadScope(
                        thread_id=thread_id,
                        live=False,
                        user_identifier=_identifier(detached.user),
                    )
            finally:
                await self._close_detached(detached, app_state)
        finally:
            if not released:
                await gate.__aexit__(None, None, None)

    async def _settled_session(self, thread_id: str) -> Optional[Session]:
        session = self.registry.find_thread(thread_id)
        if session is None:
            return None
        await session.settled.wait()
        # The arrival may have disowned the thread (not the owner's, nothing
        # to resume into): the session is then somewhere else.
        return session if session.thread_id == thread_id else None

    @asynccontextmanager
    async def _bound(
        self, session: Session, turn: Optional[str] = None
    ) -> AsyncIterator[None]:
        """The context variables set to ``session`` for the body, and put back after.

        Reset by token, not left behind: the caller is somebody else's task
        -- an HTTP handler, a webhook -- and code after the scope must not
        find itself inside a conversation. ``local_steps`` is the turn the
        caller names, if it is still open in this session, and the root
        otherwise -- never the caller's own steps, and never a turn guessed
        from the session (a run a click started belongs to no message).
        """
        from chainlit.context import ChainlitContext

        emitter = Emitter(session, transit=self.transit)
        ctx_token = context_var.set(ChainlitContext(session, emitter))
        open_turn = session.open_turns.get(turn) if turn else None
        steps_token = local_steps.set((open_turn,) if open_turn else ())
        try:
            yield
        finally:
            local_steps.reset(steps_token)
            context_var.reset(ctx_token)

    async def _detached_session(
        self, thread_id: str, user_identifier: Optional[str]
    ) -> Session:
        """A session of nobody's, holding the stored thread as a resume would.

        Not registered: it is not a conversation anybody is in, and the
        registry's answer to "is somebody in this thread" must stay no.
        Its queue is closed before anything is sent, so every frame the
        ``cl.*`` API emits is refused on the spot instead of piling up for a
        socket that will never come. Its writer is open from the start: the
        thread exists, so there is no first interaction to wait for.
        """
        from chainlit.user import User

        assert self.persistence is not None
        async with self.persistence.uow() as unit:
            detail = await unit.threads.get_detail(thread_id)
        if detail is None:
            raise LookupError(f"thread {thread_id} does not exist")
        if user_identifier is not None and detail.user_identifier != user_identifier:
            raise PermissionError(
                f"thread {thread_id} does not belong to {user_identifier!r}"
            )
        owner = detail.user_identifier
        session = Session(
            id=f"detached-{uuid.uuid4()}",
            runner=self,
            user=User(identifier=owner) if owner else None,
            thread_id=thread_id,
        )
        session.outbound.abort(NORMAL_CLOSURE, "detached")
        session.connected = False
        self._restore_into(session, detail)
        session.first_interaction = detail.name or "resume"
        session.chat_started = True
        session.settled.set()
        session.writer = SessionWriter(
            self.persistence, thread_id, registry=self.writers
        ).start()
        return session

    async def _close_detached(
        self, session: Session, app_state: dict[str, Any]
    ) -> None:
        """Write what the scope changed of ``user_session``, drain, sort the thread as of now.

        The engine's records (panel, artifacts, runs) were patched as they
        changed; the application's keys are patched here, and only those
        whose value moved, so a scope that never touched ``user_session``
        rewrites nothing an earlier writer put there.
        """
        changed = {
            key: value
            for key, value in session.state.items()
            if key not in persist.ENGINE_METADATA_KEYS
            and app_state.get(key, _MISSING) != value
        }
        removed = {key: None for key in app_state if key not in session.state}
        writer = session.writer
        session.writer = None
        if isinstance(writer, SessionWriter):
            if changed or removed:
                writer.submit(
                    PatchThread(
                        session.thread_id or "",
                        ThreadPatch(metadata=persist.jsonable({**changed, **removed})),
                    )
                )
            try:
                await writer.aclose()
            except Exception:
                logger.exception(
                    "Writer of the detached scope on %s did not close cleanly",
                    session.thread_id,
                )
        assert self.persistence is not None
        assert session.thread_id
        async with self.persistence.uow() as unit:
            await unit.threads.touch(session.thread_id)
        session.discard_files()

    async def _store_delivery(
        self,
        thread_id: str,
        record: StepRecord,
        user_identifier: Optional[str],
        elements: Sequence[ElementRecord] = (),
    ) -> None:
        assert self.persistence is not None
        async with self.persistence.uow() as unit:
            if user_identifier:
                await unit.threads.patch(
                    thread_id, ThreadPatch(user_identifier=user_identifier)
                )
            await unit.steps.save(record)
            # After the step: it is what creates the thread row the
            # elements' ``threadId`` foreign key points at.
            for element in elements:
                await unit.elements.save(element)
            # After the step, not instead of it: the owner patch above already
            # bumped ``updatedAt``, and the history is sorted by it, so a
            # thread whose last write is this message has to sort as of now.
            await unit.threads.touch(thread_id)

    async def refresh_account_badge(self, user: Any) -> None:
        """Recount the account badge for ``user`` and push it to their sessions.

        The context-free half of ``Emitter.refresh_account_badge``: what an
        application calls when something outside a session changed the number
        -- a finished job, a payment, a webhook. Reads the stored account
        through this runner's persistence, because the hook is handed values
        rather than left to read them; see ``chainlit.account_badge``.
        """
        await push_account_badge(self.registry, user, await self.stored_account(user))


_current: Optional[ApplicationRunner] = None
_MISSING = object()


async def _in_turn(steps: Sequence[Any]) -> None:
    for step in steps:
        await step()


def _agent_engine() -> Any:
    """``chainlit.agent_server.engine`` if the application declared a graph, else ``None``.

    Looked up, never imported on spec: an application that never touched
    ``cl.AgentGraph`` pays nothing for the capability, not even the import.
    """
    import sys

    graph_module = sys.modules.get("chainlit.agent_server.graph")
    if graph_module is None or not graph_module.graphs():
        return None
    from chainlit.agent_server import engine

    return engine


def current_runner() -> ApplicationRunner:
    """The runner this process is running, for code outside a session.

    Raises rather than returning ``None``: every caller is an application
    asking the engine to do something, and "there is no engine" is a
    programming error at import order, not a state to branch on.
    """
    if _current is None:
        raise RuntimeError(
            "No Chainlit application is running in this process. The runner is "
            "built when ChainlitPlugin is constructed; a call from before that "
            "has nothing to reach."
        )
    return _current


# ---------------------------------------------------------------- adapters


def _replayed(record: StepRecord) -> bool:
    """A conversation line, or a turn: what a screen rebuilt from storage shows."""
    return "message" in record.type or (
        record.type == "run" and record.name in CL_RUN_NAMES
    )


def _transcript_of(
    detail: ThreadDetail, cards: Optional[Mapping[str, str]] = None
) -> list[TranscriptEntry]:
    """The stored thread in the shape the replay sends.

    ``cards`` is ``{step id: artifact id}`` off the stored tree; a step it
    names goes out with ``artifact`` set, and every step leaves its card mark
    behind. Without it -- a read that has no tree to hand -- a card is the
    plain text of its ``output``, which is what the step carries it as.
    """
    by_step: dict[str, TranscriptEntry] = {}
    entries: list[TranscriptEntry] = []
    # The feed's skeleton is replayed with it: the user's message and the
    # turn (the ``on_message`` run) under it, so a reload draws the tree the
    # live session drew -- the turn's lines inside it, ordered by birth,
    # with the run's copy and feedback buttons. Tool calls and other
    # machinery are not: they were shown once, when they happened. A line
    # that hung under one is re-hung on its nearest replayed ancestor.
    parent_of = {
        record.id: record.parent_id if isinstance(record.parent_id, str) else None
        for record in detail.steps
    }
    replayed = {record.id for record in detail.steps if _replayed(record)}

    def shown_parent(parent: Optional[str]) -> Optional[str]:
        seen: set[str] = set()
        while parent and parent not in replayed and parent not in seen:
            seen.add(parent)
            parent = parent_of.get(parent)
        return parent if parent in replayed else None

    for record in detail.steps:
        if record.id not in replayed:
            continue
        # NULL columns come back as None, and the wire structs would rather
        # have the field absent than null -- absent means their default.
        stored = _present(msgspec.to_builtins(record))
        # The buttons leave the metadata here and travel beside the step,
        # as the ``action.add`` frames they were sent as.
        actions, metadata = persist.split_step_actions(stored.get("metadata"))
        metadata = persist.strip_artifact_mark(metadata)
        if metadata is not None:
            stored["metadata"] = metadata
        stored.pop("artifact", None)
        parent = shown_parent(parent_of[record.id])
        if parent is None:
            stored.pop("parentId", None)
        else:
            stored["parentId"] = parent
        if cards and record.id in cards:
            stored["artifact"] = cards[record.id]
        step = msgspec.convert(stored, Step)
        entry = TranscriptEntry(
            step=step,
            actions=_stored_actions(actions, step.id),
        )
        by_step[step.id] = entry
        entries.append(entry)
    for element in detail.elements:
        payload = msgspec.convert(_present(msgspec.to_builtins(element)), Element)
        if payload.for_id and payload.for_id in by_step:
            by_step[payload.for_id].elements.append(payload)
    return entries


def _stored_actions(rows: Sequence[Any], step_id: str) -> list[ActionPayload]:
    """A step's stored buttons as the wire has them, skipping any it refuses.

    Skipped rather than raised: this runs inside the resume, and one button
    the wire no longer accepts -- a variant retired since it was written --
    must not cost the person the whole conversation. ``forId`` is the step
    the row was read from, whatever the stored copy says: the client files a
    button by it, and a copy that lost it would be a button under nothing.
    """
    buttons: list[ActionPayload] = []
    for row in rows:
        try:
            button = msgspec.convert(row, ActionPayload)
        except msgspec.ValidationError:
            logger.warning("Dropping a stored button of step %s: %r", step_id, row)
            continue
        buttons.append(msgspec.structs.replace(button, for_id=step_id))
    return buttons


def _present(record: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in record.items() if v is not None}


def _thread_dict(
    detail: ThreadDetail, cards: Optional[Mapping[str, str]] = None
) -> dict[str, Any]:
    """The ``ThreadDict`` the hooks have always received.

    Nulls stripped throughout: the same dict is the ``thread.resume``
    snapshot, and the wire structs want an absent field, not a null one.
    A step's buttons are taken out of its metadata: the hooks never had
    them, and the replay sends them as frames of their own. So is the card
    mark; a card step says what it is in ``artifact`` instead -- the
    snapshot is what the client draws the feed from, and it has to know.
    """
    thread = _without_nulls(msgspec.to_builtins(detail))
    for step in thread.get("steps", ()):
        if "metadata" in step:
            _, step["metadata"] = persist.split_step_actions(step["metadata"])
            step["metadata"] = persist.strip_artifact_mark(step["metadata"])
        if cards and step.get("id") in cards:
            step["artifact"] = cards[step["id"]]
    return thread


def _without_nulls(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _without_nulls(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_without_nulls(v) for v in value]
    return value


class ThreadStoreAdapter:
    """The handshake's ``ThreadStore`` over the persistence services."""

    def __init__(self, persistence: "Persistence") -> None:
        self.persistence = persistence

    async def transcript_of(self, thread_id: str) -> Sequence[TranscriptEntry]:
        # Called from inside the socket's task group, the one place a
        # cancellation is re-delivered at every await -- see ``isolated``.
        detail = await isolated(self._detail(thread_id))
        return _transcript_of(detail) if detail is not None else []

    async def _detail(self, thread_id: str) -> Optional[ThreadDetail]:
        async with self.persistence.uow() as unit:
            return await unit.threads.get_detail(thread_id)
