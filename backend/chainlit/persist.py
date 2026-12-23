"""What ``cl.*`` writes down, when there is somewhere to write it.

The counterpart of ``chainlit.emitter``: that module produces frames, this
one produces rows. Every function reads the current session's writer and
does nothing when there is none -- an application without a database is the
default Chainlit has always had, and its ``Message.send()`` must cost
nothing extra.

Nothing here awaits the database. The writer batches and orders; the
callers keep running. The exception is ``open_thread``, which has to know
the user's row id before it can attribute the thread, and says so.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping, Optional, Sequence, Union

import msgspec

from chainlit.context import context
from chainlit.logger import logger
from chainlit.persistence.records import (
    ARTIFACT_STEP_KEY,
    STEP_ACTIONS_KEY,
    USER_NAMED_META_KEY,
    ElementRecord,
    StepRecord,
    ThreadPatch,
)
from chainlit.persistence.storage.disposition import content_disposition, element_mime
from chainlit.persistence.writer import (
    DeleteElement,
    DeleteStep,
    PatchStep,
    PatchThread,
    SaveStep,
    SessionWriter,
)
from chainlit.ws.agent_runs import AGENT_RUNS_META_KEY, agent_runs_meta
from chainlit.ws.artifacts import ARTIFACTS_META_KEY, artifacts_meta
from chainlit.ws.composer import COMPOSER_META_KEY, composer_meta
from chainlit.ws.sidebar import SIDEBAR_META_KEY, sidebar_meta

if TYPE_CHECKING:
    from chainlit.ws.session import Session, TranscriptEntry

__all__ = [
    "ARTIFACT_STEP_KEY",
    "ENGINE_METADATA_KEYS",
    "STEP_ACTIONS_KEY",
    "delete_element",
    "delete_step",
    "drop_elements",
    "jsonable",
    "open_thread",
    "patch_agent_runs",
    "patch_artifacts",
    "patch_composer",
    "patch_sidebar",
    "save_actions",
    "save_element",
    "save_step",
    "split_engine_metadata",
    "split_step_actions",
    "strip_artifact_mark",
    "writer_of",
]

# Thread metadata keys the engine owns. They share the row's ``metadata``
# with whatever the application put in ``user_session``, and they must never
# cross that line in either direction: ``thread_state`` writes them from the
# engine's own state and not from ``session.state``, ``split_engine_metadata``
# takes them out before a resume hands the rest to the application, and the
# share route keeps them off a public thread. One set, three readers.
ENGINE_METADATA_KEYS = frozenset(
    {
        SIDEBAR_META_KEY,
        COMPOSER_META_KEY,
        ARTIFACTS_META_KEY,
        AGENT_RUNS_META_KEY,
        USER_NAMED_META_KEY,
    }
)

# State keys that describe a live session, never a thread. ``transit`` is a
# hand-off between two sessions and would resurrect on every resume; the
# rest are mirrors of the session the accessor keeps for the app's
# convenience, and the conversation log, which is the steps table's job.
# The engine's own keys join them so an application writing one into
# ``user_session`` cannot shadow the engine's record.
_VOLATILE_STATE = (
    frozenset({"transit_message", "__chat_messages", "id", "user", "env"})
    | ENGINE_METADATA_KEYS
)


def split_engine_metadata(
    metadata: Optional[Mapping[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A stored thread's metadata as ``(engine's, application's)``.

    The one place the line is drawn on the way *in*: ``_resume`` reads the
    first half itself and hands only the second to ``session.state``, the
    hooks and the snapshot.
    """
    engine: dict[str, Any] = {}
    app: dict[str, Any] = {}
    for key, value in (metadata or {}).items():
        (engine if key in ENGINE_METADATA_KEYS else app)[key] = value
    return engine, app


def writer_of(session: Optional["Session"] = None) -> Optional[SessionWriter]:
    """The writer of the current (or given) session, if it has a database."""
    if session is None:
        session = context.session
    writer = session.writer
    return writer if isinstance(writer, SessionWriter) else None


def save_step(step: Mapping[str, Any]) -> None:
    """Queue a step dict as it stands. Fields it does not carry are kept."""
    writer = writer_of()
    if writer is None:
        return
    record = msgspec.convert(_stripped(step), StepRecord)
    writer.submit(SaveStep(record))


def save_actions(entries: Sequence["TranscriptEntry"]) -> None:
    """Write down the buttons of each step whose row of buttons changed.

    The whole row, under one key, as one merge: two buttons are two
    elements of one list, and a list patched element by element across two
    tabs is a list nobody wrote. An empty row deletes the key rather than
    storing ``[]``, so a message whose buttons were all taken away reads
    back exactly as one that never had any.
    """
    writer = writer_of()
    if writer is None:
        return
    for entry in entries:
        row = [msgspec.to_builtins(action) for action in entry.actions]
        writer.submit(PatchStep(entry.step.id, {STEP_ACTIONS_KEY: row or None}))


def split_step_actions(
    metadata: Optional[Mapping[str, Any]],
) -> tuple[list[Any], Optional[dict[str, Any]]]:
    """A stored step's metadata as ``(its buttons, the application's rest)``.

    The step-level twin of ``split_engine_metadata``, and every reader of a
    stored step goes through it: the replay takes the first half, and the
    hooks, the snapshot and a shared link see only the second.
    """
    if not metadata or STEP_ACTIONS_KEY not in metadata:
        return [], dict(metadata) if metadata is not None else None
    rest = {k: v for k, v in metadata.items() if k != STEP_ACTIONS_KEY}
    row = metadata[STEP_ACTIONS_KEY]
    return (list(row) if isinstance(row, list) else []), rest


def strip_artifact_mark(
    metadata: Optional[Mapping[str, Any]],
) -> Optional[dict[str, Any]]:
    """A stored step's metadata without the card mark, for every reader.

    The mark says nothing a reader may act on: the replay learns which step
    is a card from the tree (``ArtifactsState.card_steps``), and the hooks,
    the snapshot and a shared link have no use for it.
    """
    if metadata is None:
        return None
    return {k: v for k, v in metadata.items() if k != ARTIFACT_STEP_KEY}


def delete_step(step_id: str) -> None:
    writer = writer_of()
    if writer is not None:
        writer.submit(DeleteStep(step_id))


def save_element(
    element: Mapping[str, Any],
    *,
    path: Optional[str] = None,
    content: Optional[Union[bytes, str]] = None,
) -> None:
    """Queue an element, uploading its blob first when there is somewhere to.

    The upload is handed to the writer as a callable and runs only once the
    writer decides the element is going to be written at all -- a session
    that never interacts uploads nothing. The storage client settles
    ``url`` and ``objectKey``; without one the row is written as given.
    """
    writer = writer_of()
    if writer is None:
        return
    record = msgspec.convert(_stripped(element), ElementRecord)
    storage = writer.persistence.storage
    if storage is None or (path is None and content is None):
        writer.submit_element(record)
        return

    async def upload() -> Optional[ElementRecord]:
        data: Union[bytes, str]
        if path is not None:
            data = await asyncio.to_thread(Path(path).read_bytes)
        else:
            assert content is not None
            data = content
        owner = getattr(context.session.user, "identifier", None) or "unknown"
        object_key = f"{owner}/{record.id}" + (f"/{record.name}" if record.name else "")
        # The disposition is written onto the object, not only into the
        # response the element route builds: a presigned url serves the blob
        # straight out of the bucket, and what it carries is the object's own
        # header. An xlsx fetched that way without one opens as a tab of XML.
        mime = element_mime(record)
        uploaded = await storage.upload_file(
            object_key=object_key,
            data=data,
            mime=mime,
            overwrite=True,
            content_disposition=content_disposition(record.name, mime),
        )
        if not uploaded:
            raise ValueError(f"Storage refused the blob of element {record.id}")
        return msgspec.structs.replace(
            record,
            url=uploaded.get("url", record.url),
            object_key=uploaded.get("object_key", record.object_key),
        )

    writer.submit_element(record, upload)


def delete_element(element_id: str, thread_id: Optional[str] = None) -> None:
    writer = writer_of()
    if writer is not None:
        writer.submit(DeleteElement(element_id, thread_id))


def drop_elements(session: "Session", element_ids: Sequence[str]) -> None:
    """Delete the rows of elements nothing in the session is showing any more.

    The panel's half of ``element.remove``: a card taken off the screen whose
    row survives is a card the next cold resume puts back. The caller has
    already asked the slot whether its elements were rows; nothing here
    second-guesses that from the id.
    """
    writer = writer_of(session)
    if writer is None:
        return
    for element_id in element_ids:
        writer.submit(DeleteElement(element_id, session.thread_id))


def patch_sidebar(session: "Session") -> None:
    """Write down what the element panel is, as one metadata patch.

    Submitted *after* the deletes of the same mutation, so the queue orders
    those. The rows are a different matter: an element with a blob -- and a
    custom element's props are one -- is written only once its upload
    finishes, so the record can name a row that lands a moment later. That
    window is harmless (``state_from_meta`` drops an id with no row, and the
    row is there long before anybody resumes); what the writer does guard
    is the other order, a delete overtaking the save it should undo.

    Only structural moves reach here -- filling a slot, closing one, clearing
    the panel, and the user closing a tab. ``hide``, ``show`` and ``activate``
    do not: a click must not cost a database write, and a ``visible`` lost to
    a crash costs the user one tap on the panel's handle.

    The patch merges by key, so naming ``__sidebar`` alone is enough and the
    rest of the thread's metadata is left where it is.
    """
    writer = writer_of(session)
    if writer is None or not session.thread_id:
        return
    writer.submit(
        PatchThread(
            session.thread_id,
            ThreadPatch(metadata={SIDEBAR_META_KEY: sidebar_meta(session.sidebar)}),
        )
    )


def patch_composer(session: "Session") -> None:
    """Write down what the composer says, as one metadata patch.

    Immediate, like ``patch_sidebar``, and for the same reason: ``thread_state``
    carries it on every later ``PatchThread`` too, but a session that dies
    between ``cl.Composer.set`` and its next patch would otherwise resume
    with the translation over a field the application had explained. The
    default composer is written as ``None``, which deletes the key.
    """
    writer = writer_of(session)
    if writer is None or not session.thread_id:
        return
    writer.submit(
        PatchThread(
            session.thread_id,
            ThreadPatch(metadata={COMPOSER_META_KEY: composer_meta(session.composer)}),
        )
    )


def patch_artifacts(session: "Session") -> None:
    """Write down the topics and artifacts, as one metadata patch.

    On every mutation, the user's choice of address included -- unlike the
    panel's ``activate``. The address is what the next message is about, and
    a crash that put it back on yesterday's topic would give the agent
    the wrong hint for the user's next sentence. An empty tree is
    written as ``None``, which deletes the key.
    """
    writer = writer_of(session)
    if writer is None or not session.thread_id:
        return
    writer.submit(
        PatchThread(
            session.thread_id,
            ThreadPatch(
                metadata={ARTIFACTS_META_KEY: artifacts_meta(session.artifacts)}
            ),
        )
    )


def patch_agent_runs(session: "Session") -> None:
    """Write down what the thread knows of its Agent Server runs, as one patch.

    Immediate on the moves that matter -- a run started, a run finished, a
    run waiting on a person -- and not on every frame: the cursor moves with
    the stream and is carried by ``thread_state`` on the session's next
    patch, which a release always makes. ``None`` deletes the key.
    """
    writer = writer_of(session)
    if writer is None or not session.thread_id:
        return
    writer.submit(
        PatchThread(
            session.thread_id,
            ThreadPatch(
                metadata={AGENT_RUNS_META_KEY: agent_runs_meta(session.agent_runs)}
            ),
        )
    )


#: The name of a thread whose first interaction said nothing in words (a
#: photo on its own) until the application names it (``name_thread``).
UNTITLED = "…"


async def open_thread(session: "Session", name: str, *, announce: bool = True) -> None:
    """The thread's first interaction: name the row, then release the writes.

    The one place the wire and the database meet on purpose. The client is
    told first, so a session with no database still learns its thread id;
    the row is attributed and the gate opens after, behind the patch that
    creates it -- steps queued before this moment are waiting for exactly
    that row. ``announce=False`` records the interaction without the frame,
    for the one caller that runs before ``session.ready`` may go out.

    With a database the frame goes out only once the row is written: the
    client answers it by fetching the thread list, and a frame ahead of the
    row left the new thread out of the history until a reload.
    """
    from chainlit.emitter import Emitter

    # An empty name would read as "not opened yet" (``first_interaction`` is
    # tested for truth everywhere) and the client ignores it, so the thread
    # would be opened again by the next click, under that button's label.
    name = " ".join(name.split()) or UNTITLED
    session.first_interaction = name
    writer = writer_of(session)
    if writer is None or not session.thread_id:
        if announce:
            Emitter(session).first_interaction(name)
        return

    user_id: Optional[str] = None
    identifier = getattr(session.user, "identifier", None)
    if identifier:
        try:
            async with writer.persistence.uow() as unit:
                user = await unit.users.get_by_identifier(identifier)
            user_id = user.id if user is not None else None
        except Exception:
            logger.exception(
                "Could not attribute thread %s to its user", session.thread_id
            )

    writer.open_gate(
        PatchThread(
            session.thread_id,
            ThreadPatch(
                name=name,
                user_id=user_id,
                user_identifier=identifier,
                metadata=thread_state(session),
                parent_thread_id=session.parent_thread_id,
            ),
        )
    )
    if announce:
        await writer.written()
        Emitter(session).first_interaction(name)


async def name_thread(name: str, session: Optional["Session"] = None) -> None:
    """Name the thread by its subject: the application knows it, the engine
    only guesses it from the first interaction.

    A thread not opened yet is opened under this name. An opened one is
    renamed: the row first, then ``thread.renamed``, which the client
    applies to its history row in place -- no refetch, so the pages it has
    loaded stay loaded. A blank name changes nothing, and neither
    does any name once the person has renamed the thread themselves
    (``USER_NAMED_META_KEY``): their word on the subject wins.
    """
    from chainlit.emitter import Emitter

    if session is None:
        session = context.session
    name = " ".join(name.split())
    if not name:
        return
    if not session.first_interaction:
        await open_thread(session, name)
        return
    writer = writer_of(session)
    if writer is None and _has_database():
        # A database and no writer: the session was torn down (a new chat,
        # a closed detached scope) under a task that outlived it. Say so --
        # silence here once lost names for good; the caller should enter
        # the thread anew (``cl.host.in_thread``) from a fresh context.
        logger.warning(
            "name_thread: session %s has no writer for thread %s; name %r dropped",
            session.id,
            session.thread_id,
            name,
        )
        return
    if writer is not None and session.thread_id:
        if await _named_by_user(writer, session.thread_id):
            return
        writer.submit(PatchThread(session.thread_id, ThreadPatch(name=name)))
        await writer.written()
    Emitter(session).thread_renamed(name)


def _has_database() -> bool:
    from chainlit.runner import _current

    return _current is not None and _current.persistence is not None


async def _named_by_user(writer: SessionWriter, thread_id: str) -> bool:
    """Whether the person has renamed the thread themselves. Read from the
    row, not the session: the rename is an HTTP call that reaches no
    session, and a detached one is built from the row anyway."""
    try:
        async with writer.persistence.uow() as unit:
            record = await unit.threads.fetch(thread_id)
    except Exception:
        logger.exception("Could not read thread %s before renaming it", thread_id)
        return False
    return bool(record is not None and record.metadata.get(USER_NAMED_META_KEY))


def thread_state(session: "Session") -> dict[str, Any]:
    """The session state as the thread remembers it across a resume."""
    from chainlit.config import config

    state = {k: v for k, v in session.state.items() if k not in _VOLATILE_STATE}
    state["chat_profile"] = session.chat_profile
    state["client_type"] = session.client_type
    state["device"] = session.device
    state["env"] = dict(session.user_env) if config.project.persist_user_env else {}
    # After the filter rather than through it, so the panel's own record
    # wins over an application key of the same name. Every existing
    # ``PatchThread`` site carries it from here -- the ``open_thread``
    # prelude, the disconnect, the release -- which is what makes the
    # immediate patches of ``patch_sidebar`` insurance rather than the only
    # record.
    state[SIDEBAR_META_KEY] = sidebar_meta(session.sidebar)
    state[COMPOSER_META_KEY] = composer_meta(session.composer)
    state[ARTIFACTS_META_KEY] = artifacts_meta(session.artifacts)
    state[AGENT_RUNS_META_KEY] = agent_runs_meta(session.agent_runs)
    return jsonable(state)


def jsonable(value: Mapping[str, Any]) -> dict[str, Any]:
    """Drop what JSON cannot carry rather than fail the whole write.

    Round-tripped through msgspec key by key: what survives is plain JSON
    data, never an object msgspec happens to know how to encode but the
    database driver does not.
    """
    return {
        k: msgspec.json.decode(msgspec.json.encode(v))
        for k, v in value.items()
        if _encodable(v)
    }


def _encodable(value: Any) -> bool:
    try:
        msgspec.json.encode(value)
    except TypeError, msgspec.EncodeError:
        return False
    return True


def _stripped(payload: Mapping[str, Any]) -> dict[str, Any]:
    """The dict without the keys that are transient or wire-only."""
    return {k: v for k, v in payload.items() if k not in ("wait", "steps")}
