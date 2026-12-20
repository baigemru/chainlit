"""The ``custom`` frames the engine draws itself.

A graph streams ``custom`` frames with ``get_stream_writer()``. Most of them
are the application's business and go to ``@graph.on_custom``; this module is
the few the *engine* draws, because what they draw is engine state the
application would otherwise have to mirror by hand: an artifact's card and
its progress bar, a step, a message.

They are reserved under one key, so they can never collide with the
application's::

    writer({"chainlit": {"t": "artifact.progress", "id": "A1", "progress": 0.4}})

Each frame is a msgspec struct tagged on ``t``, the way the wire protocol is
(``chainlit.protocol``), and the JSON Schema of the union is exported to
``frames.schema.json`` next to this file by ``scripts/gen_agent_frames.py``
(``--check`` in CI). The schema is the contract: the application republishes
it in its own OpenAPI so the server builds frames from generated types, and
the source stays here.

What this module refuses to do: draw what a *result* is. A search's cards are
an operation's output and the operation draws them through
``cl.host.in_thread``; these frames are for what changes while a run is
still going -- the scenario card filling up, "searching the factories". Two
roads to one drawing would be two drawings.
"""

from __future__ import annotations

from typing import Any, Literal, Mapping, Optional, Union

import msgspec

from chainlit.protocol.payloads import ArtifactCard, ArtifactStatus

__all__ = [
    "ENGINE_FRAME_KEY",
    "ArtifactProgressFrame",
    "ArtifactUpsertFrame",
    "EngineFrame",
    "MessageFrame",
    "StepFrame",
    "decode_engine_frame",
    "frames_schema",
]

#: The ``custom`` key the engine owns. Anything else in a custom frame is the
#: application's.
ENGINE_FRAME_KEY = "chainlit"


class _Frame(msgspec.Struct, tag_field="t", rename="camel", omit_defaults=True):
    pass


class ArtifactUpsertFrame(_Frame, tag="artifact.upsert"):
    """``cl.Artifacts.upsert`` from inside a run, field for field.

    ``topic_title`` names the topic when the run is the first to mention it:
    the engine upserts the topic before the artifact. Without it the topic
    must already exist.
    """

    id: str
    topic: str
    kind: str
    title: str
    parent: Optional[str] = None
    status: ArtifactStatus = "running"
    summary: str = ""
    slot: Optional[str] = None
    badge: Optional[str] = None
    card: Optional[ArtifactCard] = None
    select: bool = False
    topic_title: Optional[str] = None


class ArtifactProgressFrame(_Frame, tag="artifact.progress"):
    """Move an existing artifact's progress bar, and nothing else on it.

    ``progress`` is ``[0, 1]``, ``None`` takes the bar away. The card keeps
    everything else it had; an artifact with no card gets one holding just
    the bar.
    """

    id: str
    progress: Optional[float] = None
    progress_text: str = ""
    status: Optional[ArtifactStatus] = None


class StepFrame(_Frame, tag="step"):
    """A step in the feed: opened with ``status="running"``, closed with ``done``/``failed``.

    ``id`` is the run's own name for it; the same ``id`` again updates the
    same step, so a replayed stream draws it once.
    """

    id: str
    name: str
    type: Literal["tool", "run", "llm", "retrieval", "embedding", "undefined"] = "tool"
    status: Literal["running", "done", "failed"] = "running"
    input: Optional[str] = None
    output: Optional[str] = None


class MessageFrame(_Frame, tag="message"):
    """An assistant message, idempotent on ``id`` like every other drawing here."""

    id: str
    content: str
    author: Optional[str] = None


EngineFrame = Union[ArtifactUpsertFrame, ArtifactProgressFrame, StepFrame, MessageFrame]


def decode_engine_frame(value: Any) -> EngineFrame:
    """The frame under ``chainlit``, validated. Raises ``msgspec.ValidationError``.

    Converted, not trusted: the value arrived over the network from a graph
    the fork did not write, and a frame that is not one of these four is a
    bug to log, not a step to half-draw.
    """
    return msgspec.convert(value, EngineFrame)


def frames_schema() -> Mapping[str, Any]:
    """The JSON Schema of the four frames, as ``frames.schema.json`` holds it."""
    return msgspec.json.schema(EngineFrame)
