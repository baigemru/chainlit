"""A run's stream, drawn into the conversation the scope is bound to.

Everything drawn here is drawn under an id the stream itself carries -- the
message's own id, the tool call's id, the frame's id -- turned into a step id
by ``message_step_id``. That is the whole duplicate policy, and it is the
only one that holds across the ways a stream is read more than once: the
SDK's own reconnect, a rejoin from an older cursor, a retry from a
checkpoint, a ``gap`` reconciled from state, the webhook drawing what a dead
reader missed. A message already in the conversation is not sent again; a
step is upserted, which is the same row.

What is drawn, and from where:

- ``updates`` of the **root** graph: an AI message with text and no tool
  calls is a ``cl.Message``; its tool calls are ``cl.Step``s, closed by the
  tool messages that answer them. Text beside tool calls is the model's
  working note, not its reply, and is not drawn (README, "What the stream
  becomes"). Subgraph updates are read for their
  interrupts only -- a subagent's inner monologue is not the conversation.
- ``__interrupt__`` from any namespace is collected, once per id.
- ``custom`` under ``chainlit`` is an engine frame (``frames``); every other
  key goes to the application's ``@on_custom``.

Nothing here talks to the server, and nothing here decides what a run's end
means. It draws.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Dict, Iterable, List, Mapping, Optional

import msgspec

from chainlit.agent_server.frames import (
    ENGINE_FRAME_KEY,
    ArtifactProgressFrame,
    ArtifactUpsertFrame,
    MessageFrame,
    StepFrame,
    decode_engine_frame,
)
from chainlit.agent_server.graph import AgentInterrupt, message_step_id
from chainlit.context import context
from chainlit.logger import logger
from chainlit.utils import utc_now
from chainlit.ws.agent_runs import AGENT_MARK

if TYPE_CHECKING:
    from chainlit.agent_server.graph import AgentGraph
    from chainlit.step import Step

__all__ = ["Renderer", "messages_of_turn", "text_of"]


def text_of(content: Any) -> str:
    """The text of a message's ``content``: a string, or the text blocks of a list."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, Mapping) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        return "".join(parts)
    return ""


def _messages(update: Any) -> List[Mapping[str, Any]]:
    """The messages a node's update carries, whatever shape it came in."""
    if not isinstance(update, Mapping):
        return []
    raw = update.get("messages")
    if isinstance(raw, Mapping):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [m for m in raw if isinstance(m, Mapping)]


def messages_of_turn(values: Optional[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    """The messages after the last human one in a state: what the latest turn said.

    The reconciliation rule for a reader that missed part of a stream. It
    assumes the conventional ``messages`` channel, which is what ``updates``
    are drawn from in the first place.
    """
    raw = (values or {}).get("messages")
    if not isinstance(raw, list):
        return []
    messages = [m for m in raw if isinstance(m, Mapping)]
    last_human = -1
    for index, message in enumerate(messages):
        if message.get("type") in ("human", "user"):
            last_human = index
    return messages[last_human + 1 :]


def _is_feed_line(message: Mapping[str, Any]) -> bool:
    """A line the feed journal put in the history: it is on screen already.

    Told to the graph as ``ai`` named ``app`` (``feed.FeedEntry``); a node
    that re-emits the message list -- a summarization, a patch -- must not
    draw the application's own line a second time as the graph's reply.
    """
    return message.get("name") == "app" and str(message.get("id") or "").startswith(
        "feed:"
    )


def _is_working_note(message: Mapping[str, Any]) -> bool:
    """An AI message that calls tools -- parsed or not (``invalid_tool_calls``):
    an unfinished step, its text a working note, not a reply."""
    return bool(message.get("tool_calls") or message.get("invalid_tool_calls"))


class Renderer:
    """Draws one reading of a run into the conversation bound in the context."""

    def __init__(self, graph: "AgentGraph", thread_id: str) -> None:
        self.graph = graph
        self.thread_id = thread_id
        self.interrupts: Dict[str, AgentInterrupt] = {}
        self._steps: Dict[str, "Step"] = {}
        self._drawn: set[str] = set()

    # ------------------------------------------------------------- frames

    async def updates(self, namespace: tuple[str, ...], data: Any) -> None:
        if not isinstance(data, Mapping):
            return
        for item in data.get("__interrupt__") or ():
            self._interrupt(item)
        if namespace:
            return
        for node, update in data.items():
            if node.startswith("__"):
                continue
            for message in _messages(update):
                await self.message(message)

    async def custom(self, data: Any) -> None:
        rest: Any = data
        if isinstance(data, Mapping) and ENGINE_FRAME_KEY in data:
            await self._engine_frame(data[ENGINE_FRAME_KEY])
            rest = {k: v for k, v in data.items() if k != ENGINE_FRAME_KEY}
            if not rest:
                return
        handlers = self.graph._on_custom
        taken = False
        if isinstance(rest, Mapping):
            for key, value in rest.items():
                handler = handlers.get(key)
                if handler is not None:
                    taken = True
                    await self._call(handler, value, f"on_custom({key!r})")
        if not taken and None in handlers:
            await self._call(handlers[None], rest, "on_custom()")

    async def reconcile(self, values: Optional[Mapping[str, Any]]) -> None:
        """Draw what the latest turn said and this reader has not shown.

        For a ``gap``, a rejoin that lost its events, the webhook, a resume.
        Tool steps are not rebuilt -- they were the machinery, and a screen
        rebuilt from state shows what was said.
        """
        for message in messages_of_turn(values):
            if (
                message.get("type") in ("ai", "AIMessageChunk")
                and not _is_working_note(message)
                and not _is_feed_line(message)
            ):
                text = text_of(message.get("content"))
                if text and message.get("id"):
                    await self.say(str(message["id"]), text)

    # ------------------------------------------------------------ drawing

    async def message(self, message: Mapping[str, Any]) -> None:
        if _is_feed_line(message):
            return
        kind = message.get("type")
        if kind in ("ai", "AIMessageChunk"):
            calls = [
                c for c in message.get("tool_calls") or () if isinstance(c, Mapping)
            ]
            if calls:
                if self.graph.steps:
                    for call in calls:
                        await self._open_step(call)
                return
            if _is_working_note(message):
                return
            text = text_of(message.get("content"))
            msg_id = message.get("id")
            if text and msg_id:
                await self.say(str(msg_id), text)
        elif kind == "tool" and self.graph.steps:
            await self._close_step(message)

    async def say(
        self, key: str, text: str, *, author: Optional[str] = None, own: bool = True
    ) -> None:
        """One assistant message under a stable id, unless it is already in the conversation.

        ``own``: the graph's own reply, read from its messages -- marked
        (``feed.AGENT_MARK``) so the feed journal never tells the graph what
        it said itself. A ``MessageFrame`` is not: the graph's code sent it,
        not its history.
        """
        from chainlit.config import config
        from chainlit.message import Message

        step_id = message_step_id(self.thread_id, "message", key)
        if step_id in self._drawn or _in_transcript(step_id):
            self._drawn.add(step_id)
            return
        self._drawn.add(step_id)
        await Message(
            id=step_id,
            content=text,
            author=author or self.graph.author or config.ui.name,
            metadata={AGENT_MARK: self.graph.name} if own else None,
        ).send()

    async def _open_step(self, call: Mapping[str, Any]) -> None:
        from chainlit.step import Step

        call_id = str(call.get("id") or "")
        if not call_id or call_id in self._steps:
            return
        step = Step(
            name=str(call.get("name") or "tool"),
            type="tool",
            id=message_step_id(self.thread_id, "call", call_id),
        )
        step.input = _jsonish(call.get("args"))
        step.start = utc_now()
        self._steps[call_id] = step
        await step.send()

    async def _close_step(self, message: Mapping[str, Any]) -> None:
        from chainlit.step import Step

        call_id = str(message.get("tool_call_id") or "")
        if not call_id:
            return
        step = self._steps.get(call_id)
        if step is None:
            # Joined after the call opened: the row exists under the same id,
            # and this upsert closes it.
            step = Step(
                name=str(message.get("name") or "tool"),
                type="tool",
                id=message_step_id(self.thread_id, "call", call_id),
            )
            step.persisted = True
        step.output = text_of(message.get("content"))
        step.is_error = message.get("status") == "error"
        step.end = utc_now()
        await step.update()

    # ------------------------------------------------------- engine frames

    async def _engine_frame(self, value: Any) -> None:
        try:
            frame = decode_engine_frame(value)
        except msgspec.ValidationError as error:
            logger.warning(
                "Graph %s sent a malformed chainlit frame (%s): %r",
                self.graph.name,
                error,
                value,
            )
            return
        try:
            if isinstance(frame, ArtifactUpsertFrame):
                await self._artifact_upsert(frame)
            elif isinstance(frame, ArtifactProgressFrame):
                await self._artifact_progress(frame)
            elif isinstance(frame, StepFrame):
                await self._frame_step(frame)
            elif isinstance(frame, MessageFrame):
                await self.say(
                    f"frame:{frame.id}", frame.content, author=frame.author, own=False
                )
        except ValueError as error:
            # The model refused it (no such topic, a card past its bounds,
            # a limit): the run goes on, the frame is a bug to see in the log.
            logger.warning(
                "Graph %s: chainlit frame %s refused: %s", self.graph.name, frame, error
            )

    async def _artifact_upsert(self, frame: ArtifactUpsertFrame) -> None:
        from chainlit.artifacts import Artifacts

        if frame.topic_title is not None:
            await Artifacts.upsert_topic(frame.topic, frame.topic_title)
        await Artifacts.upsert(
            frame.id,
            topic=frame.topic,
            kind=frame.kind,
            title=frame.title,
            parent=frame.parent,
            status=frame.status,
            summary=frame.summary,
            slot=frame.slot,
            badge=frame.badge,
            card=frame.card,
            select=frame.select,
        )

    async def _artifact_progress(self, frame: ArtifactProgressFrame) -> None:
        from chainlit.artifacts import ArtifactCard, Artifacts

        node = context.session.artifacts.node(frame.id)
        if node is None:
            raise ValueError(f"no artifact {frame.id!r} to move the progress of")
        card = msgspec.structs.replace(
            node.card or ArtifactCard(),
            progress=frame.progress,
            progress_text=frame.progress_text,
        )
        await Artifacts.upsert(
            node.id,
            topic=node.topic,
            kind=node.kind,
            title=node.title,
            parent=node.parent,
            status=frame.status or node.status,
            summary=node.summary,
            slot=node.slot,
            badge=node.badge,
            card=card,
        )

    async def _frame_step(self, frame: StepFrame) -> None:
        from chainlit.step import Step

        key = f"frame:{frame.id}"
        step = self._steps.get(key)
        fresh = step is None
        if step is None:
            step = Step(
                name=frame.name,
                type=frame.type,
                id=message_step_id(self.thread_id, "step", frame.id),
            )
            step.start = utc_now()
            self._steps[key] = step
        if frame.input is not None:
            step.input = frame.input
        if frame.output is not None:
            step.output = frame.output
        if frame.status != "running":
            step.end = utc_now()
            step.is_error = frame.status == "failed"
        if fresh:
            await step.send()
        else:
            await step.update()

    # ---------------------------------------------------------- the rest

    def _interrupt(self, item: Any) -> None:
        if not isinstance(item, Mapping):
            return
        interrupt_id = str(item.get("id") or item.get("interrupt_id") or "")
        if not interrupt_id:
            # A server that predates interrupt ids: one anonymous interrupt,
            # answered by value rather than by id.
            interrupt_id = "-"
        if interrupt_id not in self.interrupts:
            self.interrupts[interrupt_id] = AgentInterrupt(
                id=interrupt_id, value=item.get("value")
            )

    async def _call(self, handler: Any, value: Any, name: str) -> None:
        try:
            await handler(value)
        except Exception:
            logger.exception("%s of graph %s failed", name, self.graph.name)


def _in_transcript(step_id: str) -> bool:
    return any(entry.step.id == step_id for entry in context.session.transcript)


def _jsonish(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, indent=2)
    except TypeError, ValueError:
        return str(value)


def interrupts_of_state(state: Optional[Mapping[str, Any]]) -> List[AgentInterrupt]:
    """The interrupts a thread state is waiting on (``threads.get_state``)."""
    found: Dict[str, AgentInterrupt] = {}

    def take(items: Iterable[Any]) -> None:
        for item in items:
            if isinstance(item, Mapping):
                key = str(item.get("id") or item.get("interrupt_id") or "-")
                found.setdefault(key, AgentInterrupt(id=key, value=item.get("value")))

    if not state:
        return []
    take(state.get("interrupts") or ())
    for task in state.get("tasks") or ():
        if isinstance(task, Mapping):
            take(task.get("interrupts") or ())
    return list(found.values())
