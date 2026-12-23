"""The feed journal: what the person saw and did that the graph's history lacks.

A graph's history holds what went through it: the input of its runs, its
own replies, the answers of the tools it called. A conversation shows more.
The application draws lines of its own -- a search a button started, a
result, a refusal, a hint -- and the person presses buttons. None of that
reaches the model, and a model that does not know the search came back empty
three times asks the person what they already answered.

So every run that carries ``messages`` in its input carries the journal in
front of them: each conversation line the graph did not see, and each
click, since the previous run, in the order they happened.

- A line of the application's is an ``ai`` message named ``app``, with the
  labels of the buttons under it.
- A message of the person's that started no run is a ``human`` message.
- A click is a ``human`` message named ``click`` saying which button was
  pressed: done already, not a request -- what came of it is in the lines
  after it. The graph is expected to read the two names apart.

What the graph saw, and is therefore left out: the user's message a run
was started with (``RunEntry.said``), every line drawn in the turn of one
of its runs while the run went (``turn``, ``started_at``..``ended_at``) --
its replies and what its tools drew -- and every reply the engine drew for
it anywhere (``AGENT_MARK``). Steps that are not conversation lines (tool
steps, turns) are machinery and are never told, and neither is an
artifact's card: the graph reads its artifacts from the source, and the
card's plain text (``A1 · … — 20 cards, ¥…``) is a rendering for readers
that have no tree. A line marked ``FEED_SKIP`` and a line with nothing to
read are not told either.

Ids are ``feed:<step id>@<version>`` and ``click:<press id>`` (presses
of it after a run was told it: ``+<told>``), the version
being the text's: the server's ``add_messages`` replaces a message with the
same id, so telling a line twice -- a run created again after a failure, a
cursor lost with a crash -- is telling it once, while a line redrawn with
new text is a new line, told where it now stands (``changed_at``, kept
in the step's metadata as ``FEED_CHANGED``), not
swapped into its old place. The cursor (``GraphRuns.feed``) keeps the next
run from telling it again at all. At most ``FeedLabels.max_lines`` are told
to one run, the newest, under one line counting the rest.

A thread that ran this graph before it had a cursor is not caught up: its
cursor starts at the first run that has one.
"""

from __future__ import annotations

import dataclasses
import hashlib
from datetime import UTC, datetime
from typing import (
    TYPE_CHECKING,
    Any,
    Dict,
    Iterable,
    List,
    Literal,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

import msgspec

from chainlit.protocol.payloads import ImageElement
from chainlit.ws.agent_runs import (
    AGENT_MARK,
    FEED_CHANGED,
    FEED_SKIP,
    FeedClick,
    FeedCursor,
    RunEntry,
)

if TYPE_CHECKING:
    from chainlit.protocol.payloads import Step
    from chainlit.ws.session import TranscriptEntry

__all__ = [
    "AGENT_MARK",
    "FEED_SKIP",
    "LAG",
    "FeedEntry",
    "FeedLabels",
    "journal",
]

#: Seconds before the cursor a line is still looked at. A line is stamped
#: when it is made and may be sent a moment later; the window's ids are kept
#: in ``FeedCursor.seen`` so looking twice tells nothing twice.
LAG = 120.0

FeedKind = Literal["app", "user", "click"]


@dataclasses.dataclass(frozen=True)
class FeedLabels:
    """How the journal words what is not text of its own.

    ``clicked`` takes ``{label}``, ``buttons`` takes ``{labels}`` (each
    label quoted, comma separated), ``more`` takes ``{n}``; ``times`` follows
    a click pressed more than once (``{n}``). ``limit`` cuts a line's text,
    not the labels of its buttons. ``max_lines`` bounds one run's journal.
    """

    clicked: str = "[clicked: «{label}»]"
    buttons: str = "[buttons: {labels}]"
    image: str = "[photo]"
    file: str = "[file]"
    more: str = "[… and {n} earlier lines]"
    times: str = " \u00d7{n}"
    limit: int = 600
    max_lines: int = 60


@dataclasses.dataclass(frozen=True)
class FeedEntry:
    """One journal line, as ``@graph.feed_entry`` gets it and may change it.

    ``text`` is what the model reads. ``step`` is the conversation line it
    was made from, ``click`` the click; one of the two is set.
    """

    id: str
    kind: FeedKind
    text: str
    at: str = ""
    buttons: Tuple[str, ...] = ()
    step: Optional["Step"] = None
    click: Optional[FeedClick] = None

    def message(self) -> Dict[str, Any]:
        """The message the run's input carries."""
        if self.kind == "app":
            return {"type": "ai", "name": "app", "content": self.text, "id": self.id}
        if self.kind == "click":
            return {
                "type": "human",
                "name": "click",
                "content": self.text,
                "id": self.id,
            }
        return {"type": "human", "content": self.text, "id": self.id}


def stamp(value: Optional[str]) -> float:
    """``utc_now()``'s ISO string as seconds; an absent or odd one is the epoch."""
    if not value:
        return 0.0
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return 0.0
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.timestamp()


def _cut(text: str, limit: int) -> str:
    text = text.strip()
    if limit <= 0 or len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)].rstrip() + "…"


def _is_line(step: "Step") -> bool:
    """A conversation line -- not an artifact's card, which the graph reads
    itself, and not one the application keeps out (``FEED_SKIP``)."""
    return (
        "message" in (step.type or "")
        and not step.artifact
        and not (step.metadata or {}).get(FEED_SKIP)
    )


def _version(step: "Step") -> str:
    """The text's version: a redraw with new text is a new line."""
    return hashlib.sha1((step.output or "").encode()).hexdigest()[:8]


def _under(step_id: str, turn: str, parents: Mapping[str, Optional[str]]) -> bool:
    seen: set[str] = set()
    parent = parents.get(step_id)
    while parent and parent not in seen:
        if parent == turn:
            return True
        seen.add(parent)
        parent = parents.get(parent)
    return False


def _seen_by(
    step: "Step",
    at: float,
    graph: str,
    runs: Sequence[RunEntry],
    parents: Mapping[str, Optional[str]],
) -> bool:
    """Did a run of ``graph`` have this line in its history already?"""
    if (step.metadata or {}).get(AGENT_MARK) == graph:
        return True
    for run in runs:
        if run.said and run.said == step.id:
            return True
        if (
            run.turn
            and at >= run.started_at
            and (run.ended_at is None or at <= run.ended_at)
            and _under(step.id, run.turn, parents)
        ):
            return True
    return False


def _entry_of(
    item: "TranscriptEntry", key: str, at: str, labels: FeedLabels
) -> FeedEntry:
    step = item.step
    if step.type == "user_message":
        marks = []
        for element in item.elements:
            mark = labels.image if isinstance(element, ImageElement) else labels.file
            if mark not in marks:
                marks.append(mark)
        text = " ".join([*marks, _cut(step.output or "", labels.limit)]).strip()
        return FeedEntry(id=key, kind="user", text=text, at=at, step=step)
    # A faded button (``disabled``) cannot be pressed: not one to offer.
    buttons = tuple(a.label for a in item.actions if a.label and not a.disabled)
    text = _cut(step.output or "", labels.limit)
    if buttons:
        tail = labels.buttons.format(labels=", ".join(f"«{b}»" for b in buttons))
        text = f"{text}\n{tail}" if text else tail
    return FeedEntry(
        id=key,
        kind="app",
        text=text,
        at=at,
        buttons=buttons,
        step=step,
    )


def _click_key(click: FeedClick) -> str:
    """``click:<first press>``; the presses after the ones told, ``+<told>``:
    the line told before stays as it was in the history."""
    return f"click:{click.id}" + (f"+{click.told}" if click.told else "")


def _click_entry(held: FeedClick, labels: FeedLabels) -> FeedEntry:
    """The presses of ``held`` not told yet; ``click.count`` is how many."""
    click = msgspec.structs.replace(held, count=held.count - held.told)
    return FeedEntry(
        id=_click_key(held),
        kind="click",
        text=labels.clicked.format(label=click.label or click.name)
        + (labels.times.format(n=click.count) if click.count > 1 else ""),
        at=click.at,
        click=click,
    )


@dataclasses.dataclass(frozen=True)
class _Row:
    """A line or a click on the feed's clock."""

    at: float
    created: str
    key: str
    item: Optional["TranscriptEntry"] = None
    click: Optional[FeedClick] = None


def journal(
    transcript: Iterable["TranscriptEntry"],
    clicks: Sequence[FeedClick],
    runs: Sequence[RunEntry],
    *,
    graph: str,
    cursor: Optional[FeedCursor],
    labels: FeedLabels,
    now: str,
    said: Optional[str] = None,
) -> Tuple[List[FeedEntry], FeedCursor]:
    """The lines and clicks the next run of ``graph`` must be told, and the cursor after it.

    ``transcript`` is the conversation in send order, ``clicks`` the ones
    held for the graph, ``runs`` its record. ``said`` is the message the run
    about to start carries as its input: in it already, never told twice.
    Pure: nothing is changed, the caller moves the cursor once the run exists.
    """
    items = list(transcript)
    parents: Dict[str, Optional[str]] = {
        item.step.id: item.step.parent_id for item in items
    }
    rows: List[_Row] = []
    for item in items:
        if _is_line(item.step):
            created = (
                item.changed_at
                or (item.step.metadata or {}).get(FEED_CHANGED)
                or item.step.created_at
                or item.step.start
                or now
            )
            key = f"feed:{item.step.id}@{_version(item.step)}"
            rows.append(_Row(stamp(created), created, key, item=item))
    for held in clicks:
        if held.count <= held.told:
            continue
        at = held.at or now
        rows.append(_Row(stamp(at), at, _click_key(held), click=held))
    # Stable: lines keep their send order among equal stamps.
    rows.sort(key=lambda row: row.at)

    newest = max([stamp(now)] + [row.at for row in rows])
    window = [row.key for row in rows if row.at >= newest - LAG]
    if cursor is None and runs:
        # A thread that ran this graph before the journal: not caught up.
        return [], FeedCursor(at=now, seen=window)

    floor = stamp(cursor.at) - LAG if cursor is not None and cursor.at else None
    done = set(cursor.seen) if cursor is not None else set()
    entries: List[FeedEntry] = []
    for row in rows:
        if (floor is not None and row.at < floor) or row.key in done:
            continue
        if row.click is not None:
            entries.append(_click_entry(row.click, labels))
        elif row.item is not None:
            step = row.item.step
            if step.id != said and not _seen_by(step, row.at, graph, runs, parents):
                entry = _entry_of(row.item, row.key, row.created, labels)
                if entry.text:
                    entries.append(entry)
    return _bounded(entries, labels), FeedCursor(at=now, seen=window)


def _bounded(entries: List[FeedEntry], labels: FeedLabels) -> List[FeedEntry]:
    """The newest ``max_lines`` of them, the rest counted in one line before them."""
    if labels.max_lines <= 0 or len(entries) <= labels.max_lines:
        return entries
    kept = entries[len(entries) - labels.max_lines + 1 :]
    dropped = len(entries) - len(kept)
    more = FeedEntry(
        id=f"feed:more@{kept[0].id}",
        kind="app",
        text=labels.more.format(n=dropped),
        at=kept[0].at,
    )
    return [more, *kept]
