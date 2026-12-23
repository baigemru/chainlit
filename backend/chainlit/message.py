import asyncio
import json
import math
import time
import uuid
from abc import ABC
from typing import Dict, List, Literal, Optional, Union, cast

from chainlit import persist
from chainlit.action import Action
from chainlit.chat_context import chat_context
from chainlit.config import config
from chainlit.context import context, drawn_for
from chainlit.element import CustomElement, ElementBased
from chainlit.protocol.payloads import (
    ArtifactAddress,
    AskActionSpec,
    AskElementSpec,
    AskFileSpec,
    AskTextSpec,
)
from chainlit.step import MessageStepType, StepDict, WaitDict
from chainlit.types import (
    AskActionResponse,
    AskElementResponse,
    AskFileResponse,
    AskSlotBusyError,
    FileDict,
)
from chainlit.utils import utc_now
from chainlit.ws.agent_runs import AGENT_MARK, FEED_CHANGED

# The step-metadata flag a resume of a dead session reads. ``"delete"`` marks
# a step -- and the elements under it -- as not surviving that resume. The
# reader is ``controllers.project.is_resume_delete``; the two agree on the
# key by convention, since neither may import the other.
RESUME_POLICY_KEY = "resume_policy"
RESUME_POLICY_KEEP = "keep"
RESUME_POLICY_DELETE = "delete"

# The step-metadata key the client's scroll container reads, overriding
# ``[features] assistant_message_anchor`` for this one message. "top" pins it
# to the top of the viewport, "bottom" follows it to the end, "none" leaves the
# view where it is -- the message just lands after whatever is already
# anchored. Absent means the config decides. The reader is
# ``ScrollContainer.tsx`` through the ``data-anchor`` attribute; the two agree
# on the key by convention, as with the resume policy above.
ANCHOR_KEY = "anchor"
ANCHOR_VALUES = ("top", "bottom", "none")


class MessageBase(ABC):
    id: str
    thread_id: str
    author: str
    content: str = ""
    type: MessageStepType = "assistant_message"
    streaming = False
    created_at: Union[str, None] = None
    persisted = False
    is_error = False
    command: Optional[str] = None
    parent_id: Optional[str] = None
    language: Optional[str] = None
    metadata: Optional[Dict] = None
    tags: Optional[List[str]] = None
    wait_for_answer = False
    # Client-side waiting presentation mode (shimmer + text rotation).
    # Transient: emitted over the socket only, never persisted.
    wait: Union[bool, List[str]] = False
    # The wait payload of the last send()/update() (None when the message
    # left wait mode). `wait` itself is consumed on emit, but a reconnect
    # replay must re-emit the same payload — the client force-overwrites
    # the transient field on every new_message, so a replay without it
    # would kill a still-running shimmer.
    _active_wait_payload: Optional[WaitDict] = None
    wait_interval: float = 5.0
    wait_loop: bool = False

    def __post_init__(self) -> None:
        # Minted with the session; Optional only on the bare constructor.
        self.thread_id = cast(str, context.session.thread_id)

        parent_step = context.current_step
        if parent_step:
            self.parent_id = parent_step.id

        if not getattr(self, "id", None):
            self.id = str(uuid.uuid4())

    def _apply_resume_policy(self, resume: str) -> None:
        """Record the resume policy in the step metadata.

        ``"keep"`` (the default) is a strict no-op: the metadata is left
        untouched. ``"delete"`` marks the step as not surviving a thread
        resume of a dead session — see ``RESUME_POLICY_KEY``. Written
        into ``self.metadata`` at construction time so every persist path
        (``_create``, ``update``, favorite toggles) carries the flag.
        """
        if resume == RESUME_POLICY_KEEP:
            return
        if resume != RESUME_POLICY_DELETE:
            raise ValueError(
                f'resume must be "{RESUME_POLICY_KEEP}" or '
                f'"{RESUME_POLICY_DELETE}", got {resume!r}'
            )
        self.metadata = {
            **(self.metadata or {}),
            RESUME_POLICY_KEY: RESUME_POLICY_DELETE,
        }

    def _apply_anchor(self, anchor: Optional[str]) -> None:
        """Record the per-message scroll anchor in the step metadata.

        ``None`` (the default) is a strict no-op: the metadata is left
        untouched and the config's ``assistant_message_anchor`` decides.
        Anything else overrides it for this message alone -- see
        ``ANCHOR_KEY``. Written into ``self.metadata`` at construction time
        so it travels in ``step.upsert`` and is persisted with the step.
        """
        if anchor is None:
            return
        if anchor not in ANCHOR_VALUES:
            raise ValueError(
                "anchor must be one of "
                f"{', '.join(repr(v) for v in ANCHOR_VALUES)}, got {anchor!r}"
            )
        self.metadata = {**(self.metadata or {}), ANCHOR_KEY: anchor}

    @classmethod
    def from_dict(self, _dict: StepDict):
        """Rebuild from a step dict, including one straight off the wire.

        The wire omits defaults, so anything but ``id`` may be absent.
        """
        type = _dict.get("type", "assistant_message")
        return Message(
            id=_dict["id"],
            parent_id=_dict.get("parentId"),
            created_at=_dict.get("createdAt"),
            content=_dict.get("output", ""),
            author=_dict.get("name", config.ui.name),
            command=_dict.get("command"),
            type=type,  # type: ignore
            language=_dict.get("language"),
            metadata=_dict.get("metadata", {}),
        )

    def to_dict(self) -> StepDict:
        _dict: StepDict = {
            "id": self.id,
            "threadId": self.thread_id,
            "parentId": self.parent_id,
            "createdAt": self.created_at,
            "command": self.command,
            "start": self.created_at,
            "end": self.created_at,
            "output": self.content,
            "name": self.author,
            "type": self.type,
            "language": self.language,
            "streaming": self.streaming,
            "isError": self.is_error,
            "waitForAnswer": self.wait_for_answer,
            "metadata": self.metadata or {},
            "tags": self.tags,
        }

        return _dict

    def _wait_payload(self) -> Optional[WaitDict]:
        """Normalize the transient `wait` presentation payload.

        Returns None when wait mode is off. Never included in `to_dict()` so
        it can not leak into the data layer — callers attach it to a copy of
        the step dict that goes to the emitter only.
        """
        # An empty texts list means "shimmer only", same as wait=True.
        if not self.wait and not isinstance(self.wait, list):
            return None

        texts = list(self.wait) if isinstance(self.wait, list) else []

        # A presentation hint must never break send()/update(): fall back to
        # the default interval if the value is not a finite number.
        try:
            interval = float(self.wait_interval)
        except TypeError, ValueError:
            interval = 5.0
        if not math.isfinite(interval):
            interval = 5.0

        interval_ms = round(max(interval, 2.0) * 1000)

        return {
            "texts": texts,
            "intervalMs": interval_ms,
            "loop": bool(self.wait_loop),
        }

    async def update(
        self,
    ):
        """
        Update a message already sent to the UI.

        An update of a message in wait mode ends the wait unless ``wait``
        was reassigned first (which renews it). The end must go over the
        wire as an explicit ``wait: null``: a patch that merely omits the
        field is "no opinion" to the client, and the shimmer would outlive
        the answer that replaced the loader text (seen 30.08.2026 on a
        loader that becomes the answer itself and stays the last message).
        """

        if self.streaming:
            self.streaming = False

        self._mark_drawn_for()
        self._mark_changed()
        step_dict = self.to_dict()
        chat_context.add(self)
        persist.save_step(step_dict)

        wait_payload = self._wait_payload()
        # A plain update ends the wait mode; a wait update renews it — the
        # reconnect replay mirrors whatever the last emit carried.
        was_waiting = self._active_wait_payload is not None
        self._active_wait_payload = wait_payload
        if wait_payload is not None:
            # Transient field for the emitter only; the row above got the
            # original dict without it. Consumed on emit.
            context.emitter.update_step({**step_dict, "wait": wait_payload})
            self.wait = False
        elif was_waiting:
            context.emitter.update_step({**step_dict, "wait": None})
        else:
            context.emitter.update_step(step_dict)

        return True

    async def remove(self):
        """
        Remove a message already sent to the UI.
        """
        chat_context.remove(self)
        persist.delete_step(self.id)
        context.emitter.delete_step(self.id)

        return True

    def _mark_drawn_for(self) -> None:
        """A line drawn for a graph's run (``context.drawn_for``) says so in its metadata."""
        graph = drawn_for.get()
        if graph and self.type != "user_message":
            self.metadata = {**(self.metadata or {}), AGENT_MARK: graph}

    def _mark_changed(self) -> None:
        """A redraw with new text says when, in the row it is written with
        (``FEED_CHANGED``): the feed journal tells it where it now stands,
        after a cold resume too. An update that keeps the text keeps the
        mark -- an object rebuilt by id carries metadata without it, and the
        update replaces the row's metadata whole."""
        held = context.emitter.held_step(self.id)
        if held is None:
            return
        if held.output != self.content:
            changed = utc_now()
        else:
            changed = (held.metadata or {}).get(FEED_CHANGED)
        if changed and (self.metadata or {}).get(FEED_CHANGED) != changed:
            self.metadata = {**(self.metadata or {}), FEED_CHANGED: changed}

    async def _create(self):
        """Queue the row once. Returns the dict the wire gets."""
        step_dict = self.to_dict()
        if not self.persisted:
            persist.save_step(step_dict)
            self.persisted = True

        return step_dict

    async def send(self):
        if not self.created_at:
            self.created_at = utc_now()
        if self.content is None:
            self.content = ""

        if config.code.author_rename:
            self.author = await config.code.author_rename(self.author)

        if self.streaming:
            self.streaming = False

        self._mark_drawn_for()
        step_dict = await self._create()
        chat_context.add(self)

        wait_payload = self._wait_payload()
        # Remembered for the reconnect replay (see _active_wait_payload).
        self._active_wait_payload = wait_payload
        if wait_payload is not None:
            # Transient field for the emitter only; the row (via _create)
            # got the original dict without it. Consumed on emit.
            context.emitter.send_step({**step_dict, "wait": wait_payload})
            self.wait = False
        else:
            context.emitter.send_step(step_dict)

        return self

    async def stream_token(self, token: str, is_sequence=False):
        """
        Sends a token to the UI. This is useful for streaming messages.
        Once all tokens have been streamed, call .send() to end the stream and persist the message if persistence is enabled.
        """
        if not token:
            return

        if is_sequence:
            self.content = token
        else:
            self.content += token

        assert self.id

        if not self.streaming:
            self.streaming = True
            step_dict = self.to_dict()
            context.emitter.stream_start(step_dict)
        else:
            context.emitter.send_token(id=self.id, token=token, is_sequence=is_sequence)


class Message(MessageBase):
    """
    Send a message to the UI

    Args:
        content (Union[str, Dict]): The content of the message.
        author (str, optional): The author of the message, this will be used in the UI. Defaults to the assistant name (see config).
        language (str, optional): Language of the code is the content is code. See https://react-code-blocks-rajinwonderland.vercel.app/?path=/story/codeblock--supported-languages for a list of supported languages.
        actions (List[Action], optional): A list of actions to send with the message.
        elements (List[ElementBased], optional): A list of elements to send with the message.
        wait (Union[bool, List[str]], optional): Client-side waiting presentation mode. False (default) — regular message. True — shimmer over the content, no text rotation. List of strings — shimmer plus client-side rotation of these texts. Transient: not persisted, consumed on the next send()/update().
        wait_interval (float, optional): Seconds between text rotations (minimum 2). Defaults to 5.
        wait_loop (bool, optional): Whether the rotation loops back to the first text after the last one (True) or holds the last text (False, default).
        resume (Literal["keep", "delete"], optional): Whether the message survives a thread resume of a dead session. "keep" (default) — regular behavior. "delete" — on resume the message is hidden and deleted from the data layer together with its elements.
        anchor (Literal["top", "bottom", "none"], optional): Where the view goes when this message arrives, overriding the `assistant_message_anchor` feature for this message alone. "top" — pinned to the top of the viewport. "bottom" — the view follows it to the end, once. "none" — the view does not move; the message lands after whatever is already anchored. Defaults to None, which leaves the decision to the config.
    """

    #: On a message the user sent: the topic (and artifact) the thread's
    #: address held on the client when they pressed send -- the topic last
    #: tapped in the history, the artifact last opened, or what the agent
    #: last selected -- checked against ``cl.Artifacts`` on arrival: an
    #: address naming nothing there is ``None`` and a warning. A hint of
    #: what the user is looking at, not a choice they made: nothing on the
    #: screen shows it. ``None`` -- no address, or no tree. Never set on an
    #: answer to ``AskUserMessage`` -- that is about the question.
    address: Optional[ArtifactAddress] = None

    def __init__(
        self,
        content: Union[str, Dict],
        author: Optional[str] = None,
        language: Optional[str] = None,
        actions: Optional[List[Action]] = None,
        elements: Optional[List[ElementBased]] = None,
        type: MessageStepType = "assistant_message",
        metadata: Optional[Dict] = None,
        tags: Optional[List[str]] = None,
        id: Optional[str] = None,
        parent_id: Optional[str] = None,
        command: Optional[str] = None,
        created_at: Union[str, None] = None,
        wait: Union[bool, List[str]] = False,
        wait_interval: float = 5.0,
        wait_loop: bool = False,
        resume: Literal["keep", "delete"] = "keep",
        anchor: Optional[Literal["top", "bottom", "none"]] = None,
    ):
        time.sleep(0.001)
        self.language = language
        if isinstance(content, dict):
            try:
                self.content = json.dumps(content, indent=4, ensure_ascii=False)
                self.language = "json"
            except TypeError:
                self.content = str(content)
                self.language = "text"
        elif isinstance(content, str):
            self.content = content
        else:
            self.content = str(content)
            self.language = "text"

        if id:
            self.id = str(id)

        if parent_id:
            self.parent_id = str(parent_id)

        if command:
            self.command = str(command)

        if created_at:
            self.created_at = created_at

        self.metadata = metadata
        self.tags = tags

        self.author = author or config.ui.name
        self.type = type
        self.actions = actions if actions is not None else []
        self.elements = elements if elements is not None else []

        self.wait = wait
        self.wait_interval = wait_interval
        self.wait_loop = wait_loop
        if not self.content and isinstance(wait, list) and wait:
            self.content = wait[0]

        self._apply_resume_policy(resume)
        self._apply_anchor(anchor)

        super().__post_init__()

    async def send(self):
        """
        Send the message to the UI and persist it in the cloud if a project ID is configured.
        Return the ID of the message.
        """
        await super().send()

        # Create tasks for all actions and elements
        tasks = [action.send(for_id=self.id) for action in self.actions]
        tasks.extend(element.send(for_id=self.id) for element in self.elements)

        # Run all tasks concurrently
        await asyncio.gather(*tasks)

        return self

    async def update(self):
        """
        Send the message to the UI and persist it in the cloud if a project ID is configured.
        Return the ID of the message.
        """
        await super().update()

        # Update tasks for all actions and elements
        tasks = [
            action.send(for_id=self.id)
            for action in self.actions
            if action.forId is None
        ]
        tasks.extend(element.send(for_id=self.id) for element in self.elements)

        # Run all tasks concurrently
        await asyncio.gather(*tasks)

        return True

    async def remove_actions(self):
        for action in self.actions:
            await action.remove()


class ErrorMessage(MessageBase):
    """
    Send an error message to the UI
    If a project ID is configured, the message will be persisted in the cloud.

    Args:
        content (str): Text displayed above the upload button.
        author (str, optional): The author of the message, this will be used in the UI. Defaults to the assistant name (see config).
    """

    def __init__(self, content: str, author: str = config.ui.name):
        self.content = content
        self.author = author
        self.type = "assistant_message"
        self.is_error = True

        super().__post_init__()

    async def send(self):
        """
        Send the error message to the UI and persist it in the cloud if a project ID is configured.
        Return the ID of the message.
        """
        return await super().send()


class AskMessageBase(MessageBase):
    """A message that waits for the user.

    Nothing to add over ``MessageBase``: the emitter ends the ask itself
    (``ask.end``) on answer, timeout and cancellation, so removing the
    question no longer has to clear the form by hand.
    """


class AskUserMessage(AskMessageBase):
    """
    Ask for the user input before continuing.
    If the user does not answer in time (see timeout), a TimeoutError will be raised or None will be returned depending on raise_on_timeout.
    If a project ID is configured, the message will be uploaded to the cloud storage.

    Args:
        content (str): The content of the prompt.
        author (str, optional): The author of the message, this will be used in the UI. Defaults to the assistant name (see config).
        timeout (int, optional): The number of seconds to wait for an answer before raising a TimeoutError.
        raise_on_timeout (bool, optional): Whether to raise a TimeoutError if the user does not answer in time.
        resume (Literal["keep", "delete"], optional): "delete" — the step does not survive a thread resume of a dead session (a live pending ask is untouched). Defaults to "keep".
        anchor (Literal["top", "bottom", "none"], optional): Overrides the `assistant_message_anchor` feature for this ask alone — "top" pins it to the top of the viewport, "bottom" follows it to the end, "none" leaves the view where it is. Defaults to None (the config decides).
    """

    def __init__(
        self,
        content: str,
        author: str = config.ui.name,
        type: MessageStepType = "assistant_message",
        timeout: int = 60,
        raise_on_timeout: bool = False,
        resume: Literal["keep", "delete"] = "keep",
        anchor: Optional[Literal["top", "bottom", "none"]] = None,
    ):
        self.content = content
        self.author = author
        self.timeout = timeout
        self.type = type
        self.raise_on_timeout = raise_on_timeout

        self._apply_resume_policy(resume)
        self._apply_anchor(anchor)

        super().__post_init__()

    async def send(self) -> Union[StepDict, None]:
        """
        Sends the question to ask to the UI and waits for the reply.
        """
        if not self.created_at:
            self.created_at = utc_now()

        if config.code.author_rename:
            self.author = await config.code.author_rename(self.author)

        if self.streaming:
            self.streaming = False

        self.wait_for_answer = True

        step_dict = await self._create()

        spec = AskTextSpec(step_id=step_dict["id"], timeout=self.timeout)

        # In the transcript BEFORE the wait: a reconnect replay must show
        # the question above its answer, not below it.
        chat_context.add(cast("Message", self))

        try:
            res = cast(
                Union[StepDict, None],
                await context.emitter.send_ask_user(
                    step_dict, spec, self.raise_on_timeout
                ),
            )
        except AskSlotBusyError:
            # The refusal happens before send_ask_user's own try/finally, so
            # every teardown below is skipped unless it runs here too. The
            # question step is already created and persisted; a lingering
            # wait_for_answer keeps it rendered as a live prompt.
            self.wait_for_answer = False
            raise

        self.wait_for_answer = False

        return res


class AskFileMessage(AskMessageBase):
    """
    Ask the user to upload a file before continuing.
    If the user does not answer in time (see timeout), a TimeoutError will be raised or None will be returned depending on raise_on_timeout.
    If a project ID is configured, the file will be uploaded to the cloud storage.

    Args:
        content (str): Text displayed above the upload button.
        accept (Union[List[str], Dict[str, List[str]]]): List of mime type to accept like ["text/csv", "application/pdf"] or a dict like {"text/plain": [".txt", ".py"]}.
        max_size_mb (int, optional): Maximum size per file in MB. Maximum value is 100.
        max_files (int, optional): Maximum number of files to upload. Maximum value is 10.
        author (str, optional): The author of the message, this will be used in the UI. Defaults to the assistant name (see config).
        timeout (int, optional): The number of seconds to wait for an answer before raising a TimeoutError.
        raise_on_timeout (bool, optional): Whether to raise a TimeoutError if the user does not answer in time.
        resume (Literal["keep", "delete"], optional): "delete" — the step does not survive a thread resume of a dead session (a live pending ask is untouched). Defaults to "keep".
        anchor (Literal["top", "bottom", "none"], optional): Overrides the `assistant_message_anchor` feature for this ask alone — "top" pins it to the top of the viewport, "bottom" follows it to the end, "none" leaves the view where it is. Defaults to None (the config decides).
    """

    def __init__(
        self,
        content: str,
        accept: Union[List[str], Dict[str, List[str]]],
        max_size_mb=2,
        max_files=1,
        author=config.ui.name,
        type: MessageStepType = "assistant_message",
        timeout=90,
        raise_on_timeout=False,
        resume: Literal["keep", "delete"] = "keep",
        anchor: Optional[Literal["top", "bottom", "none"]] = None,
    ):
        self.content = content
        self.max_size_mb = max_size_mb
        self.max_files = max_files
        self.accept = accept
        self.type = type
        self.author = author
        self.timeout = timeout
        self.raise_on_timeout = raise_on_timeout

        self._apply_resume_policy(resume)
        self._apply_anchor(anchor)

        super().__post_init__()

    async def send(self) -> Union[List[AskFileResponse], None]:
        """
        Sends the message to request a file from the user to the UI and waits for the reply.
        """
        if not self.created_at:
            self.created_at = utc_now()

        if self.streaming:
            self.streaming = False

        if config.code.author_rename:
            self.author = await config.code.author_rename(self.author)

        self.wait_for_answer = True

        step_dict = await self._create()

        spec = AskFileSpec(
            step_id=step_dict["id"],
            accept=self.accept,
            max_size_mb=self.max_size_mb,
            max_files=self.max_files,
            timeout=self.timeout,
        )

        # In the transcript BEFORE the wait: a reconnect replay must show
        # the question above its answer, not below it.
        chat_context.add(cast("Message", self))

        try:
            res = cast(
                Union[List[FileDict], None],
                await context.emitter.send_ask_user(
                    step_dict, spec, self.raise_on_timeout
                ),
            )
        except AskSlotBusyError:
            self.wait_for_answer = False
            raise

        self.wait_for_answer = False

        if res:
            return [
                AskFileResponse(
                    id=r["id"],
                    name=r["name"],
                    path=str(r["path"]),
                    size=r["size"],
                    type=r["type"],
                )
                for r in res
            ]
        else:
            return None


class AskActionMessage(AskMessageBase):
    """
    Ask the user to select an action before continuing.
    If the user does not answer in time (see timeout), a TimeoutError will be raised or None will be returned depending on raise_on_timeout.
    """

    def __init__(
        self,
        content: str,
        actions: List[Action],
        author=config.ui.name,
        timeout=90,
        raise_on_timeout=False,
        resume: Literal["keep", "delete"] = "keep",
        anchor: Optional[Literal["top", "bottom", "none"]] = None,
    ):
        self.content = content
        self.actions = actions
        self.author = author
        self.timeout = timeout
        self.raise_on_timeout = raise_on_timeout

        self._apply_resume_policy(resume)
        self._apply_anchor(anchor)

        super().__post_init__()

    async def send(self) -> Union[AskActionResponse, None]:
        """
        Sends the question to ask to the UI and waits for the reply
        """
        if not self.created_at:
            self.created_at = utc_now()

        if self.streaming:
            self.streaming = False

        if config.code.author_rename:
            self.author = await config.code.author_rename(self.author)

        self.wait_for_answer = True

        step_dict = await self._create()

        action_keys = []

        for action in self.actions:
            action_keys.append(action.id)
            await action.send(for_id=str(step_dict["id"]))

        spec = AskActionSpec(
            step_id=step_dict["id"],
            timeout=self.timeout,
            keys=action_keys,
        )

        try:
            res = cast(
                Union[AskActionResponse, None],
                await context.emitter.send_ask_user(
                    step_dict,
                    spec,
                    self.raise_on_timeout,
                    # The client loses actions on refresh; they are re-emitted
                    # alongside the ask on reconnect.
                    restore_actions=[action.to_dict() for action in self.actions],
                ),
            )
        except AskSlotBusyError:
            # The buttons were already sent above. Without this the refusal
            # would leave them clickable forever, wired to an ask that never
            # existed. Content is left as the question: nothing timed out.
            for action in self.actions:
                await action.remove()
            self.wait_for_answer = False
            await self.update()
            raise

        for action in self.actions:
            await action.remove()
        if res is None:
            self.content = "Timed out: no action was taken"
        else:
            # The wire omits defaults; a label of "" is an absent key.
            self.content = f"**Selected:** {res.get('label', '')}"

        self.wait_for_answer = False

        await self.update()

        return res


class AskElementMessage(AskMessageBase):
    """Ask the user to submit a custom element."""

    def __init__(
        self,
        content: str,
        element: CustomElement,
        author=config.ui.name,
        timeout=90,
        raise_on_timeout=False,
        resume: Literal["keep", "delete"] = "keep",
        anchor: Optional[Literal["top", "bottom", "none"]] = None,
    ):
        self.content = content
        self.element = element
        self.author = author
        self.timeout = timeout
        self.raise_on_timeout = raise_on_timeout

        self._apply_resume_policy(resume)
        self._apply_anchor(anchor)

        super().__post_init__()

    async def send(self) -> Union[AskElementResponse, None]:
        """Send the custom element to the UI and wait for the reply."""
        if not self.created_at:
            self.created_at = utc_now()

        if self.streaming:
            self.streaming = False

        if config.code.author_rename:
            self.author = await config.code.author_rename(self.author)

        self.wait_for_answer = True

        step_dict = await self._create()

        await self.element.send(for_id=str(step_dict["id"]))

        spec = AskElementSpec(
            step_id=step_dict["id"],
            timeout=self.timeout,
            element_id=self.element.id,
        )

        try:
            res = cast(
                Union[AskElementResponse, None],
                await context.emitter.send_ask_user(
                    step_dict,
                    spec,
                    self.raise_on_timeout,
                    # The client loses the element on refresh; it is re-emitted
                    # alongside the ask on reconnect. A snapshot on purpose:
                    # the form the user saw is the form to put back.
                    restore_element=self.element.to_dict(),
                ),
            )
        except AskSlotBusyError:
            # The element was already sent above; the refusal would orphan
            # it in the UI. Content stays the question — nothing timed out.
            await self.element.remove()
            self.wait_for_answer = False
            await self.update()
            raise

        await self.element.remove()

        if res is None:
            self.content = "Timed out"
        elif res.get("submitted"):
            self.content = "Thanks for submitting"
        else:
            self.content = "Cancelled"

        self.wait_for_answer = False

        await self.update()

        return res
