"""``cl.AgentGraph``: a graph on the Agent Server, declared once, driven by the engine.

The application says which graph, where its server thread lives, what goes
into a run's ``context``, and what to do at the three moments that are its
business -- an interrupt waiting for a person, a custom frame, the end of a
run. Everything between those moments is the engine's: starting the run,
reading its stream into ``cl.Message``/``cl.Step``, rejoining it from the
cursor after a drop, judging whether a quiet run is alive, retrying a dead
one from its checkpoint, cancelling it on Stop, finishing it when nobody was
there to read it (the webhook, a cold resume). Before this module the one
consumer carried all of that in five files of its own.

What it refuses: to be a second LangGraph client API. There is no
``client`` property and no pass-through of SDK arguments; what a run needs
from the server is a parameter here with a reason, and a run started any
other way is a run the engine cannot recover.

Declare at import time, at module level, once per graph name::

    thread = cl.AgentGraph("thread", recursion_limit=60)

    @thread.context
    async def _(ref: cl.ThreadRef) -> dict: ...

    @thread.on_end
    async def _(run: cl.AgentRun, scope: cl.host.ThreadScope) -> None: ...

    @cl.on_message
    async def on_message(msg: cl.Message):
        await thread.run(input={"messages": [{"role": "user", "content": msg.content}]})
"""

from __future__ import annotations

import uuid
from typing import (
    TYPE_CHECKING,
    Any,
    Awaitable,
    Callable,
    Dict,
    List,
    Literal,
    Mapping,
    Optional,
    Sequence,
    Union,
)

import msgspec

from chainlit.agent_server.feed import FeedEntry, FeedLabels
from chainlit.agent_server.grant import PAY_MODES, PayMode
from chainlit.logger import logger

if TYPE_CHECKING:
    from langgraph_sdk.client import LangGraphClient

    from chainlit.config import AgentServerSettings
    from chainlit.host import ThreadScope

__all__ = [
    "AgentBusyError",
    "AgentGraph",
    "AgentInterrupt",
    "AgentRetryRefused",
    "AgentRun",
    "AgentThread",
    "Multitask",
    "ThreadRef",
    "graphs",
]

Multitask = Literal["reject", "interrupt", "enqueue"]

#: Context keys the engine fills itself. ``@graph.context`` may not set them:
#: a grant an application could overwrite would be no grant.
ENGINE_CONTEXT_KEYS = ("thread_id", "user_identifier", "grant")

#: The key of ``@graph.context``'s result the engine signs into the grant as
#: its ``ref`` and removes from the context.
GRANT_REF_KEY = "grant_ref"


class AgentBusyError(RuntimeError):
    """A run of this graph is already going in this thread and ``multitask="reject"``."""


class AgentRetryRefused(RuntimeError):
    """A retry was refused. ``reason``: ``ceiling``, ``vetoed``, ``nothing_to_resume``, ``no_run``."""

    def __init__(self, reason: str, message: str = "") -> None:
        super().__init__(message or reason)
        self.reason = reason


class AgentThread(msgspec.Struct, frozen=True):
    """Which server thread a chainlit thread's runs live in.

    - ``same()``: the server thread *is* the chainlit thread id. The
      conversation and the graph's memory are one thing.
    - ``derived(key)``: ``uuid5(thread_id, key)`` -- a second, separate
      memory under the same conversation (a background scenario beside the
      chat's own agent), stable across processes and resumes.
    - ``stateless()``: no server thread. Nothing to rejoin, resume or retry;
      the run is read once, or not at all.
    """

    kind: Literal["same", "derived", "stateless"]
    key: str = ""

    @classmethod
    def same(cls) -> "AgentThread":
        return cls("same")

    @classmethod
    def derived(cls, key: str) -> "AgentThread":
        if not key:
            raise ValueError("AgentThread.derived needs a non-empty key")
        return cls("derived", key)

    @classmethod
    def stateless(cls) -> "AgentThread":
        return cls("stateless")

    def server_thread(self, thread_id: str) -> Optional[str]:
        """The server thread id for chainlit thread ``thread_id``; ``None`` when stateless."""
        if self.kind == "same":
            return thread_id
        if self.kind == "derived":
            return str(uuid.uuid5(_namespace(thread_id), f"derived:{self.key}"))
        return None


class ThreadRef(msgspec.Struct, frozen=True):
    """What ``@graph.context`` is told about the run it is building a context for."""

    thread_id: str
    user_identifier: Optional[str]
    server_thread: Optional[str]
    graph: str


class AgentInterrupt(msgspec.Struct, frozen=True):
    """One ``interrupt(value)`` the graph is waiting on. Answer it by ``id``."""

    id: str
    value: Any = None


class AgentRun(msgspec.Struct, kw_only=True):
    """A run, as the engine knows it when it hands it to the application.

    ``status`` is the server's -- ``success``, ``error``, ``timeout``,
    ``interrupted`` (cancelled) -- or the engine's own two: ``waiting`` (the
    run ended on an interrupt; the thread waits for ``resume``) and
    ``running``/``pending`` (returned by a background ``run`` before it ends).
    """

    graph: str
    thread_id: str
    server_thread: Optional[str]
    run_id: str
    status: str
    #: The first run of the chain this one retries; ``None`` on a first run.
    origin: Optional[str] = None
    retries: int = 0
    cancel_reason: Optional[str] = None
    error: Optional[str] = None
    #: The root graph's state as the webhook carried it. ``None`` when the
    #: run was read from its stream: ``updates`` are not state, and asking
    #: for it costs a round trip the handler may not want -- ``graph.state()``.
    values: Optional[Dict[str, Any]] = None
    interrupts: List[AgentInterrupt] = []
    #: Pressed Stop (``status == "interrupted"`` for this reason).
    stopped: bool = False

    @property
    def result_id(self) -> str:
        """A step id for the application's own "the turn is over" message.

        Stable per chain of retries, so a finish delivered twice -- by the
        stream and the webhook, or by a webhook the server retried --
        replaces the first message instead of adding a second one.
        """
        return message_step_id(self.thread_id, "result", self.origin or self.run_id)


def _namespace(thread_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(thread_id)
    except ValueError:
        return uuid.uuid5(uuid.NAMESPACE_URL, f"chainlit-thread:{thread_id}")


def message_step_id(thread_id: str, kind: str, key: str) -> str:
    """The step id the engine draws something under. Stable, so drawing twice is drawing once.

    Keyed by the chainlit thread rather than the run: a retry from a
    checkpoint is a new run that can carry the very same message ids, and a
    reply drawn once by the first run and again by the retry is the
    duplicate this id exists to prevent.
    """
    return str(uuid.uuid5(_namespace(thread_id), f"agent:{kind}:{key}"))


ContextHook = Callable[[ThreadRef], Awaitable[Mapping[str, Any]]]
InterruptHook = Callable[[List[AgentInterrupt]], Awaitable[Any]]
CustomHook = Callable[[Any], Awaitable[None]]
EndHook = Callable[[AgentRun, "ThreadScope"], Awaitable[None]]
RetryHook = Callable[[AgentRun], Awaitable[Union[bool, str, None]]]
FeedEntryHook = Callable[[FeedEntry], Awaitable[Optional[FeedEntry]]]
FeedHereHook = Callable[[], bool]

_graphs: Dict[str, "AgentGraph"] = {}


def graphs() -> Mapping[str, "AgentGraph"]:
    """Every graph declared in this process, by name. The webhook routes by it."""
    return _graphs


class AgentGraph:
    """A graph on the Agent Server, as this application runs it.

    Args:
        name: The graph id in the server's ``langgraph.json`` -- also the key
            the webhook and ``__agent_runs`` find this declaration by, so it
            is unique per process.
        recursion_limit: Required, with no default: the server's default
            silently differs between versions, and a run that hits it ends
            as an error nobody chose.
        url: The server; ``[agent_server].url`` when ``None``.
        assistant: The assistant id runs are created against; ``name`` when ``None``.
        thread: ``AgentThread.same()`` by default.
        multitask: What a message arriving while a run is going does.
            ``"reject"`` (the default): the composer is shut while the run
            goes, and a second ``run`` raises ``AgentBusyError``.
            ``"interrupt"``: the run in flight is cancelled with reason
            ``taken`` and the new one starts after it (a steer).
            ``"enqueue"``: the new one waits its turn on the server.
        background: Read the run as background work (``cl.run_in_background``):
            the composer stays open and ``run`` returns once the run exists.
            Defaults to ``False`` for ``reject`` and ``True`` otherwise --
            steering needs an open composer -- and ``False`` with another
            ``multitask`` is refused.
        stream_modes: ``updates`` (drawn) and ``custom`` (engine frames and
            ``@on_custom``); other modes are refused rather than ignored.
        subgraphs: Stream subgraph events too: their interrupts and custom
            frames are read, their messages are not drawn.
        steps: Draw a ``cl.Step`` per tool call of the root graph.
        author: The name messages are shown under; ``[UI].name`` when ``None``.
        auto_retries: Retries from the checkpoint the engine makes on its own
            when a run went silent or failed. ``max_retries`` bounds those and
            ``graph.retry()`` together.
        feed: The feed journal (``agent_server.feed``): every conversation
            line the graph did not see and every click since its last run go
            in front of the next run's input ``messages``, worded by these
            labels. Off (``None``) unless given: the graph must read an
            ``ai`` named ``app`` and a ``human`` named ``click`` as what they
            are. A stateless graph has no history to keep in step and never
            gets it. Clicks are held only in a conversation the graph
            answers in -- ``@feed_here``, or one it has run in.
    """

    def __init__(
        self,
        name: str,
        *,
        recursion_limit: int,
        url: Optional[str] = None,
        assistant: Optional[str] = None,
        thread: AgentThread = AgentThread.same(),
        multitask: Multitask = "reject",
        background: Optional[bool] = None,
        stream_modes: Sequence[str] = ("updates", "custom"),
        subgraphs: bool = True,
        steps: bool = True,
        author: Optional[str] = None,
        auto_retries: int = 1,
        max_retries: int = 2,
        pay: PayMode = "per_op",
        feed: Optional[FeedLabels] = None,
    ) -> None:
        if not name:
            raise ValueError("an AgentGraph needs a name")
        if pay not in PAY_MODES:
            raise ValueError(f"unknown pay {pay!r}; expected one of {PAY_MODES}")
        if recursion_limit <= 0:
            raise ValueError("recursion_limit must be positive")
        if multitask not in ("reject", "interrupt", "enqueue"):
            raise ValueError(f"unknown multitask {multitask!r}")
        unknown = set(stream_modes) - {"updates", "custom"}
        if unknown or "updates" not in stream_modes:
            raise ValueError(
                "stream_modes must include 'updates' and may add only 'custom'; "
                f"got {tuple(stream_modes)!r}"
            )
        if background is None:
            background = multitask != "reject"
        elif not background and multitask != "reject":
            raise ValueError(
                f"multitask={multitask!r} needs an open composer: a message can "
                "only arrive during a run that is read in the background."
            )
        if auto_retries < 0 or max_retries < auto_retries:
            raise ValueError("need 0 <= auto_retries <= max_retries")
        self.name = name
        self.recursion_limit = recursion_limit
        self.url = url
        self.assistant = assistant or name
        self.thread = thread
        self.multitask: Multitask = multitask
        self.background = background
        self.stream_modes = tuple(stream_modes)
        self.subgraphs = subgraphs
        self.steps = steps
        self.author = author
        self.auto_retries = auto_retries
        self.max_retries = max_retries
        #: Who pays for the run's operations, signed into its grant. The
        #: caller's declaration, never inferred by the receiving side.
        self.pay: PayMode = pay
        self.feed: Optional[FeedLabels] = None if thread.kind == "stateless" else feed

        self._context: Optional[ContextHook] = None
        self._on_interrupt: Optional[InterruptHook] = None
        self._on_custom: Dict[Optional[str], CustomHook] = {}
        self._on_end: Optional[EndHook] = None
        self._on_retry: Optional[RetryHook] = None
        self._feed_entry: Optional[FeedEntryHook] = None
        self._feed_here: Optional[FeedHereHook] = None
        self._client: Optional["LangGraphClient"] = None
        self._client_key: Optional[tuple[str, Optional[str]]] = None
        self._ensured_threads: set[str] = set()
        self._schema_checked = False

        if name in _graphs:
            # A re-import under the file watcher declares the graph again;
            # the new declaration is the one whose handlers exist.
            logger.debug("AgentGraph %r declared again; the new one wins", name)
        _graphs[name] = self

    def __repr__(self) -> str:
        return f"<AgentGraph {self.name!r} thread={self.thread.kind}>"

    # ------------------------------------------------------------ handlers

    def context(self, fn: ContextHook) -> ContextHook:
        """``@graph.context``: what goes into a run's ``context`` besides the engine's keys.

        Called for every run, retries included, with a ``ThreadRef``. The
        engine adds ``thread_id``, ``user_identifier`` and ``grant`` itself
        and they win over anything returned here. The server drops any key
        the graph's ``context_schema`` does not declare, silently; in debug
        mode the engine compares and warns.

        ``grant_ref`` (``GRANT_REF_KEY``) is taken out of what is returned
        and signed into the grant as its ``ref`` -- not sent as a key.
        """
        self._context = fn
        return fn

    def on_interrupt(self, fn: InterruptHook) -> InterruptHook:
        """``@graph.on_interrupt``: the run stopped on ``interrupt()``; return the answer.

        Called in the session with every interrupt of the superstep. Return
        ``None`` to leave the thread waiting (the person did not answer; a
        resume of the chat asks again). One interrupt: return its value.
        Several: return ``{interrupt.id: value}`` for each. Only ever called
        where a person can be asked -- never from the webhook.
        """
        self._on_interrupt = fn
        return fn

    def on_custom(
        self, key: Optional[str] = None
    ) -> Callable[[CustomHook], CustomHook]:
        """``@graph.on_custom("activity")``: a custom frame's value under ``key``.

        ``@graph.on_custom()`` with no key gets every frame no keyed handler
        took, whole. The ``chainlit`` key is the engine's
        (``agent_server.frames``) and never reaches a handler.
        """
        if key == "chainlit":
            raise ValueError("the 'chainlit' custom key is the engine's")

        def register(fn: CustomHook) -> CustomHook:
            self._on_custom[key] = fn
            return fn

        return register

    def on_end(self, fn: EndHook) -> EndHook:
        """``@graph.on_end``: a run is over. Called exactly once per run, on whichever road ends it.

        ``scope`` says where: ``scope.live`` when a session holds the thread
        (the stream's own end, a Stop, a resume), otherwise a detached
        session (the webhook of a run whose reader is gone). The ``cl.*``
        API works on both. Not called for a run that ended on an interrupt
        (it is ``waiting``; its resume's run ends the turn) nor for one
        cancelled to make room for a steer or a retry (its successor does).
        A handler that raises is retried by the next road that finishes the
        run.
        """
        self._on_end = fn
        return fn

    def on_retry(self, fn: RetryHook) -> RetryHook:
        """``@graph.on_retry``: may this run be retried from its checkpoint?

        Return ``False`` or a reason string to refuse (a budget spent, a
        ceiling of the application's own); ``True``/``None`` to allow.
        Consulted by automatic retries and ``graph.retry()`` alike.
        """
        self._on_retry = fn
        return fn

    def feed_entry(self, fn: FeedEntryHook) -> FeedEntryHook:
        """``@graph.feed_entry``: change or drop a journal line before a run is told it.

        Called with each ``FeedEntry`` the next run's input carries, in
        order. Return it (or ``dataclasses.replace(entry, text=...)``) to
        tell it, ``None`` to leave it out. A handler that raises is logged
        and the line is told as it was.
        """
        self._feed_entry = fn
        return fn

    def feed_here(self, fn: FeedHereHook) -> FeedHereHook:
        """``@graph.feed_here``: is the current conversation one this graph answers in?

        Called (sync, in the session's context) on every click, before its
        callback: ``True`` holds the click for the graph's next run. Without
        it, a click is held only in a conversation the graph has run in --
        and the clicks before its first run there are not told. A handler
        that raises is logged and holds nothing.
        """
        self._feed_here = fn
        return fn

    # -------------------------------------------------------------- driving

    async def run(
        self,
        input: Optional[Mapping[str, Any]] = None,
        *,
        command: Optional[Mapping[str, Any]] = None,
        metadata: Optional[Mapping[str, Any]] = None,
        steer: Optional[bool] = None,
    ) -> AgentRun:
        """Start a run in the current thread and read it into the feed.

        Foreground (``background=False``): returns when the run is over,
        after ``@on_end``. Background: returns once the run exists, with
        ``status="running"``; the reading goes on as the session's
        background work. ``steer=True`` treats this call as
        ``multitask="interrupt"`` whatever the declaration says;
        ``steer=False`` as ``reject``.

        Raises:
            AgentBusyError: a run is going and this call may not displace it.
        """
        from chainlit.agent_server import engine

        return await engine.start(
            self, input=input, command=command, metadata=metadata, steer=steer
        )

    async def resume(self, value: Any) -> AgentRun:
        """Answer the interrupt(s) the thread is waiting on and read the run that follows.

        ``value`` as ``@on_interrupt`` would return it. For a waiting run
        restored after a resume, when the application asks the question
        itself rather than through ``@on_interrupt``.

        Raises:
            LookupError: nothing in this thread is waiting.
        """
        from chainlit.agent_server import engine

        return await engine.resume(self, value)

    async def cancel(self) -> None:
        """Stop this graph's run in the current thread, as the Stop button does."""
        from chainlit.agent_server import engine

        await engine.stop_graph(self)

    async def retry(self, run_id: Optional[str] = None) -> AgentRun:
        """Retry a run from its last checkpoint -- the latest one by default.

        Same chain (``origin``), one more retry; what the run already did is
        kept, what it was doing is done again.

        Raises:
            AgentRetryRefused: past ``max_retries``, vetoed by ``@on_retry``,
                or nothing checkpointed to resume from.
        """
        from chainlit.agent_server import engine

        return await engine.retry(self, run_id)

    async def join(self) -> Optional[AgentRun]:
        """Read the run still going in this thread from where it was left, if there is one."""
        from chainlit.agent_server import engine

        return await engine.join(self)

    async def state(self, thread_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """The server thread's current state values; ``None`` when stateless or absent."""
        from chainlit.agent_server import engine

        return await engine.state_values(self, thread_id)

    # ------------------------------------------------------------ plumbing

    def settings(self) -> "AgentServerSettings":
        from chainlit.config import config

        return config.agent_server

    def client(self) -> "LangGraphClient":
        """The SDK client, one per graph and settings, made on first use."""
        import os

        from chainlit.agent_server.client import make_client

        settings = self.settings()
        url = self.url or settings.url
        key = (
            (os.environ.get(settings.api_key_env) or None)
            if settings.api_key_env
            else None
        )
        if self._client is None or self._client_key != (url, key):
            self._client = make_client(
                url,
                api_key=key,
                connect_timeout=settings.connect_timeout,
                read_timeout=settings.read_timeout,
            )
            self._client_key = (url, key)
        return self._client

    async def aclose(self) -> None:
        client, self._client = self._client, None
        self._client_key = None
        if client is not None:
            try:
                await client.aclose()
            except Exception:  # pragma: no cover - nothing to do on shutdown
                logger.warning("Agent Server client of %s did not close", self.name)
