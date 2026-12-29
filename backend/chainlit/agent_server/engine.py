"""Starting, reading, recovering and finishing runs. The part of the module that waits.

``graph.py`` is what an application declares; this is what the engine does
with it. Every function runs with a session bound in the context -- the
person's own (``on_message``, Stop, a resume) or the detached one
``cl.host.in_thread`` builds (the webhook) -- and writes ``__agent_runs``
through that session only, which is what keeps one writer per thread
(``chainlit.ws.agent_runs``).

A run has three possible readers and exactly one finisher:

- **its stream**, read by the task that started it (``drive``). A dropped
  stream is rejoined from the cursor, a quiet one is judged
  (``liveness.assess``): rejoined if the run lives, retried from its
  checkpoint if it went silent or failed, left alone if it is queued (a
  0.20 drain puts a run back in the queue; waiting is the answer, not a
  retry of our own);
- **the webhook** (``finish_from_webhook``), for a run whose reader is gone
  -- the tab closed, the process restarted mid-run;
- **a cold resume** (``on_resume``), for a run nobody finished: finished
  now if it ended, rejoined if it is still going, asked again if it waits
  on a person.

Whichever gets there first calls ``@on_end``; ``AgentRunsState.claim_final``
is the dedup, and every drawing is keyed by an id from the stream, so the
losers draw nothing twice.

The Stop button is not a cancellation of the reading task -- teardown
cancels that task too, and a closed tab must not kill the run. Stop is the
runner telling this module (``on_stop``), which cancels on the server.
"""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from contextlib import suppress
from typing import (
    TYPE_CHECKING,
    Any,
    AsyncIterator,
    Awaitable,
    Callable,
    Dict,
    List,
    Mapping,
    Optional,
    Tuple,
    cast,
)

from chainlit import persist
from chainlit.agent_server.client import (
    cancel_run,
    is_conflict,
    is_not_found,
    with_retry,
)
from chainlit.agent_server.feed import FeedEntry, journal, stamp
from chainlit.agent_server.grant import mint_grant
from chainlit.agent_server.graph import (
    ENGINE_CONTEXT_KEYS,
    GRANT_REF_KEY,
    AgentBusyError,
    AgentGraph,
    AgentInterrupt,
    AgentRetryRefused,
    AgentRun,
    ThreadRef,
    graphs,
)
from chainlit.agent_server.liveness import Liveness, Thresholds, assess, epoch
from chainlit.agent_server.render import Renderer, interrupts_of_state
from chainlit.context import context
from chainlit.logger import logger
from chainlit.utils import utc_now
from chainlit.ws.agent_runs import (
    CLICK_LABEL_MAX,
    FeedClick,
    FeedCursor,
    RunEntry,
    click_key,
)

if TYPE_CHECKING:
    from chainlit.runner import ApplicationRunner
    from chainlit.ws.session import Session

__all__ = [
    "finalize",
    "finish_from_webhook",
    "join",
    "on_resume",
    "on_stop",
    "resume",
    "retry",
    "start",
    "state_values",
    "stop_graph",
]

TERMINAL = ("success", "error", "timeout", "interrupted")

#: A follow-up a cold resume schedules once ``on_chat_resume`` is done:
#: ``(graph, coroutine factory)``. The runner picks the slot from
#: ``graph.background``.
FollowUp = Tuple[AgentGraph, Callable[[], Awaitable[Any]]]


class _RunState:
    """One run being read: what the stream has told us so far."""

    __slots__ = (
        "cancel_reason",
        "carried",
        "created",
        "cursor",
        "error",
        "feed",
        "feed_start",
        "last_frame_at",
        "origin",
        "retries",
        "run_id",
        "said",
        "server_thread",
        "status",
        "thread_id",
        "told",
        "turn",
    )

    def __init__(
        self,
        *,
        thread_id: str,
        server_thread: Optional[str],
        run_id: Optional[str] = None,
        origin: Optional[str] = None,
        retries: int = 0,
        cursor: Optional[str] = None,
    ) -> None:
        self.thread_id = thread_id
        self.server_thread = server_thread
        self.run_id = run_id
        self.origin = origin
        self.retries = retries
        self.cursor = cursor
        self.status = "pending"
        self.error: Optional[str] = None
        self.cancel_reason: Optional[str] = None
        self.last_frame_at: Optional[float] = None
        self.created: "asyncio.Future[str]" = asyncio.get_running_loop().create_future()
        #: The turn this run answers and the message under it (``RunEntry``).
        self.turn: Optional[str] = None
        self.said: Optional[str] = None
        #: The feed cursor and the presses per click id this run's input
        #: told, applied once the run has a checkpoint (``_apply_feed``).
        self.feed: Optional[FeedCursor] = None
        #: The cursor the journal begins at, set when the run exists if the
        #: graph has none yet: a run that dies before its first checkpoint
        #: must not make the thread look like one that ran before the journal.
        self.feed_start: Optional[FeedCursor] = None
        self.told: Dict[str, int] = {}
        #: ``feed``/``told`` came from the run this one retries or resumes,
        #: whose input may never have reached a checkpoint: applied on a
        #: checkpoint of this run's own (``updates``), never on a bare end.
        self.carried = False


def _session() -> "Session":
    return context.session


def _identifier(session: "Session") -> Optional[str]:
    user = session.user
    return getattr(user, "identifier", None) if user is not None else None


def _thresholds(graph: AgentGraph) -> Thresholds:
    s = graph.settings()
    return Thresholds(
        slow_after=s.slow_after,
        stream_silence=s.stream_silence,
        silent_after=s.silent_after,
        pending_stuck=s.pending_stuck,
    )


def _is_live(session: "Session") -> bool:
    runner = session.runner
    registry = getattr(runner, "registry", None)
    return registry is not None and registry.find_thread(session.thread_id) is session


def _snapshot(graph: AgentGraph, rs: _RunState, **extra: Any) -> AgentRun:
    return AgentRun(
        graph=graph.name,
        thread_id=rs.thread_id,
        server_thread=rs.server_thread,
        run_id=rs.run_id or "",
        status=rs.status,
        origin=rs.origin,
        retries=rs.retries,
        cancel_reason=rs.cancel_reason,
        error=rs.error,
        **extra,
    )


# ------------------------------------------------------------------- start


async def start(
    graph: AgentGraph,
    *,
    input: Optional[Mapping[str, Any]],
    command: Optional[Mapping[str, Any]],
    metadata: Optional[Mapping[str, Any]],
    steer: Optional[bool],
) -> AgentRun:
    session = _session()
    thread_id = session.thread_id
    if not thread_id:
        raise RuntimeError("a run needs a thread; this session has none yet")
    multitask = graph.multitask
    if steer is True:
        multitask = "interrupt"
    elif steer is False:
        multitask = "reject"

    # A question nobody answered is not answered by a new message: the new
    # run starts over, and the waiting one is closed for good -- or the next
    # resume would find it unfinished and report its turn as a success.
    for run_id, entry in session.agent_runs.ordered(graph.name):
        if entry.status == "waiting" and not entry.finalized:
            _mark_superseded(graph, run_id, "abandoned", status="success")

    strategy = "reject"
    active = session.agent_runs.active(graph.name)
    if active:
        if multitask == "reject":
            raise AgentBusyError(
                f"graph {graph.name!r} is already running in thread {thread_id}"
            )
        if multitask == "interrupt":
            # Taken, not stopped: the run being displaced ends as
            # ``interrupted`` with ``cancel_reason="taken: ..."``, and its
            # ending is its successor's to report.
            for run_id, _ in active:
                await _supersede(graph, run_id)
        strategy = "enqueue"

    rs = _RunState(
        thread_id=thread_id, server_thread=graph.thread.server_thread(thread_id)
    )
    rs.feed_start = _feed_start(graph)
    input, rs.feed, rs.told = await feed_input(graph, input)
    stream = await _new_stream(
        graph, rs, input=input, command=command, metadata=metadata, strategy=strategy
    )
    return await _launch(graph, rs, stream)


async def feed_input(
    graph: AgentGraph, input: Optional[Mapping[str, Any]]
) -> Tuple[Optional[Mapping[str, Any]], Optional[FeedCursor], Dict[str, int]]:
    """``input`` with the feed journal in front of its ``messages``, as a run started now gets it.

    Returns ``(input, cursor, told)``: the cursor and the presses told per
    click id are the run's to apply once it has a checkpoint
    (``_apply_feed``) -- a run that never got one told nothing. Every click
    held is told, in a line of its own or in the count of the lines cut
    (``FeedLabels.max_lines``). Changes nothing itself. Only an input that carries a
    ``messages`` list is told anything: a command, a retry, an input of
    another shape keep the journal for the next run that does.
    """
    labels = graph.feed
    if labels is None or input is None:
        return input, None, {}
    messages = input.get("messages")
    if not isinstance(messages, list):
        return input, None, {}
    session = _session()
    runs = session.agent_runs.graphs.get(graph.name)
    open_turn = context.current_run
    entries, cursor = journal(
        session.transcript,
        runs.clicks if runs is not None else (),
        [entry for _, entry in session.agent_runs.ordered(graph.name)],
        graph=graph.name,
        cursor=runs.feed if runs is not None else None,
        labels=labels,
        now=utc_now(),
        said=open_turn.parent_id if open_turn is not None else None,
    )
    ids = {held.id: held.count for held in (runs.clicks if runs is not None else ())}
    told: List[Dict[str, Any]] = []
    for entry in entries:
        kept: Optional[FeedEntry] = entry
        if graph._feed_entry is not None:
            try:
                kept = await graph._feed_entry(entry)
            except Exception:
                logger.exception(
                    "feed_entry of graph %s failed on %s", graph.name, entry.id
                )
                kept = entry
        if kept is not None:
            told.append(kept.message())
    if not told:
        return input, cursor, ids
    return {**input, "messages": [*told, *messages]}, cursor, ids


def record_click(session: "Session", action: Mapping[str, Any]) -> None:
    """A button was pressed: held for every graph that keeps a feed journal.

    Before its callback runs, so a callback that starts a run tells the run
    the click that started it; written down at once, so a click survives
    the session that saw it.
    """
    now = utc_now()
    click = FeedClick(
        id=uuid.uuid4().hex,
        action=str(action.get("id") or ""),
        name=str(action.get("name") or ""),
        label=str(action.get("label") or "")[:CLICK_LABEL_MAX],
        at=now,
        last=now,
        for_id=action.get("forId") or None,
        key=click_key(action.get("payload")),
    )
    held = False
    for graph in graphs().values():
        if graph.feed is not None and _feeds_here(graph, session):
            session.agent_runs.add_click(graph.name, click)
            held = True
    if held:
        persist.patch_agent_runs(session)


def _feeds_here(graph: AgentGraph, session: "Session") -> bool:
    """Does ``graph`` answer in this conversation (``@feed_here``, or it ran here)?"""
    if graph._feed_here is None:
        runs = session.agent_runs.graphs.get(graph.name)
        return runs is not None and bool(runs.runs)
    try:
        return bool(graph._feed_here())
    except Exception:
        logger.exception("feed_here of graph %s failed", graph.name)
        return False


def _feed_start(graph: AgentGraph) -> Optional[FeedCursor]:
    """The journal's first cursor in this thread: from the beginning, if the
    graph has never run here; ``None`` -- an old thread, or one that has a
    cursor already -- leaves it to the run's own (``_on_created``)."""
    if graph.feed is None:
        return None
    runs = _session().agent_runs.graphs.get(graph.name)
    if runs is not None and (runs.feed is not None or runs.runs):
        return None
    return FeedCursor()


def _apply_feed(graph: AgentGraph, rs: _RunState, session: "Session") -> bool:
    """The run's input is in the graph's history: what it told is told.

    Called on the run's first ``updates`` (its input checkpointed, a node
    done) or its successful end -- not on creation: a run that dies before
    its first checkpoint keeps nothing, and the next run tells it all again
    under the same ids. ``True`` if anything moved (the caller writes it).
    """
    if rs.feed is None:
        return False
    cursor, rs.feed = rs.feed, None
    told, rs.told = rs.told, {}
    ledger = session.agent_runs
    entry = ledger.entry(graph.name, rs.run_id or "")
    if entry is not None:
        entry.feed, entry.feed_clicks = None, {}
    runs = ledger.graphs.get(graph.name)
    if runs is None:
        return False
    # Forward only: a run that was told less, applied after one told more,
    # must not move the cursor back.
    if runs.feed is None or stamp(cursor.at) >= stamp(runs.feed.at):
        runs.feed = cursor
    ledger.told_clicks(graph.name, told)
    return True


def _carry(rs: _RunState, nxt: _RunState, graph: AgentGraph) -> None:
    """The run ``nxt`` continues ``rs``'s input: what it told goes with it."""
    nxt.feed, nxt.told = rs.feed, rs.told
    nxt.carried = rs.feed is not None
    rs.feed, rs.told = None, {}
    entry = _session().agent_runs.entry(graph.name, rs.run_id or "")
    if entry is not None:
        entry.feed, entry.feed_clicks = None, {}


def _pending(rs: _RunState, entry: RunEntry) -> None:
    """``rs``, rebuilt from the record, gets what its run told and did not apply."""
    if entry.feed is not None:
        rs.feed, rs.told = entry.feed, dict(entry.feed_clicks)


async def _launch(
    graph: AgentGraph, rs: _RunState, stream: AsyncIterator[Any]
) -> AgentRun:
    """Read the run in this task, or hand it to background work and return once it exists."""
    if not graph.background:
        return await drive(graph, rs, stream)
    from chainlit.background import run_in_background

    run_in_background(drive(graph, rs, stream))
    await rs.created
    rs.status = "running"
    return _snapshot(graph, rs)


async def _ensure_thread(graph: AgentGraph, rs: _RunState, user: Optional[str]) -> None:
    server_thread = rs.server_thread
    if server_thread is None or server_thread in graph._ensured_threads:
        return
    client = graph.client()
    await with_retry(
        lambda: client.threads.create(
            thread_id=server_thread,
            if_exists="do_nothing",
            graph_id=graph.name,
            metadata={
                "chainlit_thread_id": rs.thread_id,
                "chainlit_graph": graph.name,
                "chainlit_user": user or "",
            },
        ),
        operation=f"threads.create({server_thread})",
    )
    graph._ensured_threads.add(server_thread)


async def _context(
    graph: AgentGraph, rs: _RunState, user: Optional[str], turn: Optional[str]
) -> Dict[str, Any]:
    """The run's ``context``: the application's keys, then the engine's over them."""
    ref = ThreadRef(
        thread_id=rs.thread_id,
        user_identifier=user,
        server_thread=rs.server_thread,
        graph=graph.name,
    )
    own: Dict[str, Any] = dict(await graph._context(ref)) if graph._context else {}
    grant_ref = own.pop(GRANT_REF_KEY, None)
    if grant_ref is not None and not isinstance(grant_ref, str):
        raise TypeError(
            f"@{graph.name}.context returned {GRANT_REF_KEY}={grant_ref!r}; "
            "a grant ref is a string"
        )
    clash = [key for key in ENGINE_CONTEXT_KEYS if key in own]
    if clash:
        logger.warning(
            "@%s.context returned engine keys %s; the engine's values win",
            graph.name,
            clash,
        )
    ctx = {**own, "thread_id": rs.thread_id, "user_identifier": user}
    settings = graph.settings()
    secret = (
        os.environ.get(settings.grant_secret_env) if settings.grant_secret_env else None
    )
    if secret:
        ctx["grant"] = mint_grant(
            secret,
            thread_id=rs.thread_id,
            user_identifier=user,
            graph=graph.name,
            pay=graph.pay,
            ref=grant_ref,
            turn=turn,
            ttl=settings.grant_ttl,
        )
    await _check_context_schema(graph, ctx)
    return ctx


async def _check_context_schema(graph: AgentGraph, ctx: Mapping[str, Any]) -> None:
    """In debug, warn about context keys the graph's schema does not declare.

    The server drops them without a word (``_filter_context_by_schema``), so
    a renamed field arrives as nothing and the graph runs on its default.
    Once per graph and process, and never fatal: the schema endpoint is a
    convenience, not a dependency.
    """
    from chainlit.config import config

    if graph._schema_checked or not config.run.debug:
        return
    graph._schema_checked = True
    try:
        client = graph.client()
        assistant = graph.assistant
        try:
            uuid.UUID(assistant)
        except ValueError:
            # ``/schemas`` takes an assistant id only, where a run takes a
            # graph name as well: the graph's own default assistant.
            found = await client.assistants.search(graph_id=assistant, limit=1)
            if not found:
                return
            assistant = str(found[0]["assistant_id"])
        schemas = await client.assistants.get_schemas(assistant)
    except Exception as error:
        logger.debug("No schemas for %s: %s", graph.name, error)
        return
    schema = (schemas or {}).get("context_schema") or {}
    declared = set((schema.get("properties") or {}).keys())
    if declared:
        missing = sorted(set(ctx) - declared)
        if missing:
            logger.warning(
                "Graph %s does not declare context keys %s; the server will drop them",
                graph.name,
                missing,
            )


async def _new_stream(
    graph: AgentGraph,
    rs: _RunState,
    *,
    input: Optional[Mapping[str, Any]] = None,
    command: Optional[Mapping[str, Any]] = None,
    metadata: Optional[Mapping[str, Any]] = None,
    strategy: str = "reject",
) -> AsyncIterator[Any]:
    """Create a run and return its stream. Nothing is sent until the stream is read."""
    session = _session()
    user = _identifier(session)
    await _ensure_thread(graph, rs, user)
    # The turn this run answers, named explicitly for whoever draws for it
    # from outside this task: its operations (through the grant) and its
    # webhook (through the metadata). ``None`` -- started by a click, a
    # resume, a job -- and they draw to the root.
    open_turn = context.current_run
    turn = open_turn.id if open_turn else None
    rs.turn = turn
    rs.said = open_turn.parent_id if open_turn is not None else None
    ctx = await _context(graph, rs, user, turn)
    run_metadata = {
        **dict(metadata or {}),
        "chainlit_thread_id": rs.thread_id,
        "chainlit_graph": graph.name,
        "chainlit_user": user or "",
        "chainlit_origin": rs.origin or "",
        "chainlit_retry": rs.retries,
        "chainlit_turn": turn or "",
    }
    settings = graph.settings()

    def created(meta: Mapping[str, Any]) -> None:
        _on_created(graph, rs, session, meta)

    kwargs: Dict[str, Any] = dict(
        input=dict(input) if input is not None else None,
        command=dict(command) if command is not None else None,
        stream_mode=cast(Any, list(graph.stream_modes)),
        stream_subgraphs=graph.subgraphs,
        # Event ids -- the cursor -- are only kept for resumable runs on
        # the in-memory server; 0.19+ keeps them regardless. Always on.
        stream_resumable=True,
        metadata=run_metadata,
        config={"recursion_limit": graph.recursion_limit},
        context=ctx,
        webhook=settings.webhook_url or None,
        # The run outlives the socket reading it: a closed tab is the
        # webhook's business, never a cancellation.
        on_disconnect="continue",
        on_run_created=created,
    )
    if rs.server_thread is not None:
        kwargs["multitask_strategy"] = strategy
    return graph.client().runs.stream(rs.server_thread, graph.assistant, **kwargs)


def _on_created(
    graph: AgentGraph, rs: _RunState, session: "Session", meta: Mapping[str, Any]
) -> None:
    run_id = str(meta.get("run_id") or "")
    if not run_id or rs.run_id == run_id:
        return
    rs.run_id = run_id
    if rs.server_thread is None and meta.get("thread_id"):
        # A stateless run still has a thread for as long as it runs; it is
        # what ``runs.get`` and ``join`` are addressed by.
        rs.server_thread = str(meta["thread_id"])
    entry = session.agent_runs.record(
        graph.name,
        run_id,
        server_thread=graph.thread.server_thread(rs.thread_id),
        keep=graph.settings().runs_kept,
        origin=rs.origin,
        retries=rs.retries,
        turn=rs.turn,
        said=rs.said,
    )
    if graph.thread.kind == "stateless":
        entry.server_thread = rs.server_thread
    runs = session.agent_runs.graphs.get(graph.name)
    if runs is not None and runs.feed is None and rs.feed is not None:
        # The journal begins here: from the start in a new thread, from now
        # in one that ran before it. What this run told moves it further
        # only once the run has a checkpoint (``_apply_feed``).
        runs.feed = rs.feed_start or rs.feed
    if rs.feed is not None:
        entry.feed, entry.feed_clicks = rs.feed, dict(rs.told)
    session.agent_runs.reading.add(run_id)
    persist.patch_agent_runs(session)
    if not rs.created.done():
        rs.created.set_result(run_id)


# ------------------------------------------------------------------ reading


class _Reader:
    """A stream pumped into a queue, so the reader can wait on it with a deadline.

    ``wait_for`` straight on the stream's ``__anext__`` would cancel the
    generator on the first quiet minute, and a quiet minute is not a dead
    stream. The pump keeps reading while the reader asks the server what
    the quiet means.
    """

    def __init__(self, stream: AsyncIterator[Any]) -> None:
        self.queue: "asyncio.Queue[Tuple[str, Any]]" = asyncio.Queue()
        self.task = asyncio.create_task(self._pump(stream))

    async def _pump(self, stream: AsyncIterator[Any]) -> None:
        try:
            async for part in stream:
                await self.queue.put(("part", part))
            await self.queue.put(("closed", None))
        except asyncio.CancelledError:
            raise
        except Exception as error:
            await self.queue.put(("failed", error))
        finally:
            aclose = getattr(stream, "aclose", None)
            if aclose is not None:
                with suppress(Exception):
                    await aclose()

    async def next(self, timeout: float) -> Tuple[str, Any]:
        try:
            return await asyncio.wait_for(self.queue.get(), timeout)
        except TimeoutError:
            return ("silent", None)

    async def close(self) -> None:
        if not self.task.done():
            self.task.cancel()
        with suppress(BaseException):
            await self.task


def _namespace(event: str) -> Tuple[str, Tuple[str, ...]]:
    """``updates|parent:1|child:2`` → ``("updates", ("parent:1", "child:2"))``."""
    head, _, rest = event.partition("|")
    return head, tuple(part for part in rest.split("|") if part) if rest else ()


async def _read(
    graph: AgentGraph,
    rs: _RunState,
    reader: _Reader,
    renderer: Renderer,
    thresholds: Thresholds,
) -> str:
    """Read until the run ends or the reading stops. ``end``, ``closed``, ``failed`` or ``silent``."""
    session = _session()
    while True:
        kind, item = await reader.next(thresholds.stream_silence)
        if kind == "silent":
            return "silent"
        if kind == "closed":
            return "closed"
        if kind == "failed":
            if rs.run_id is None and is_conflict(item):
                raise AgentBusyError(
                    f"the server refused a second run of {graph.name!r} in "
                    f"thread {rs.thread_id}"
                ) from item
            if rs.run_id is None:
                raise item
            logger.warning(
                "Stream of run %s (%s) broke: %s", rs.run_id, graph.name, item
            )
            return "failed"

        part = item
        rs.last_frame_at = time.time()
        event, namespace = _namespace(str(getattr(part, "event", "") or ""))
        data = getattr(part, "data", None)
        part_id = getattr(part, "id", None)
        if part_id:
            rs.cursor = str(part_id)
            if rs.run_id:
                session.agent_runs.update(graph.name, rs.run_id, cursor=rs.cursor)
        if event == "metadata":
            if isinstance(data, Mapping) and data.get("run_id"):
                _on_created(graph, rs, session, data)
            if rs.status == "pending":
                rs.status = "running"
            entry = session.agent_runs.entry(graph.name, rs.run_id or "")
            if entry is not None and entry.status == "pending" and not entry.finalized:
                # A status move is what the record is written on: a resume
                # must know this run was going, and from which cursor.
                entry.status = "running"
                entry.cursor = rs.cursor
                persist.patch_agent_runs(session)
        elif event == "updates":
            if _apply_feed(graph, rs, session):
                persist.patch_agent_runs(session)
            await renderer.updates(namespace, data)
        elif event == "custom":
            await renderer.custom(data)
        elif event == "error":
            rs.error = _error_text(data)
        elif event == "gap":
            # Events may be missing: what the turn said is in the state.
            logger.info("Stream of run %s has a gap: %r", rs.run_id, data)
            await renderer.reconcile(await _state(graph, rs.server_thread))
        elif event == "end":
            status = (
                str((data or {}).get("status") or "")
                if isinstance(data, Mapping)
                else ""
            )
            rs.status = status or "success"
            if (
                rs.status == "success"
                and not rs.carried
                and _apply_feed(graph, rs, session)
            ):
                persist.patch_agent_runs(session)
            return "end"


def _error_text(data: Any) -> str:
    if isinstance(data, Mapping):
        message = data.get("message") or data.get("error")
        return str(message) if message else str(dict(data))
    return str(data)


async def drive(
    graph: AgentGraph, rs: _RunState, stream: AsyncIterator[Any]
) -> AgentRun:
    """Read a run to its end, recover it on the way, finish it. The session's task.

    Cancelled -- Stop, or the session going away -- it stops *reading*,
    leaves the cursor in ``__agent_runs`` and lets the run go on. Stop's
    cancellation on the server is ``on_stop``'s, not this task's.
    """
    session = _session()
    thresholds = _thresholds(graph)
    renderer = Renderer(graph, rs.thread_id)
    reader = _Reader(stream)
    if rs.run_id:
        session.agent_runs.reading.add(rs.run_id)
    try:
        while True:
            outcome = await _read(graph, rs, reader, renderer, thresholds)
            if outcome == "end":
                await reader.close()
                if rs.status == "interrupted" and rs.cancel_reason is None:
                    rs.cancel_reason = await _cancel_reason(graph, rs)
                nxt = await _after_end(graph, rs, renderer)
                if nxt is None:
                    return _snapshot(
                        graph, rs, interrupts=list(renderer.interrupts.values())
                    )
                rs, stream = nxt
                renderer = Renderer(graph, rs.thread_id)
                reader = _Reader(stream)
                continue

            verdict, run = await _observe(graph, rs, thresholds)
            if verdict is None:
                # The server would not say. Rejoin: the cheapest question
                # that also answers it.
                await reader.close()
                reader = _Reader(_join_stream(graph, rs))
                continue
            if outcome == "silent" and verdict.state in ("alive", "slow"):
                # Quiet, but the run is working (a long model turn, a drain
                # being picked up): keep reading the same stream.
                continue
            await reader.close()
            if verdict.state in ("done", "stopped", "failed"):
                # It ended and the end was never read: what the turn said is
                # in the state. ``_after_end`` decides the rest -- a retry of
                # a failure included -- as if the end had come on the stream.
                rs.status = str(run.get("status") or rs.status)
                rs.cancel_reason = run.get("cancel_reason") or rs.cancel_reason
                state = await _state_raw(graph, rs.server_thread)
                values = (state or {}).get("values")
                await renderer.reconcile(
                    dict(values) if isinstance(values, Mapping) else None
                )
                for interrupt in interrupts_of_state(state):
                    renderer.interrupts.setdefault(interrupt.id, interrupt)
                nxt = await _after_end(graph, rs, renderer)
                if nxt is None:
                    return _snapshot(
                        graph, rs, interrupts=list(renderer.interrupts.values())
                    )
                rs, stream = nxt
                renderer = Renderer(graph, rs.thread_id)
                reader = _Reader(stream)
                continue
            if verdict.action == "retry":
                # Silent: running by its status, doing nothing by its clocks.
                if await _may_retry(graph, rs, auto=True):
                    rs, stream = await _retry_stream(graph, rs)
                    renderer = Renderer(graph, rs.thread_id)
                    reader = _Reader(stream)
                    continue
                # Out of retries: the server (or its webhook) has the last
                # word; we stop watching.
                logger.warning(
                    "Run %s of %s is silent and may not be retried; left to its webhook",
                    rs.run_id,
                    graph.name,
                )
                return _snapshot(graph, rs)
            if verdict.action == "give_up":
                logger.warning(
                    "Run %s of %s is stuck in the queue (%ss); left to its webhook",
                    rs.run_id,
                    graph.name,
                    verdict.quiet,
                )
                return _snapshot(graph, rs)
            # Alive after a drop, or the stream lost: rejoin from the cursor.
            reader = _Reader(_join_stream(graph, rs))
    except asyncio.CancelledError:
        await asyncio.shield(reader.close())
        if rs.run_id:
            # In memory now; on the thread with the session's next patch,
            # which the release that is probably cancelling us always makes.
            session.agent_runs.update(graph.name, rs.run_id, cursor=rs.cursor)
        if not rs.created.done():
            rs.created.cancel()
        raise
    except BaseException as error:
        await reader.close()
        if not rs.created.done():
            rs.created.set_exception(error)
        raise
    finally:
        if rs.run_id:
            session.agent_runs.reading.discard(rs.run_id)


def _join_stream(graph: AgentGraph, rs: _RunState) -> AsyncIterator[Any]:
    """Rejoin the run from the cursor. Events after it are replayed, then live ones."""
    assert rs.server_thread is not None
    assert rs.run_id is not None
    return graph.client().runs.join_stream(
        rs.server_thread,
        rs.run_id,
        stream_mode=cast(Any, list(graph.stream_modes)),
        last_event_id=rs.cursor or "-",
    )


async def _observe(
    graph: AgentGraph, rs: _RunState, thresholds: Thresholds
) -> Tuple[Optional[Liveness], Dict[str, Any]]:
    if rs.server_thread is None or rs.run_id is None:
        return None, {}
    client = graph.client()
    server_thread, run_id = rs.server_thread, rs.run_id
    try:
        run = dict(
            await with_retry(
                lambda: client.runs.get(server_thread, run_id),
                operation=f"runs.get({run_id})",
            )
            or {}
        )
        history = await with_retry(
            lambda: client.threads.get_history(server_thread, limit=1),
            operation=f"threads.get_history({server_thread})",
        )
    except Exception as error:
        logger.warning("Could not ask about run %s: %s", run_id, error)
        return None, {}
    head = history[0] if history else None
    verdict = assess(
        str(run.get("status") or ""),
        now=time.time(),
        thresholds=thresholds,
        last_frame_at=rs.last_frame_at,
        last_checkpoint_at=epoch(head.get("created_at"))
        if isinstance(head, Mapping)
        else None,
        run_updated_at=epoch(run.get("updated_at")),
    )
    logger.info("Run %s of %s judged %s", run_id, graph.name, verdict)
    return verdict, run


async def _cancel_reason(graph: AgentGraph, rs: _RunState) -> Optional[str]:
    entry = _session().agent_runs.entry(graph.name, rs.run_id or "")
    if entry is not None and entry.superseded:
        return entry.cancel_reason or "taken"
    if rs.server_thread is None or rs.run_id is None:
        return None
    client = graph.client()
    server_thread, run_id = rs.server_thread, rs.run_id
    try:
        run = await with_retry(
            lambda: client.runs.get(server_thread, run_id),
            operation=f"runs.get({run_id})",
        )
    except Exception:
        return None
    reason = (run or {}).get("cancel_reason")
    return str(reason) if reason else None


async def _state_raw(
    graph: AgentGraph, server_thread: Optional[str]
) -> Optional[Dict[str, Any]]:
    if server_thread is None:
        return None
    client = graph.client()
    try:
        state = await with_retry(
            lambda: client.threads.get_state(server_thread),
            operation=f"threads.get_state({server_thread})",
        )
    except Exception as error:
        if not is_not_found(error):
            logger.warning("Could not read the state of %s: %s", server_thread, error)
        return None
    return dict(state) if isinstance(state, Mapping) else None


async def _state(
    graph: AgentGraph, server_thread: Optional[str]
) -> Optional[Dict[str, Any]]:
    state = await _state_raw(graph, server_thread)
    values = (state or {}).get("values")
    return dict(values) if isinstance(values, Mapping) else None


# --------------------------------------------------------- endings and turns


def _superseded_reason(reason: Optional[str]) -> bool:
    return bool(reason) and str(reason).startswith("taken")


async def _after_end(
    graph: AgentGraph, rs: _RunState, renderer: Renderer
) -> Optional[Tuple[_RunState, AsyncIterator[Any]]]:
    """The run ended. Finish it -- or, if it waits on a person, ask and go on."""
    if rs.status == "success" and renderer.interrupts:
        rs.status = "waiting"
        return await _waiting(graph, rs, list(renderer.interrupts.values()))
    if rs.status == "interrupted" and _superseded_reason(rs.cancel_reason):
        _mark_superseded(graph, rs.run_id or "", rs.cancel_reason)
        return None
    if rs.status in ("error", "timeout") and await _may_retry(graph, rs, auto=True):
        try:
            return await _retry_stream(graph, rs)
        except AgentRetryRefused as refused:
            logger.info("Run %s not retried: %s", rs.run_id, refused.reason)
    await finalize(
        graph,
        _snapshot(graph, rs, stopped=rs.status == "interrupted"),
    )
    return None


async def _waiting(
    graph: AgentGraph, rs: _RunState, interrupts: List[AgentInterrupt]
) -> Optional[Tuple[_RunState, AsyncIterator[Any]]]:
    """Ask the application for the answer; resume the thread with it, or leave it waiting."""
    session = _session()
    if rs.run_id:
        session.agent_runs.update(graph.name, rs.run_id, status="waiting")
        persist.patch_agent_runs(session)
    if graph._on_interrupt is None:
        return None
    answer = await graph._on_interrupt(interrupts)
    if answer is None:
        return None
    return await _resume_stream(graph, rs, interrupts, answer)


def _resume_value(interrupts: List[AgentInterrupt], answer: Any) -> Any:
    """``Command(resume=...)`` for these interrupts: by id, as LangGraph matches them."""
    named = [i for i in interrupts if i.id != "-"]
    if not named:
        return answer
    if len(named) == 1:
        return {named[0].id: answer}
    if not isinstance(answer, Mapping) or set(answer) != {i.id for i in named}:
        raise ValueError(
            "several interrupts are waiting; answer with {interrupt.id: value} "
            "for each of them"
        )
    return dict(answer)


async def _resume_stream(
    graph: AgentGraph, rs: _RunState, interrupts: List[AgentInterrupt], answer: Any
) -> Tuple[_RunState, AsyncIterator[Any]]:
    command = {"resume": _resume_value(interrupts, answer)}
    nxt = _RunState(
        thread_id=rs.thread_id,
        server_thread=graph.thread.server_thread(rs.thread_id),
        origin=rs.origin or rs.run_id,
        retries=rs.retries,
    )
    _carry(rs, nxt, graph)
    stream = await _new_stream(graph, nxt, command=command, strategy="reject")
    # The waiting run's turn goes on in its successor: it ends nothing.
    if rs.run_id:
        _mark_superseded(graph, rs.run_id, "resumed", status="success")
    return nxt, stream


async def _may_retry(graph: AgentGraph, rs: _RunState, *, auto: bool) -> bool:
    limit = graph.auto_retries if auto else graph.max_retries
    if rs.retries >= min(limit, graph.max_retries) or rs.server_thread is None:
        return False
    if graph.thread.kind == "stateless":
        return False
    if graph._on_retry is not None:
        verdict = await graph._on_retry(_snapshot(graph, rs))
        if verdict is False or isinstance(verdict, str):
            logger.info("Retry of %s refused by @on_retry: %r", rs.run_id, verdict)
            return False
    return True


async def _retry_stream(
    graph: AgentGraph, rs: _RunState
) -> Tuple[_RunState, AsyncIterator[Any]]:
    """Retry from the last checkpoint: same chain, one more retry, ``input=None``.

    ``input=None`` on a thread with a checkpoint continues it: tasks that
    finished in the interrupted superstep are not run again, the unfinished
    one is. A thread with no checkpoint has nothing to continue -- refused
    before anything is created.
    """
    assert rs.server_thread is not None
    client = graph.client()
    server_thread = rs.server_thread
    history = await with_retry(
        lambda: client.threads.get_history(server_thread, limit=1),
        operation=f"threads.get_history({server_thread})",
    )
    if not history:
        raise AgentRetryRefused("nothing_to_resume")
    strategy = "reject"
    if rs.status in ("pending", "running") and rs.run_id:
        await _supersede(graph, rs.run_id)
        strategy = "enqueue"
    elif rs.run_id:
        _mark_superseded(graph, rs.run_id, "retried", status=rs.status)
    nxt = _RunState(
        thread_id=rs.thread_id,
        server_thread=rs.server_thread,
        origin=rs.origin or rs.run_id,
        retries=rs.retries + 1,
    )
    _carry(rs, nxt, graph)
    logger.info(
        "Retrying run %s of %s from its checkpoint (retry %d)",
        rs.run_id,
        graph.name,
        nxt.retries,
    )
    stream = await _new_stream(graph, nxt, strategy=strategy)
    return nxt, stream


async def _supersede(graph: AgentGraph, run_id: str) -> None:
    """Cancel a run to make room for its successor, which reports the turn.

    Closed in the record before the cancel is sent: from here on the run is
    nobody's to finish -- not its own reader's when the ``interrupted`` end
    arrives, not the webhook's, not a resume's -- and it no longer counts as
    running for the next message's ``multitask`` check.
    """
    session = _session()
    server_thread = session.agent_runs.run_thread(graph.name, run_id)
    _mark_superseded(graph, run_id, "taken")
    if server_thread is not None:
        await cancel_run(graph.client(), server_thread, run_id, taken=True)


def _mark_superseded(
    graph: AgentGraph,
    run_id: str,
    reason: Optional[str],
    *,
    status: str = "interrupted",
) -> None:
    """Close a run its successor reports: finalized, no ``@on_end`` of its own."""
    session = _session()
    ledger = session.agent_runs
    if ledger.claim_final(graph.name, run_id):
        ledger.update(
            graph.name,
            run_id,
            superseded=True,
            status=status,
            cancel_reason=reason,
            ended_at=time.time(),
        )
        persist.patch_agent_runs(session)


async def finalize(graph: AgentGraph, run: AgentRun) -> bool:
    """Call ``@on_end`` for ``run`` if nobody has. ``True`` if this call did.

    Runs with the thread's session bound -- live or detached -- and that
    session's record decides: claimed synchronously, so two roads arriving
    together in one process cannot both get past it. A handler that raises
    gives the claim back, so the next road (a webhook retried by the
    server, the next resume) gets to try again.
    """
    from chainlit.host import ThreadScope

    session = _session()
    ledger = session.agent_runs
    if not ledger.claim_final(graph.name, run.run_id):
        return False
    status = run.status if run.status in TERMINAL else "error"
    ledger.update(
        graph.name,
        run.run_id,
        status=status,
        cancel_reason=run.cancel_reason,
        ended_at=time.time(),
    )
    persist.patch_agent_runs(session)
    if graph._on_end is None:
        return True
    scope = ThreadScope(
        thread_id=run.thread_id,
        live=_is_live(session),
        user_identifier=_identifier(session),
    )
    try:
        await graph._on_end(run, scope)
    except BaseException:
        ledger.release_final(graph.name, run.run_id)
        persist.patch_agent_runs(session)
        raise
    return True


# ------------------------------------------------------------ the app's calls


def _latest_waiting(graph: AgentGraph) -> Optional[Tuple[str, RunEntry]]:
    for run_id, entry in reversed(_session().agent_runs.ordered(graph.name)):
        if entry.status == "waiting" and not entry.finalized:
            return run_id, entry
    return None


async def resume(graph: AgentGraph, value: Any) -> AgentRun:
    session = _session()
    waiting = _latest_waiting(graph)
    if waiting is None:
        raise LookupError(f"nothing of {graph.name!r} is waiting in this thread")
    run_id, entry = waiting
    thread_id = session.thread_id or ""
    rs = _RunState(
        thread_id=thread_id,
        server_thread=session.agent_runs.run_thread(graph.name, run_id),
        run_id=run_id,
        origin=entry.origin,
        retries=entry.retries,
    )
    _pending(rs, entry)
    interrupts = interrupts_of_state(await _state_raw(graph, rs.server_thread))
    if not interrupts:
        raise LookupError(f"the server thread of {graph.name!r} waits on nothing")
    nxt, stream = await _resume_stream(graph, rs, interrupts, value)
    return await _launch(graph, nxt, stream)


async def retry(graph: AgentGraph, run_id: Optional[str]) -> AgentRun:
    session = _session()
    ledger = session.agent_runs
    if run_id is None:
        latest = ledger.latest(graph.name)
        if latest is None:
            raise AgentRetryRefused("no_run")
        run_id, entry = latest
    else:
        found = ledger.entry(graph.name, run_id)
        if found is None:
            raise AgentRetryRefused("no_run")
        entry = found
    rs = _RunState(
        thread_id=session.thread_id or "",
        server_thread=ledger.run_thread(graph.name, run_id),
        run_id=run_id,
        origin=entry.origin,
        retries=entry.retries,
    )
    _pending(rs, entry)
    rs.status = entry.status
    if rs.retries >= graph.max_retries:
        raise AgentRetryRefused("ceiling")
    if not await _may_retry(graph, rs, auto=False):
        raise AgentRetryRefused("vetoed")
    nxt, stream = await _retry_stream(graph, rs)
    return await _launch(graph, nxt, stream)


async def join(graph: AgentGraph) -> Optional[AgentRun]:
    session = _session()
    active = session.agent_runs.active(graph.name)
    if not active:
        return None
    run_id, entry = active[-1]
    rs = _RunState(
        thread_id=session.thread_id or "",
        server_thread=session.agent_runs.run_thread(graph.name, run_id),
        run_id=run_id,
        origin=entry.origin,
        retries=entry.retries,
        cursor=entry.cursor,
    )
    _pending(rs, entry)
    rs.status = "running"
    rs.created.set_result(run_id)
    return await _launch(graph, rs, _join_stream(graph, rs))


async def stop_graph(graph: AgentGraph) -> None:
    session = _session()
    for run_id, entry in session.agent_runs.active(graph.name):
        await _stop_run(graph, session, run_id, entry)


async def _stop_run(
    graph: AgentGraph, session: "Session", run_id: str, entry: RunEntry
) -> None:
    server_thread = session.agent_runs.run_thread(graph.name, run_id)
    if server_thread is not None:
        try:
            await cancel_run(graph.client(), server_thread, run_id)
        except Exception as error:
            logger.warning("Stop could not cancel run %s: %s", run_id, error)
    await finalize(
        graph,
        AgentRun(
            graph=graph.name,
            thread_id=session.thread_id or "",
            server_thread=server_thread,
            run_id=run_id,
            status="interrupted",
            origin=entry.origin,
            retries=entry.retries,
            cancel_reason="stop",
            stopped=True,
        ),
    )


async def state_values(
    graph: AgentGraph, thread_id: Optional[str]
) -> Optional[Dict[str, Any]]:
    tid = thread_id or _session().thread_id or ""
    return await _state(graph, graph.thread.server_thread(tid))


# ---------------------------------------------------------- runner's hooks


async def on_stop(session: "Session") -> None:
    """Stop pressed: cancel every run this thread has going, and finish each as stopped.

    The reading tasks are already cancelled by the runner; that only stops
    the reading. This is what stops the runs.
    """
    for name, graph in list(graphs().items()):
        for run_id, entry in session.agent_runs.active(name):
            try:
                await _stop_run(graph, session, run_id, entry)
            except Exception:
                logger.exception("Stopping run %s of %s failed", run_id, name)


async def on_resume(session: "Session") -> List[FollowUp]:
    """A cold resume, before ``on_chat_resume``: settle what the thread's runs left.

    Every run nobody finalized is looked up on the server, each under the
    ``resume_timeout``, so a server that is down costs the resume seconds,
    not the thread:

    - ended: drawn from its state and finished here, in the session;
    - ended on an interrupt: the question is asked again -- after
      ``on_chat_resume``, as a follow-up;
    - still going: rejoined from its cursor -- a follow-up too.

    Returns the follow-ups for the runner to launch.
    """
    follow: List[FollowUp] = []
    ledger = session.agent_runs
    for name, run_id, entry in list(ledger.unfinished()):
        graph = graphs().get(name)
        server_thread = ledger.run_thread(name, run_id)
        if graph is None or server_thread is None:
            continue
        try:
            follow.extend(await _settle(graph, session, server_thread, run_id, entry))
        except Exception:
            logger.exception("Settling run %s of %s on resume failed", run_id, name)
    return follow


async def _settle(
    graph: AgentGraph,
    session: "Session",
    server_thread: str,
    run_id: str,
    entry: RunEntry,
) -> List[FollowUp]:
    timeout = graph.settings().resume_timeout
    client = graph.client()
    try:
        run = await asyncio.wait_for(client.runs.get(server_thread, run_id), timeout)
    except Exception as error:
        if is_not_found(error):
            # The server forgot the run (its TTL, a fresh deployment). What
            # it did is unknowable; saying so beats a spinner forever.
            await finalize(
                graph,
                AgentRun(
                    graph=graph.name,
                    thread_id=session.thread_id or "",
                    server_thread=server_thread,
                    run_id=run_id,
                    status="error",
                    origin=entry.origin,
                    retries=entry.retries,
                    error="the Agent Server no longer has this run",
                ),
            )
            return []
        logger.warning(
            "Resume could not reach the Agent Server for %s: %s", run_id, error
        )
        return []
    row: Dict[str, Any] = dict(run or {})
    status = str(row.get("status") or "")
    rs = _RunState(
        thread_id=session.thread_id or "",
        server_thread=server_thread,
        run_id=run_id,
        origin=entry.origin,
        retries=entry.retries,
        cursor=entry.cursor,
    )
    _pending(rs, entry)
    rs.created.set_result(run_id)
    rs.status = status
    rs.cancel_reason = row.get("cancel_reason")

    if status in ("pending", "running"):

        async def rejoin() -> AgentRun:
            return await drive(graph, rs, _join_stream(graph, rs))

        return [(graph, rejoin)]

    if status == "interrupted" and (
        entry.superseded or _superseded_reason(rs.cancel_reason)
    ):
        _mark_superseded(graph, run_id, rs.cancel_reason)
        return []

    renderer = Renderer(graph, rs.thread_id)
    state = (
        await asyncio.wait_for(_state_raw(graph, server_thread), timeout)
        if status == "success"
        else None
    )
    latest = session.agent_runs.latest(graph.name)
    interrupts = (
        interrupts_of_state(state) if latest is not None and latest[0] == run_id else []
    )
    # It ran: its input is in its history.
    if status == "success" and _apply_feed(graph, rs, session):
        persist.patch_agent_runs(session)
    if interrupts:
        session.agent_runs.update(graph.name, run_id, status="waiting")
        persist.patch_agent_runs(session)
        if graph._on_interrupt is None:
            return []

        async def ask() -> Optional[AgentRun]:
            nxt = await _waiting(graph, rs, interrupts)
            if nxt is None:
                return None
            return await drive(graph, *nxt)

        return [(graph, ask)]
    if state is not None:
        values = state.get("values")
        await renderer.reconcile(values if isinstance(values, Mapping) else None)
    await finalize(graph, _snapshot(graph, rs, stopped=status == "interrupted"))
    return []


async def finish_from_webhook(
    runner: "ApplicationRunner", payload: Mapping[str, Any]
) -> str:
    """A run ended and the server says so. Finish it in its thread, once.

    Returns what happened, for the response and the log: ``finalized``,
    ``duplicate`` (somebody finished it already), ``waiting`` (it ended on
    an interrupt -- nobody to ask here), ``superseded``, ``read`` (it failed
    under a live reader, who retries or finishes it), ``ignored`` (not a run
    this application started, or a graph it no longer declares).
    """
    metadata = payload.get("metadata")
    metadata = metadata if isinstance(metadata, Mapping) else {}
    thread_id = str(metadata.get("chainlit_thread_id") or "")
    graph = graphs().get(str(metadata.get("chainlit_graph") or ""))
    run_id = str(payload.get("run_id") or "")
    if not thread_id or graph is None or not run_id:
        return "ignored"
    status = str(payload.get("status") or "")
    if status not in TERMINAL:
        return "ignored"
    try:
        retries = int(metadata.get("chainlit_retry") or 0)
    except TypeError, ValueError:
        retries = 0
    values = payload.get("values")
    run = AgentRun(
        graph=graph.name,
        thread_id=thread_id,
        server_thread=str(payload.get("thread_id") or "") or None,
        run_id=run_id,
        status=status,
        origin=str(metadata.get("chainlit_origin") or "") or None,
        retries=retries,
        cancel_reason=payload.get("cancel_reason"),
        error=_error_text(payload["error"]) if payload.get("error") else None,
        values=dict(values) if isinstance(values, Mapping) else None,
    )
    turn = str(metadata.get("chainlit_turn") or "") or None
    async with runner.in_thread(thread_id, turn=turn):
        session = _session()
        ledger = session.agent_runs
        entry = ledger.entry(graph.name, run_id)
        if entry is not None and entry.finalized:
            return "duplicate"
        if status in ("error", "timeout") and run_id in ledger.reading:
            # Reported as failed here, the run's retry would work for nobody:
            # the application has closed what the retry goes on with. Should
            # the reader go before it decides, a cold resume finishes the run.
            return "read"
        if status == "interrupted" and (
            (entry is not None and entry.superseded)
            or _superseded_reason(run.cancel_reason)
        ):
            _mark_superseded(graph, run_id, run.cancel_reason)
            return "superseded"
        if status == "success":
            latest = ledger.latest(graph.name)
            if latest is None or latest[0] == run_id:
                interrupts = interrupts_of_state(
                    await _state_raw(graph, run.server_thread)
                )
                if interrupts:
                    if entry is None:
                        ledger.record(
                            graph.name,
                            run_id,
                            server_thread=graph.thread.server_thread(thread_id),
                            keep=graph.settings().runs_kept,
                            origin=run.origin,
                            retries=run.retries,
                        )
                    ledger.update(graph.name, run_id, status="waiting")
                    persist.patch_agent_runs(session)
                    return "waiting"
        await Renderer(graph, thread_id).reconcile(run.values)
        # A failed run is finished, not retried, here: the retry belongs to
        # a reader that can show it, and there is none on this road.
        run.stopped = status == "interrupted"
        done = await finalize(graph, run)
        return "finalized" if done else "duplicate"
