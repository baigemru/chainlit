"""Is the run alive, slow, silent, stuck or dead -- decided without the network.

A stream that has said nothing for a while is two different situations that
look alike from the reading end: the *stream* died (the run is fine, rejoin
from the cursor) or the *run* did (nothing will come, retry it from its
checkpoint). Rejoining a dead run waits forever; retrying a live one pays for
the same work twice. The difference is visible in three clocks: the last
frame this reader saw, the last checkpoint the server wrote, and the run's
own ``updated_at``. ``assess`` reads them and nothing else, so the rule can
be tested with numbers instead of a server.

Ported from the consumer's ``run_recovery.assess`` with its thresholds made
configuration (``[agent_server]``), because "how long is too long" belongs to
the graph: a model turn, a 1688 query, a shortlist pipeline. One addition:
an Agent Server 0.20 *drain* -- a replica stopping, the run checkpointed and
put back in the queue -- reads as ``pending`` with fresh clocks, which is
``alive``. The rule for a drained run is to wait for it, never to retry it
ourselves, and this is the branch that says so.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any, Literal, Optional

import msgspec

__all__ = [
    "ACTIONS",
    "Liveness",
    "LivenessAction",
    "LivenessState",
    "Thresholds",
    "assess",
    "epoch",
]

LivenessState = Literal[
    "alive", "slow", "stream_lost", "silent", "stuck", "failed", "done", "stopped"
]
LivenessAction = Literal["none", "reconnect", "retry", "give_up"]

#: What a reader does about each state. A table, so the verdict and the
#: action cannot drift apart across ``if`` branches at the call site.
ACTIONS: dict[str, LivenessAction] = {
    "alive": "none",
    "slow": "none",
    # Our stream died, not the run: ``join_stream(last_event_id=cursor)``.
    "stream_lost": "reconnect",
    "silent": "retry",
    "failed": "retry",
    # A pending run nobody picks up: a retry would queue behind it.
    "stuck": "give_up",
    "done": "none",
    "stopped": "none",
}

FAILED_STATUSES = ("error", "timeout")


class Thresholds(msgspec.Struct, frozen=True):
    """Seconds. See ``AgentServerSettings`` for what each one is sized against."""

    slow_after: float = 30.0
    stream_silence: float = 120.0
    silent_after: float = 300.0
    pending_stuck: float = 300.0


class Liveness(msgspec.Struct, frozen=True):
    """A verdict. ``quiet`` is whole seconds without any activity."""

    state: LivenessState
    quiet: int
    status: str = ""

    @property
    def action(self) -> LivenessAction:
        return ACTIONS[self.state]


def epoch(value: Any) -> Optional[float]:
    """Epoch seconds from a datetime or the server's ISO string; ``None`` otherwise.

    A naive timestamp is the server's UTC, not this process's local time.
    """
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str) and value:
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.timestamp()
    return None


def assess(
    status: str,
    *,
    now: float,
    thresholds: Thresholds,
    last_frame_at: Optional[float] = None,
    last_checkpoint_at: Optional[float] = None,
    run_updated_at: Optional[float] = None,
) -> Liveness:
    """Decide what the run is, from its status and the three clocks.

    Activity is the latest of the three. The root checkpoint alone is not
    enough: while a subgraph works inside one root step the root does not
    checkpoint for minutes, and its frames are what show it working -- so
    *silent* means silence everywhere.

    A quiet stream with a fresh checkpoint or status is ``stream_lost``: the
    reader rejoins, nothing is retried. A caller with no stream
    (``last_frame_at=None`` -- a webhook, a resume) cannot lose one, and
    never gets that verdict.
    """
    if status == "success":
        return Liveness("done", 0, status)
    if status in FAILED_STATUSES:
        return Liveness("failed", 0, status)
    if status == "interrupted":
        return Liveness("stopped", 0, status)
    known = [m for m in (last_frame_at, last_checkpoint_at, run_updated_at) if m]
    last = max(known) if known else None
    quiet = math.inf if last is None else max(0.0, now - last)
    seconds = int(quiet) if quiet != math.inf else int(thresholds.silent_after)
    if status == "pending":
        if last is None:
            # No clock at all: nothing to judge by, and "stuck" would be a guess.
            return Liveness("alive", 0, status)
        # A queue -- the server's own retry, or a drain putting the run back
        # -- is not a reason to retry over it.
        if quiet >= thresholds.pending_stuck:
            return Liveness("stuck", seconds, status)
        return Liveness("alive", seconds, status)
    if quiet >= thresholds.silent_after:
        return Liveness("silent", seconds, status)
    if last_frame_at is not None and now - last_frame_at >= thresholds.stream_silence:
        return Liveness("stream_lost", seconds, status)
    if quiet >= thresholds.slow_after:
        return Liveness("slow", seconds, status)
    return Liveness("alive", seconds, status)
