"""One live websocket session.

The session is what survives a socket. A browser that reloads, loses its
network for a minute or opens a second tab is still the same conversation,
and everything that has to outlive the connection lives here: the pending
question, the running task, the transcript the client is shown again on
reconnect, the files it has uploaded, and the dict the application keeps
its own state in.

Deliberately transport-side only. Nothing here imports ``chainlit.context``,
``chainlit.emitter``, ``chainlit.message`` or ``chainlit.step``: this module
knows how to hold a conversation's state and how to put frames on a wire,
and knows nothing about the decorators an application registers. The bridge
between the two is injected -- ``CallbackRunner`` below -- so that this can
be built, tested and reasoned about without an application at all, which is
what the scenario table needs in order to drive it.

The three consumers it has to satisfy at once, all specified elsewhere:

* ``ws.registry.SessionView`` -- five read-only members the eviction policy
  reads. ``live_ask_step_ids`` yields **both** ids a pending ask carries;
  they can differ, and protecting only one of them lets the other's step be
  deleted out from under a question that is still on screen.
* the ``LiveSession`` protocols in ``controllers.project`` and
  ``controllers.files`` -- ``user``, ``call_action`` and the file spool.
* ``Outbound`` -- the session owns the queue; the connection owns the writer.
"""

from __future__ import annotations

import asyncio
import mimetypes
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    Awaitable,
    Collection,
    Dict,
    List,
    Mapping,
    Optional,
    Protocol,
    Sequence,
    Set,
    Tuple,
    runtime_checkable,
)

from chainlit.protocol.payloads import (
    Action,
    ArtifactAddress,
    AskSpec,
    Element,
    FileRef,
    Step as StepPayload,
)
from chainlit.ws.agent_runs import AgentRunsState
from chainlit.ws.artifacts import ArtifactsState
from chainlit.ws.composer import ComposerState
from chainlit.ws.outbound import Outbound
from chainlit.ws.sidebar import SidebarState

if TYPE_CHECKING:  # pragma: no cover - typing only
    from chainlit.protocol.server import ServerMsg
    from chainlit.step import Step
    from chainlit.ws.connection import Connection

__all__ = [
    "CallbackRunner",
    "PendingAsk",
    "Session",
    "TranscriptEntry",
]


@runtime_checkable
class CallbackRunner(Protocol):
    """The application, as a session sees it.

    Every entry point the transport can trigger, and nothing else. The real
    implementation initialises the context variable the ``cl.*`` API reads
    and lands with the application bridge; the scenario table injects a
    recorder, which is the whole reason this is a port rather than an import.
    """

    @property
    def registry(self) -> Any:
        """The live sessions, for the one frame addressed to a *user*.

        ``account.badge`` goes to every tab that person has open, and a
        session knows only about itself. Typed loosely because the registry
        belongs to the application half and naming it here would point this
        port back at the module it exists to keep out.
        """
        ...

    async def stored_account(self, user: Any) -> Any:
        """The account values as the store holds them, for that same frame.

        Here for the same reason ``registry`` is: ``account.badge`` carries a
        number the application computes *from* these, and the hook is handed
        them rather than left to open a session of its own. Reading the row
        needs the persistence the application half owns, so the port asks for
        the answer and not for the database. Typed loosely, like ``registry``.
        """
        ...

    async def call_action(self, session: "Session", action: Mapping[str, Any]) -> Any:
        """Run the callback registered for ``action["name"]``.

        Raises:
            LookupError: no callback is registered under that name.
        """
        ...

    async def on_message(
        self,
        session: "Session",
        message: StepPayload,
        file_references: Sequence[FileRef] = (),
        *,
        address: Optional[ArtifactAddress] = None,
    ) -> None:
        """Hand the application a message the user just sent.

        ``address`` is what the chip showed when it was sent -- the client's
        claim, checked against ``session.artifacts`` on the far side of this
        port, never trusted on this one.
        """
        ...

    def on_artifact_select(
        self, session: "Session", address: ArtifactAddress, op: str
    ) -> None:
        """The user chose an artifact whose tab only the application can fill.

        Synchronous because it only launches: the caller is the socket's
        reader, and the hook runs beside whatever turn is in progress.
        """
        ...

    async def on_stop(self, session: "Session") -> None:
        """The user asked for the running task to stop."""
        ...

    def launch_background(
        self, session: "Session", coro: "Awaitable[Any]"
    ) -> "asyncio.Task[Any]":
        """Run a coroutine as work that does not hold the composer shut.

        Declared on the port because ``cl.run_in_background`` reaches it
        through the session, the same way every other application call does.
        """
        ...

    async def release(self, session: "Session") -> None:
        """Give the conversation up: out of the registry, ended, torn down.

        The awaitable form, for a caller that has to know the teardown is
        finished before it does the next thing -- deleting the thread's rows
        is the one that does. The transport calls it rather than doing it
        itself because the registry belongs to the application half.
        """
        ...

    def release_soon(self, session: "Session") -> None:
        """The same, scheduled: free the thread now, tear down off to one side.

        What the socket's reader calls. It runs inside the connection's task
        group, where a sibling's failure cancels whatever is awaiting -- and
        a teardown cancelled halfway is rows lost and files left behind.
        """
        ...

    async def record_user_message(
        self, session: "Session", message: StepPayload
    ) -> Any:
        """Take note of something the user said, without running ``on_message``.

        The answer to a text question is a user message too: it goes into
        the transcript, into persistence, and it is the thread's first
        interaction if nothing preceded it -- but it is delivered to the
        code that asked, not to ``on_message``.
        """
        ...

    async def record_ask_files(
        self, session: "Session", files: Sequence[Mapping[str, Any]], *, for_id: str
    ) -> None:
        """The files answering a file question, spooled and ready to persist."""
        ...


@dataclass
class PendingAsk:
    """A question on screen, and the coroutine waiting for its answer.

    ``deadline`` is absolute ``time.monotonic()``, fixed when the ask was
    first sent. A reconnect re-sends the question with whatever is left of
    it and never extends it -- a form that resets its own timer every time
    the network hiccups is a form that never times out.

    ``restore_actions`` and ``restore_element`` are the form's furniture,
    snapshotted rather than referenced: the client loses them on a reload,
    and re-serialising the live objects at restore time would roll back any
    change made to them while the question was waiting.
    """

    step_id: str
    step: StepPayload
    spec: AskSpec
    future: "asyncio.Future[Any]"
    deadline: float
    restore_actions: List[Action] = field(default_factory=list)
    restore_element: Optional[Element] = None

    @property
    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    @property
    def expired(self) -> bool:
        return self.remaining <= 0

    @property
    def is_live(self) -> bool:
        """Still answerable: the deadline has not passed and no reply landed."""
        return not self.expired and not self.future.done()

    @property
    def step_ids(self) -> Tuple[str, ...]:
        """Every step this question is displaying.

        Two ids, because they can differ: the spec addresses the form, the
        step dict is the bubble it is drawn in. Resume-delete has to protect
        both or it takes half a live question away.
        """
        if self.step.id and self.step.id != self.step_id:
            return (self.step_id, self.step.id)
        return (self.step_id,)

    def cancel(self) -> None:
        if not self.future.done():
            self.future.cancel()


@dataclass
class TranscriptEntry:
    """One step the session is holding, with the attachments sent alongside it.

    The transcript is what a reconnecting client is shown before anything
    else. It is kept in send order, because that is the order it has to be
    replayed in.

    ``actions`` are the buttons under the step, in the order they were
    added. Held here rather than only sent because the client keeps them in
    memory and nowhere else: a reload used to bring the message back and
    leave the row of buttons under it on the floor. An ask's own buttons are
    not among them -- they belong to the question and come back with it
    (``PendingAsk.restore_actions``), or not at all once it is answered.
    """

    step: StepPayload
    elements: List[Element] = field(default_factory=list)
    actions: List[Action] = field(default_factory=list)
    #: ``utc_now()`` of the last change of the step's text after it was
    #: first sent -- the feed journal's clock for a redrawn line. ``None``:
    #: unchanged since sent (or read back from storage).
    changed_at: Optional[str] = None


class Session:
    """A conversation, independent of the socket currently carrying it."""

    def __init__(
        self,
        *,
        id: str,
        outbound: Optional[Outbound] = None,
        runner: Optional[CallbackRunner] = None,
        user: Optional[Any] = None,
        thread_id: Optional[str] = None,
        chat_profile: Optional[str] = None,
        client_type: str = "webapp",
        device: Optional[str] = None,
        user_env: Optional[Dict[str, str]] = None,
        files_root: Optional[Path] = None,
    ) -> None:
        self.id = id
        self.outbound = outbound if outbound is not None else Outbound(name=id)
        self.runner = runner
        self.user = user
        self.thread_id = thread_id
        self.chat_profile = chat_profile
        self.client_type = client_type
        #: What the client says it is being read on. Carried for the funnel
        #: and nothing else -- no branch in this package may read it, or the
        #: same conversation would behave differently on a phone.
        self.device = device
        self.user_env: Dict[str, str] = dict(user_env or {})

        #: The application's own state, persisted into thread metadata so it
        #: survives a resume. One key is deliberately excluded there -- see
        #: ``transit`` -- and that exclusion belongs to whoever writes it,
        #: not here.
        self.state: Dict[str, Any] = {}

        self.pending_ask: Optional[PendingAsk] = None

        #: Replies that arrived before the handshake finished restoring the
        #: question they answer. They are the only copy of something a user
        #: typed, so they are held rather than dropped -- and holding one is
        #: enough on its own to keep the session alive through a reconnect.
        self.parked_replies: List[Mapping[str, Any]] = []

        self.current_task: Optional["asyncio.Task[Any]"] = None
        self.thread_ready_task: Optional["asyncio.Task[Any]"] = None

        #: The turns open right now -- ``on_message``/``on_chat_start`` runs,
        #: by step id; ``Step`` registers each as it opens and drops it as
        #: it closes. More than one when a message arrives beside a
        #: background turn.
        #: Read only by ``in_thread(turn=...)``: code outside the turn's own
        #: task -- an operation the agent called over HTTP, the run's
        #: webhook -- names the turn it belongs to, and draws into it while
        #: it is here and to the root once it is gone. Never "the latest
        #: turn": a run started by a click belongs to no message.
        self.open_turns: Dict[str, "Step"] = {}

        #: Work the application declared background: it runs, it is shown as
        #: running, and it does not hold the composer shut. A set and not a
        #: slot, because the point of it is that the next message starts its
        #: own ``on_message`` beside it -- a slot would drop the reference to
        #: the run in flight, and a run nothing holds is a run ``stop`` cannot
        #: reach and teardown cannot cancel.
        self.background_tasks: set["asyncio.Task[Any]"] = set()

        self.transcript: List[TranscriptEntry] = []

        #: The element panel, next to the transcript because it is the same
        #: kind of thing: state the client is a projection of, rebuilt on
        #: every reconnect. It used to be the last frame anybody sent, which
        #: is why closing the panel destroyed what was in it.
        self.sidebar = SidebarState()

        #: What the composer says in this conversation -- placeholder and the
        #: line under it. Session state for the panel's reason: a reload that
        #: forgot it would put the translation back over a field the
        #: application had just explained.
        self.composer = ComposerState()

        #: The topics and artifacts of this thread, and what the next message
        #: is about. Session state for the panel's reason, with the panel's
        #: revision: the user and the application both move the address.
        self.artifacts = ArtifactsState()

        #: What this thread knows of its runs on the Agent Server
        #: (``chainlit.agent_server``): the cursor to rejoin from, which run
        #: is still owed its ending. On the session so there is one writer of
        #: the record per thread -- see ``chainlit.ws.agent_runs``.
        self.agent_runs = AgentRunsState()

        self.files: Dict[str, Dict[str, Any]] = {}
        self.files_spec: Dict[str, Any] = {}
        self._files_root = files_root

        #: False while no socket is carrying this session. The registry reads
        #: it: a disconnected session parked on a question is evictable, a
        #: connected one showing the same question is somebody's open tab.
        self.connected = True

        #: The connection that speaks for this session, and the counter it
        #: numbers itself from. One owner, named: everything a handler does
        #: on its way out -- marking the session disconnected, stopping the
        #: writer, scheduling the reaper -- is conditional on still being
        #: this one, and the question used to be answered by comparing
        #: socket objects through the queue, which the takeover had already
        #: cleared. A live session was reaped on that answer.
        self.current: Optional["Connection"] = None
        self.generation = 0

        self.first_interaction: Optional[str] = None
        self.parent_thread_id: Optional[str] = None
        #: The *thread* a profile switch minted for this session's successor,
        #: and the key its transit record is parked under. Held so a second
        #: switch can revoke the first one's record.
        self.pending_transit_id: Optional[str] = None

        #: The writer batching this session's rows, when there is a database.
        #: Owned here rather than looked up by thread: a thread holds one
        #: session at a time, but a successor can start on it while its
        #: predecessor's writer is still draining, and FIFO is a per-writer
        #: promise rather than a per-thread one.
        self.writer: Optional[Any] = None

        #: Whether this session's chat has begun. Written and read in one
        #: place -- the arrival, where start-or-resume-or-nothing is decided
        #: -- and kept across reconnects, because the hook it stands for is
        #: a beginning and not a greeting.
        self.chat_started = False

        #: The thread this session resumed, once the resume has happened.
        #: Guards the hooks that fire once per resumed session against the
        #: reconnects that follow.
        self.resumed_thread_id: Optional[str] = None
        #: The thread the client *asked* to resume in its ``hello``, as
        #: opposed to the one this session was minted with. Only an asked-for
        #: thread is looked up, and only its absence is worth reporting: a
        #: fresh session's own id is never in the database yet, and telling
        #: the client "thread not found" about it made every new chat start
        #: with a refusal nobody had asked about.
        self.requested_thread_id: Optional[str] = None

        #: The task waiting out the disconnect grace before the session is
        #: torn down. Held on the session so the one place that decides the
        #: session lives on -- the ``kept`` branch of the handshake -- can
        #: cancel it without knowing who scheduled it.
        self.reaper: Optional["asyncio.Task[Any]"] = None

        #: Set once the runner has decided what this session's arrival means
        #: and rebuilt its state accordingly (``on_arrival``). A session is in
        #: the registry a few awaits *before* that -- the claim and the
        #: register are synchronous, the resume reads the database -- and
        #: code reaching it from outside (``cl.host.in_thread``) must not
        #: write into a model the resume is about to replace.
        self.settled = asyncio.Event()

    # ------------------------------------------------------------ SessionView

    @property
    def resumed(self) -> bool:
        """The thread was resumed by this session, not opened by it --
        what ``thread.first_interaction`` says in ``resume``."""
        return bool(self.resumed_thread_id and self.resumed_thread_id == self.thread_id)

    @property
    def has_live_ask(self) -> bool:
        return self.pending_ask is not None and self.pending_ask.is_live

    @property
    def has_foreground_task(self) -> bool:
        """A turn the user is waiting out: a message being answered, a resume."""
        return any(
            task is not None and not task.done()
            for task in (self.current_task, self.thread_ready_task)
        )

    @property
    def has_live_task(self) -> bool:
        """Anything at all still running, foreground or background.

        This is the one the transport asks: it decides whether the session is
        worth keeping, whose steps survive a reload and whether a thread may
        be pruned underneath it. A background run is work by every one of
        those measures.
        """
        return self.has_foreground_task or any(
            not task.done() for task in self.background_tasks
        )

    @property
    def is_busy(self) -> bool:
        """Whether the spinner should be lit: working, and not waiting on the user.

        Not ``has_live_task`` alone: a task parked on a question is alive --
        it keeps the session and protects its steps -- but the one who has to
        act is the user, and a lit spinner over a question is a lie about
        whose turn it is.
        """
        return self.has_live_task and not self.has_live_ask

    @property
    def accepting(self) -> bool:
        """Whether the composer may send: nothing is holding this turn.

        The old ``is_busy``, exactly -- foreground work and no open question
        -- inverted and given its own name, because the two questions came
        apart the moment a run could be declared background. "Something is
        running" and "it is your turn to speak" used to be one boolean, and
        an application that wanted a person to correct a long run mid-flight
        had no way to say so.
        """
        return not self.has_foreground_task or self.has_live_ask

    @property
    def has_parked_reply(self) -> bool:
        return bool(self.parked_replies)

    @property
    def live_ask_step_ids(self) -> Collection[str]:
        if self.pending_ask is None or not self.pending_ask.is_live:
            return ()
        return self.pending_ask.step_ids

    # ---------------------------------------------------------------- sending

    def adopt(self, connection: "Connection") -> Optional["Connection"]:
        """Hand the session to a new connection, and name the one it replaces.

        The single point where "which transport speaks for this session"
        changes. It happens before anything is queued or closed, so that
        every loop still running for the previous connection can tell, at
        its next await, that it is no longer the one to act.
        """
        self.generation += 1
        connection.generation = self.generation
        previous, self.current = self.current, connection
        return previous

    def send(self, msg: "ServerMsg") -> bool:
        """Queue one frame for this session's client."""
        return self.outbound.send(msg)

    # -------------------------------------------------------------- elements

    def remember_element(self, payload: Element) -> None:
        """Replace this session's copy of an element wherever it is held.

        The one seam every write of an element goes through, and it exists
        because there are two places holding one: the transcript entry it
        hangs off, and any panel slot showing it. Both are replayed on a
        reconnect, and until this they were only ever written once -- so a
        custom element that saved new props (``PUT /project/element``, or a
        second ``send``) got them into the database and nowhere else, and
        the next reload replayed the props the user had already changed.

        Deliberately not an attach: an element nothing holds is not added
        to anything. Where a *new* element belongs is decided by ``forId``,
        which is ``Emitter.send_element``'s business; it calls this after
        attaching.
        """
        for entry in self.transcript:
            entry.elements[:] = [
                payload if element.id == payload.id else element
                for element in entry.elements
            ]
        for slot in self.sidebar.slots:
            slot.elements[:] = [
                payload if element.id == payload.id else element
                for element in slot.elements
            ]

    def find_element(self, element_id: str) -> Optional[Element]:
        """The element with that id, wherever this conversation is showing it.

        The one walk over the two places an element can be held, and the
        transcript comes first because it is also the answer for a resumed
        thread: ``ApplicationRunner._resume`` fills it from the stored
        thread before the screen is rebuilt, so a stored element hanging off
        a stored message is here like any other. Then the panel's own
        elements, which never enter the transcript. Nothing else is
        consulted: an id in neither is an id this conversation never showed,
        and answering it would let a browser ask the database questions
        through the session.
        """
        if not element_id:
            return None
        for entry in self.transcript:
            for element in entry.elements:
                if element.id == element_id:
                    return element
        for slot in self.sidebar.slots:
            for element in slot.elements:
                if element.id == element_id:
                    return element
        return None

    def held_element_ids(self) -> Set[str]:
        """Every element id this conversation is showing, feed and panel."""
        return {
            element.id for entry in self.transcript for element in entry.elements
        } | {element.id for slot in self.sidebar.slots for element in slot.elements}

    def holds_element(self, element_id: str) -> bool:
        """Whether this conversation is showing the element with that id.

        What the element route asks when the database has no row yet: a
        panel element is queued through the writer and may not be filed for
        a while, and a write refused in that window is a card that silently
        stops saving. Holding it is the authority -- the session sent it,
        and the caller has already been proven to own the session.
        """
        return self.find_element(element_id) is not None

    def element_written(self, element_id: str) -> bool:
        """Whether the element this conversation holds has a row to write back to.

        A feed element always does; a panel element only if its slot is
        ``persisted``. The element route asks before it writes: a throw-away
        loader that saved its props would otherwise gain a row, and the row
        would bring it back on a cold resume the slot itself never survives.
        """
        if any(
            element.id == element_id
            for entry in self.transcript
            for element in entry.elements
        ):
            return True
        return any(
            slot.persisted and element.id == element_id
            for slot in self.sidebar.slots
            for element in slot.elements
        )

    def forget_element(self, element_id: str) -> None:
        """The element's row is gone; drop every copy of it, and say so.

        The transcript half here, the panel half in ``ws.sidebar``, which
        also writes the panel's new shape down -- the row was deleted from
        the browser, and a reload must not put the card back that a cold
        resume would not.
        """
        from chainlit.ws.sidebar import forget_element

        for entry in self.transcript:
            entry.elements[:] = [e for e in entry.elements if e.id != element_id]
        forget_element(self, element_id)

    # --------------------------------------------------------------- the app

    async def call_action(self, action: Mapping[str, Any]) -> Any:
        """Run the application's callback for ``action``.

        Raises:
            LookupError: the application registered no callback under that
                name, which the HTTP route turns into a 404.
        """
        if self.runner is None:
            raise LookupError(action.get("name", ""))
        return await self.runner.call_action(self, action)

    async def release(self) -> None:
        """Give this conversation up: out of the registry, ended, torn down.

        Delegated, because the registry belongs to the application half and
        a session has no business knowing which one is holding it. With no
        application there is no registry either, and nothing to do.
        """
        if self.runner is None:
            return
        await self.runner.release(self)

    def release_soon(self) -> None:
        """Release without waiting for it. See ``CallbackRunner.release_soon``."""
        if self.runner is None:
            return
        self.runner.release_soon(self)

    # ----------------------------------------------------------------- files

    @property
    def files_dir(self) -> Path:
        """This session's spool directory. Not created until something lands."""
        if self._files_root is not None:
            return self._files_root / self.id
        from chainlit.config import FILES_DIRECTORY

        return Path(FILES_DIRECTORY) / self.id

    async def persist_file(
        self,
        name: str,
        mime: str,
        *,
        path: Optional[str] = None,
        content: Optional[bytes] = None,
    ) -> Dict[str, Any]:
        """Spool one file and return the reference the client uploads against.

        Only the id goes back. The path is the server's business, and the
        old shape leaked it to anyone who could upload.
        """
        if path is None and content is None:
            raise ValueError("Either path or content must be provided")

        self.files_dir.mkdir(parents=True, exist_ok=True)

        file_id = str(uuid.uuid4())
        file_path = self.files_dir / file_id
        if extension := mimetypes.guess_extension(mime):
            file_path = file_path.with_suffix(extension)

        if path is not None:
            await asyncio.to_thread(shutil.copyfile, path, file_path)
        else:
            assert content is not None
            await asyncio.to_thread(file_path.write_bytes, content)

        self.files[file_id] = {
            "id": file_id,
            "path": file_path,
            "name": name,
            "type": mime,
            "size": file_path.stat().st_size,
        }
        return {"id": file_id}

    # ----------------------------------------------------------- termination

    def cancel_work(self) -> None:
        """Stop everything this session is running, without waiting for it.

        Synchronous on purpose: the callers are the eviction sweep and the
        close path, and both need the session to stop *now* -- an await
        between deciding to evict and the eviction taking effect is a window
        another connection can arrive in.
        """
        for task in (self.current_task, self.thread_ready_task):
            if task is not None and not task.done():
                task.cancel()
        # Background work dies with the session like everything else: it is
        # not detached from the conversation, only from the composer.
        for task in list(self.background_tasks):
            if not task.done():
                task.cancel()
        if self.pending_ask is not None:
            self.pending_ask.cancel()

    def discard_files(self) -> None:
        """Remove the spool directory, if this session ever made one."""
        directory = self.files_dir
        if directory.is_dir():
            shutil.rmtree(directory, ignore_errors=True)
