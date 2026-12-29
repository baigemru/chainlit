"""``__agent_runs``: what a thread remembers about the runs it started on the Agent Server.

The model behind ``chainlit.agent_server``, kept beside the session's other
engine state (the panel, the composer, the artifacts) because it lives the
same life: held on the session, written into the thread's metadata under a
key the application never sees, rebuilt by a cold resume before
``on_chat_resume`` runs. Nothing here talks to the server -- it is the record
the code that does reads and writes.

One writer per thread, by construction. The record is one top-level metadata
key, and a metadata patch replaces a top-level key whole
(``statements._merged_metadata``), so two writers holding two copies would
take turns erasing each other: a stream reader saving its cursor over a
webhook's "finalized", and the result posted twice. So every write goes
through a session -- the live one when somebody is in the thread, the
detached one ``cl.host.in_thread`` builds when nobody is -- and the runner
never lets the two exist at once for one thread.

What is deliberately *not* here: anything the server already knows. The
status is the last one this process saw, a hint for recovery, never the
truth; the truth is ``runs.get``.

Shape (JSON, in thread metadata)::

    {graph: {"serverThread": "...", "runs": {run_id: {...RunEntry...}},
             "feed": {...FeedCursor...}, "clicks": [{...FeedClick...}]}
"""

from __future__ import annotations

import hashlib
import time
from typing import (
    Any,
    Dict,
    Iterator,
    List,
    Literal,
    Mapping,
    Optional,
    Set,
    Tuple,
)

import msgspec

from chainlit.logger import logger

__all__ = [
    "ACTIVE_STATUSES",
    "AGENT_RUNS_META_KEY",
    "AgentRunsState",
    "FeedClick",
    "FeedCursor",
    "GraphRuns",
    "RunEntry",
    "RunStatus",
    "agent_runs_from_meta",
    "agent_runs_meta",
    "click_key",
]

AGENT_RUNS_META_KEY = "__agent_runs"
"""The thread metadata key the record is stored under.

Dunder-prefixed and one of ``persist.ENGINE_METADATA_KEYS``, like
``__sidebar``: ``split_engine_metadata`` keeps it out of ``user_session``,
and the share route keeps it off a public thread.
"""

RunStatus = Literal[
    "pending",
    "running",
    # The run ended on a graph interrupt: it is the *thread* that waits, for
    # a ``Command(resume=...)``.
    "waiting",
    "success",
    "error",
    "timeout",
    "interrupted",
]

#: Statuses of a run somebody may still have to finish: rejoin, resume or finalize.
ACTIVE_STATUSES: Tuple[str, ...] = ("pending", "running", "waiting")


class RunEntry(msgspec.Struct, rename="camel", omit_defaults=True):
    """One run, as this thread last saw it."""

    status: RunStatus = "pending"
    #: The last SSE event id read, for ``join_stream(last_event_id=...)``.
    #: Saved on status moves and when the session ends, not on every frame:
    #: replaying from an older cursor draws nothing twice (every drawing is
    #: keyed by an id the stream carries).
    cursor: Optional[str] = None
    started_at: float = 0.0
    #: The first run of the chain a retry belongs to; ``None`` on a first run.
    origin: Optional[str] = None
    retries: int = 0
    #: ``@on_end`` has been called for this run. The dedup of the three roads
    #: that can finish a run: its own stream, the webhook, a cold resume.
    finalized: bool = False
    #: Cancelled to make room for a steer or a retry: its successor answers.
    superseded: bool = False
    cancel_reason: Optional[str] = None
    #: The run's own server thread, for a stateless graph: the server makes
    #: one per run and deletes it with the run. ``None`` for every other
    #: graph, whose runs share ``GraphRuns.server_thread``.
    server_thread: Optional[str] = None
    #: The turn the run answers -- the ``on_message`` step open when it was
    #: started -- and the user's message that turn hangs under. ``None`` for
    #: a run started by a click, a resume, a job. With ``ended_at`` they are
    #: what the feed journal (``agent_server.feed``) tells the lines the
    #: model saw from the lines it did not.
    turn: Optional[str] = None
    said: Optional[str] = None
    #: When the run was finalized or superseded, ``time.time()``.
    ended_at: Optional[float] = None
    #: What the run's input told, not applied yet: the cursor after it and
    #: the presses told per click id (``engine._apply_feed``). Kept here so a
    #: retry, a rejoin or a resume of this run applies it once the run has a
    #: checkpoint; cleared when applied.
    feed: Optional[FeedCursor] = None
    feed_clicks: Dict[str, int] = {}


#: Step-metadata key of a line drawn for a graph -- its reply, or what an
#: operation of its run drew; the value is the graph's name. The graph has
#: the line in its history already, so its feed journal never tells it.
AGENT_MARK = "agentGraph"

#: Step-metadata key of a line no feed journal tells: a placeholder the
#: application removes later, or a line a click it already holds says.
FEED_SKIP = "feedSkip"

#: Step-metadata key of when a message's text last changed (``utc_now()``),
#: written with the new text: a redraw is told where it now stands, in this
#: session and after a cold resume rebuilt the conversation from its rows.
FEED_CHANGED = "feedChangedAt"

#: Characters of a click's label kept: a button's label is short, and the
#: label of a ``callAction`` from a custom element may be free text.
CLICK_LABEL_MAX = 80


class FeedClick(msgspec.Struct, rename="camel", omit_defaults=True):
    """A button the person pressed, waiting to be told to the graph.

    ``id`` is the first press's own, minted when it happened: one button
    pressed twice is two things the person did, and the button's id
    (``action``) would make the second one the first. Later presses of the
    same button (``key``) held at once are counted on the first
    (``AgentRunsState.add_click``); ``told`` of them a run has been told
    already, and only the rest are told to the next one.
    """

    id: str
    name: str
    action: str = ""
    label: str = ""
    #: ``utc_now()`` of the first press not told yet: the feed's clock.
    at: str = ""
    for_id: Optional[str] = None
    count: int = 1
    told: int = 0
    #: ``utc_now()`` of the latest press.
    last: str = ""
    #: Digest of the payload's plain values (``click_key``): "check the
    #: seller" under three cards is three clicks, a set re-sent on every
    #: toggle is one.
    key: str = ""


def click_key(payload: Any) -> str:
    """What tells presses of one button apart: its payload's plain values.

    A button repeated under every card (``{"item_id": …}``) is pressed for
    a different card each time -- a different click. A list or an object in
    the payload is state sent along (the set after a toggle), not which
    button it was: left out, so the toggles of one mark stay one click.
    """
    if not isinstance(payload, Mapping):
        return ""
    plain = sorted(
        (str(name), repr(value))
        for name, value in payload.items()
        if isinstance(value, (str, int, float, bool)) or value is None
    )
    if not plain:
        return ""
    return hashlib.sha1(repr(plain).encode()).hexdigest()[:8]


class FeedCursor(msgspec.Struct, rename="camel", omit_defaults=True):
    """How far the graph's history has been told what the feed showed.

    ``at`` is the newest line accounted for; ``seen`` the ids accounted for
    in the window just before it (``feed.LAG``), so a line stamped a moment
    before the cursor but sent a moment after it is not lost.
    """

    at: Optional[str] = None
    seen: List[str] = []


class GraphRuns(msgspec.Struct, rename="camel", omit_defaults=True):
    """The runs of one graph in this thread, oldest first."""

    #: ``None`` for a stateless graph: there is no server thread to rejoin.
    server_thread: Optional[str] = None
    runs: Dict[str, RunEntry] = {}
    #: The feed journal's cursor for this graph; ``None`` until its first run.
    feed: Optional[FeedCursor] = None
    #: Clicks not yet told to this graph, oldest first, at most ``CLICKS_KEPT``.
    clicks: List[FeedClick] = []


#: Clicks a graph holds for its next run; older ones are dropped.
CLICKS_KEPT = 50


class AgentRunsState:
    """Every graph's runs in one thread. Mutated in place; written by the caller."""

    __slots__ = ("graphs", "reading")

    def __init__(self, graphs: Optional[Dict[str, GraphRuns]] = None) -> None:
        self.graphs: Dict[str, GraphRuns] = graphs if graphs is not None else {}
        #: Runs a task of this session is reading right now. In memory only:
        #: a reader does not outlive its process, a stored one would be a lie.
        self.reading: Set[str] = set()

    # ------------------------------------------------------------- reading

    def entry(self, graph: str, run_id: str) -> Optional[RunEntry]:
        runs = self.graphs.get(graph)
        return runs.runs.get(run_id) if runs is not None else None

    def server_thread(self, graph: str) -> Optional[str]:
        runs = self.graphs.get(graph)
        return runs.server_thread if runs is not None else None

    def run_thread(self, graph: str, run_id: str) -> Optional[str]:
        """The server thread ``run_id`` lives in: its own (stateless), else the graph's."""
        entry = self.entry(graph, run_id)
        if entry is not None and entry.server_thread:
            return entry.server_thread
        return self.server_thread(graph)

    def unfinished(self) -> Iterator[Tuple[str, str, RunEntry]]:
        """``(graph, run_id, entry)`` of every run nobody has finalized, oldest first."""
        for graph in self.graphs:
            for run_id, entry in self.ordered(graph):
                if not entry.finalized:
                    yield graph, run_id, entry

    def ordered(self, graph: str) -> List[Tuple[str, RunEntry]]:
        """The runs of ``graph``, oldest first.

        By ``started_at``, not by key order: the record comes back from a
        ``jsonb`` column, which keeps no key order at all.
        """
        runs = self.graphs.get(graph)
        if runs is None:
            return []
        return sorted(runs.runs.items(), key=lambda kv: kv[1].started_at)

    def latest(self, graph: str) -> Optional[Tuple[str, RunEntry]]:
        ordered = self.ordered(graph)
        return ordered[-1] if ordered else None

    def active(self, graph: str) -> List[Tuple[str, RunEntry]]:
        """Runs of ``graph`` still going on the server as far as this thread knows."""
        return [
            (run_id, entry)
            for run_id, entry in self.ordered(graph)
            if entry.status in ("pending", "running") and not entry.finalized
        ]

    def __bool__(self) -> bool:
        return any(runs.runs for runs in self.graphs.values())

    # ------------------------------------------------------------ changing

    def record(
        self,
        graph: str,
        run_id: str,
        *,
        server_thread: Optional[str],
        keep: int,
        origin: Optional[str] = None,
        retries: int = 0,
        now: Optional[float] = None,
        turn: Optional[str] = None,
        said: Optional[str] = None,
    ) -> RunEntry:
        """A run has started. The oldest runs past ``keep`` are forgotten.

        Forgetting is safe for a finished run and refused for an unfinished
        one: a run nobody finalized is the one a resume still has to finish,
        and dropping it to make room would lose a result. A thread with more
        than ``keep`` unfinished runs keeps them all and logs it.
        """
        runs = self.graphs.get(graph)
        if runs is None:
            runs = self.graphs[graph] = GraphRuns(server_thread=server_thread, runs={})
        elif server_thread is not None:
            runs.server_thread = server_thread
        entry = runs.runs.get(run_id)
        if entry is None:
            entry = runs.runs[run_id] = RunEntry(
                status="pending",
                started_at=time.time() if now is None else now,
                origin=origin,
                retries=retries,
                turn=turn,
                said=said,
            )
        self._prune(graph, keep)
        return entry

    def update(self, graph: str, run_id: str, **changes: Any) -> Optional[RunEntry]:
        """Change fields of a known run. An unknown one is ignored and ``None`` returned."""
        entry = self.entry(graph, run_id)
        if entry is None:
            return None
        for name, value in changes.items():
            setattr(entry, name, value)
        return entry

    def add_click(self, graph: str, click: FeedClick) -> None:
        """Hold a click for ``graph``'s next run.

        A press of a button already held (same name, label, message and
        ``key``) is not a new line: the held click counts it and keeps its
        id and place -- the first press's -- so fifty toggles of one mark are
        one line, not fifty that push the click that mattered out of
        ``CLICKS_KEPT``, and a run that was told the first press subtracts
        just what it was told (``engine._apply_feed``).
        """
        runs = self.graphs.setdefault(graph, GraphRuns(runs={}))
        same = (click.name, click.label, click.for_id, click.key)
        for index, held in enumerate(runs.clicks):
            if (held.name, held.label, held.for_id, held.key) == same:
                runs.clicks[index] = msgspec.structs.replace(
                    held,
                    count=held.count + click.count,
                    last=click.last or click.at or held.last,
                )
                return
        runs.clicks = [*runs.clicks, click][-CLICKS_KEPT:]

    def told_clicks(self, graph: str, told: Mapping[str, int]) -> None:
        """A run was told ``told[id]`` presses of these clicks: the rest stay held.

        A click pressed again after the run's input was made keeps the
        presses not told, placed at the latest press (``at``): told the
        next time under an id of their own. A late apply of a run told
        fewer presses than another moves nothing back.
        """
        runs = self.graphs.get(graph)
        if runs is None or not told:
            return
        kept: List[FeedClick] = []
        for held in runs.clicks:
            done = told.get(held.id)
            if done is None:
                kept.append(held)
            elif held.count > done:
                kept.append(
                    msgspec.structs.replace(
                        held, told=max(held.told, done), at=held.last or held.at
                    )
                )
        runs.clicks = kept

    def claim_final(self, graph: str, run_id: str) -> bool:
        """Mark the run finalized; ``True`` only for the caller that did it.

        Synchronous, so between the check and the mark there is no await for
        a second road to slip into: in one process, under one session, this
        *is* the lock.
        """
        entry = self.entry(graph, run_id)
        if entry is None:
            runs = self.graphs.setdefault(graph, GraphRuns(runs={}))
            entry = runs.runs[run_id] = RunEntry(status="pending")
        if entry.finalized:
            return False
        entry.finalized = True
        return True

    def release_final(self, graph: str, run_id: str) -> None:
        """Undo ``claim_final`` after an ``@on_end`` that failed, so a later road retries."""
        entry = self.entry(graph, run_id)
        if entry is not None:
            entry.finalized = False

    def _prune(self, graph: str, keep: int) -> None:
        runs = self.graphs[graph].runs
        excess = len(runs) - max(keep, 1)
        if excess <= 0:
            return
        for run_id in [
            run_id for run_id, entry in self.ordered(graph) if entry.finalized
        ][:excess]:
            del runs[run_id]
        if len(runs) > max(keep, 1):
            logger.warning(
                "Thread keeps %d unfinished runs of graph %s, more than %d",
                len(runs),
                graph,
                keep,
            )


def agent_runs_from_meta(value: Any) -> AgentRunsState:
    """The record as stored; anything unreadable is an empty record, logged.

    A thread whose record cannot be read loses its recovery hints, not its
    conversation: the resume goes on, and a run that was still going is
    finalized by its webhook instead.
    """
    if not value:
        return AgentRunsState()
    try:
        graphs = msgspec.convert(value, Dict[str, GraphRuns])
    except msgspec.ValidationError as error:
        logger.warning("Unreadable %s, ignored: %s", AGENT_RUNS_META_KEY, error)
        return AgentRunsState()
    return AgentRunsState(graphs)


def agent_runs_meta(state: AgentRunsState) -> Optional[Mapping[str, Any]]:
    """The record as stored; ``None`` (which deletes the key) when there is nothing."""
    kept = {
        graph: runs
        for graph, runs in state.graphs.items()
        if runs.runs or runs.clicks or runs.feed is not None
    }
    if not kept:
        return None
    return msgspec.to_builtins(kept)
