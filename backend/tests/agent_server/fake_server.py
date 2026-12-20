"""A scripted Agent Server: the HTTP surface ``langgraph-sdk`` 0.4 speaks, and nothing else.

What the engine has to survive -- a stream that drops, a run that goes
quiet, a gap, a drain back to the queue, a cancel, a webhook that comes
twice -- is awkward to provoke on a real server and impossible to provoke
on cue. Here a run is a *script*: a list of steps the test writes, played
by a task of the server's own, independent of who is reading. That
independence is the point: like the real server, the run goes on while
nobody listens, keeps its events, and replays them to a join that names
the last one it saw.

Shaped after what ``langgraph dev`` 0.20.4 actually sends, captured with
the live graphs in ``live/`` (see ``test_live.py``):

- ``metadata`` first (``run_id``, ``attempt``), ``end`` last with the
  run's status; an error is an ``error`` frame then ``end``;
- an interrupt is ``updates`` with ``__interrupt__`` and the run ends
  ``success`` -- the *thread* is interrupted, the run is not;
- a cancel is ``error`` (``UserInterrupt``, the reason as message) then
  ``end`` ``interrupted``; the run row keeps ``cancel_reason``, and
  ``reason=taken`` makes it ``"taken: ..."``;
- a join without ``Last-Event-ID`` of an ended run sends ``end`` only, with
  ``-`` replays everything;
- the webhook body is the run row plus ``values`` (and ``error``).

No ``Location`` header by default, so the SDK does not reconnect on its own
and a drop reaches the engine, whose rejoin is what is under test.

Run in a thread with uvicorn (``FakeAgentServer.start()``); the test talks
to ``server.url``.
"""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Callable, Dict, List, Optional, Sequence, Union
from urllib.parse import parse_qs

import httpx
import uvicorn

# ------------------------------------------------------------------- steps


@dataclass
class Emit:
    """One frame on the run's stream."""

    event: str
    data: Any


@dataclass
class Say:
    """An AI message from node ``node``: ``updates`` on the stream, and into the values."""

    text: str
    id: str
    node: str = "agent"


@dataclass
class AskMany:
    """Several ``interrupt()`` in one superstep: one ``updates`` frame with all of them."""

    items: Dict[str, Any]


@dataclass
class Ask:
    """``interrupt(value)``: ``updates`` with ``__interrupt__``; the thread waits."""

    value: Any
    id: str = field(default_factory=lambda: uuid.uuid4().hex)


@dataclass
class Sleep:
    seconds: float


@dataclass
class Drop:
    """Cut every stream reading the run now, without an ``end``. The run goes on."""


@dataclass
class Checkpoint:
    """A checkpoint written: the history moves, and with it the 'last checkpoint' clock."""


@dataclass
class Status:
    """Set the run's status without a frame -- ``pending`` is a drain back to the queue."""

    status: str


@dataclass
class Hang:
    """Do nothing until cancelled. A run that went silent."""


@dataclass
class Fail:
    message: str = "boom"


@dataclass
class WaitFor:
    """Wait until the test sets ``event``: the run moves on the test's cue, not a clock's."""

    event: threading.Event


Step = Union[
    Emit, Say, Ask, AskMany, Sleep, Drop, Checkpoint, Status, Hang, Fail, WaitFor
]
Script = Callable[["FakeRun"], Sequence[Step]]


def _now() -> str:
    return datetime.now(UTC).isoformat()


def human_text(payload: Optional[Dict[str, Any]]) -> str:
    messages = (payload or {}).get("messages") or []
    for message in reversed(messages):
        if isinstance(message, dict) and message.get("type") in ("human", "user"):
            return str(message.get("content") or "")
    return ""


# --------------------------------------------------------------- the model


@dataclass
class Request:
    method: str
    path: str
    query: Dict[str, str]
    body: Any
    headers: Dict[str, str]


@dataclass
class FakeThread:
    thread_id: str
    metadata: Dict[str, Any]
    values: Dict[str, Any] = field(default_factory=lambda: {"messages": []})
    interrupts: List[Dict[str, Any]] = field(default_factory=list)
    history: List[Dict[str, Any]] = field(default_factory=list)

    def checkpoint(self) -> None:
        self.history.insert(
            0,
            {
                "checkpoint_id": str(uuid.uuid4()),
                "created_at": _now(),
                "values": json.loads(json.dumps(self.values)),
                "interrupts": list(self.interrupts),
                "next": [],
                "tasks": [],
                "metadata": {},
            },
        )


@dataclass
class FakeRun:
    run_id: str
    thread_id: str
    assistant_id: str
    body: Dict[str, Any]
    status: str = "pending"
    cancel_reason: Optional[str] = None
    error: Optional[Dict[str, Any]] = None
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    events: List[tuple] = field(default_factory=list)
    ended: bool = False
    task: Optional[asyncio.Task] = None
    changed: Optional[asyncio.Condition] = None
    drops: int = 0

    @property
    def input_text(self) -> str:
        return human_text(self.body.get("input"))

    @property
    def metadata(self) -> Dict[str, Any]:
        return dict(self.body.get("metadata") or {})

    @property
    def context(self) -> Dict[str, Any]:
        return dict(self.body.get("context") or {})

    def row(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "thread_id": self.thread_id,
            "assistant_id": self.assistant_id,
            "status": self.status,
            "cancel_reason": self.cancel_reason,
            "metadata": self.metadata,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "multitask_strategy": self.body.get("multitask_strategy"),
            "kwargs": {},
        }


class FakeAgentServer:
    """The server. ``script`` decides what each run does; the default says ``hello, <text>``."""

    def __init__(
        self,
        script: Optional[Script] = None,
        *,
        reconnect_location: bool = False,
    ) -> None:
        self.script: Script = script or (
            lambda run: [Say(f"hello, {run.input_text}", id=f"m-{run.run_id}")]
        )
        self.reconnect_location = reconnect_location
        self.threads: Dict[str, FakeThread] = {}
        self.runs: Dict[str, FakeRun] = {}
        self.requests: List[Request] = []
        self.webhooks: List[Dict[str, Any]] = []
        self.webhook_headers: Dict[str, str] = {}
        self._seq = 0
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._server: Optional[uvicorn.Server] = None
        self._thread: Optional[threading.Thread] = None
        self.port = 0

    # --------------------------------------------------------------- running

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "FakeAgentServer":
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        config = uvicorn.Config(
            self.app,
            log_level="warning",
            lifespan="off",
            interface="asgi3",
            timeout_graceful_shutdown=1,
        )
        self._server = uvicorn.Server(config)

        def serve() -> None:
            loop = asyncio.new_event_loop()
            self._loop = loop
            loop.run_until_complete(self._server.serve(sockets=[sock]))  # type: ignore[union-attr]

        self._thread = threading.Thread(target=serve, daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 5
        while not (self._server.started and self._loop):
            if time.monotonic() > deadline:
                raise RuntimeError("the fake Agent Server did not start")
            time.sleep(0.01)
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(5)

    def call(self, fn: Callable[[], Any]) -> Any:
        """Run ``fn`` on the server's loop and wait for it (a test poking at a run)."""
        assert self._loop is not None

        async def wrapped() -> Any:
            result = fn()
            if asyncio.iscoroutine(result):
                result = await result
            return result

        return asyncio.run_coroutine_threadsafe(wrapped(), self._loop).result(5)

    def run_ids(self) -> List[str]:
        return list(self.runs)

    def seen(self, method: str, suffix: str) -> List[Request]:
        """The requests made so far whose path ends in ``suffix``."""
        return [
            r for r in self.requests if r.method == method and r.path.endswith(suffix)
        ]

    def wait_for(self, predicate: Callable[[], bool], timeout: float = 10.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.02)
        raise AssertionError("the fake Agent Server never got there")

    # ------------------------------------------------------------------ ASGI

    async def app(self, scope: Dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        method = scope["method"]
        path = scope["path"]
        query = {k: v[-1] for k, v in parse_qs(scope["query_string"].decode()).items()}
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        payload = json.loads(body) if body else None
        self.requests.append(Request(method, path, query, payload, headers))
        parts = [p for p in path.split("/") if p]
        try:
            await self._route(method, parts, query, headers, payload, send)
        except _HTTPError as error:
            await _json(send, error.status, {"detail": error.detail})

    async def _route(
        self,
        method: str,
        parts: List[str],
        query: Dict[str, str],
        headers: Dict[str, str],
        payload: Any,
        send: Any,
    ) -> None:
        match method, parts:
            case "POST", ["threads"]:
                return await _json(send, 200, self._create_thread(payload or {}))
            case "GET", ["threads", tid]:
                thread = self._thread_of(tid)
                status = "interrupted" if thread.interrupts else "idle"
                return await _json(
                    send,
                    200,
                    {"thread_id": tid, "status": status, "metadata": thread.metadata},
                )
            case "GET", ["threads", tid, "state"]:
                thread = self._thread_of(tid)
                return await _json(
                    send,
                    200,
                    {
                        "values": thread.values,
                        "interrupts": thread.interrupts,
                        "next": [],
                        "tasks": [],
                        "checkpoint": {},
                        "metadata": {},
                        "created_at": thread.history[0]["created_at"]
                        if thread.history
                        else None,
                    },
                )
            case "POST", ["threads", tid, "history"]:
                thread = self._thread_of(tid)
                limit = int((payload or {}).get("limit") or 10)
                return await _json(send, 200, thread.history[:limit])
            case "POST", ["runs", "stream"]:
                # Stateless: a thread of its own for the run, gone with it
                # on the real server (``on_completion="delete"``).
                tid = self._create_thread({})["thread_id"]
                run = self._create_run(tid, payload or {})
                return await self._stream(send, run, None, created=True)
            case "POST", ["threads", tid, "runs", "stream"]:
                run = self._create_run(tid, payload or {})
                return await self._stream(send, run, None, created=True)
            case "GET", ["threads", tid, "runs", rid]:
                return await _json(send, 200, self._run_of(tid, rid).row())
            case "GET", ["threads", tid, "runs", rid, "stream"]:
                run = self._run_of(tid, rid)
                return await self._stream(send, run, headers.get("last-event-id"))
            case "POST", ["threads", tid, "runs", rid, "cancel"]:
                run = self._run_of(tid, rid)
                if run.ended:
                    raise _HTTPError(409, "run already ended")
                taken = query.get("reason") == "taken"
                await self._cancel(run, taken=taken)
                return await _json(send, 202, None)
            case "POST", ["assistants", "search"]:
                graph_id = (payload or {}).get("graph_id")
                return await _json(
                    send,
                    200,
                    [
                        {
                            "assistant_id": str(
                                uuid.uuid5(uuid.NAMESPACE_DNS, graph_id or "")
                            )
                        }
                    ],
                )
            case "GET", ["assistants", aid, "schemas"]:
                # As 0.20 does: an assistant id, never a graph name.
                try:
                    uuid.UUID(aid)
                except ValueError:
                    raise _HTTPError(422, f"{aid} is not an assistant id") from None
                return await _json(
                    send,
                    200,
                    {
                        "context_schema": {
                            "properties": {
                                "thread_id": {},
                                "user_identifier": {},
                                "grant": {},
                            }
                        }
                    },
                )
        raise _HTTPError(404, f"no route {method} /{'/'.join(parts)}")

    # ---------------------------------------------------------------- model

    def _thread_of(self, tid: str) -> FakeThread:
        if tid not in self.threads:
            raise _HTTPError(404, f"thread {tid} not found")
        return self.threads[tid]

    def _run_of(self, tid: str, rid: str) -> FakeRun:
        run = self.runs.get(rid)
        if run is None or run.thread_id != tid:
            raise _HTTPError(404, f"run {rid} not found")
        return run

    def _create_thread(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        tid = payload.get("thread_id") or str(uuid.uuid4())
        if tid not in self.threads:
            self.threads[tid] = FakeThread(tid, dict(payload.get("metadata") or {}))
        elif payload.get("if_exists") != "do_nothing":
            raise _HTTPError(409, "thread exists")
        return {"thread_id": tid, "metadata": self.threads[tid].metadata}

    def _create_run(self, tid: str, body: Dict[str, Any]) -> FakeRun:
        thread = self._thread_of(tid)
        busy = [r for r in self.runs.values() if r.thread_id == tid and not r.ended]
        strategy = body.get("multitask_strategy") or "reject"
        if busy and strategy == "reject":
            raise _HTTPError(409, "thread is busy")
        run = FakeRun(
            run_id=str(uuid.uuid4()),
            thread_id=tid,
            assistant_id=str(body.get("assistant_id")),
            body=body,
            changed=asyncio.Condition(),
        )
        self.runs[run.run_id] = run
        if body.get("input"):
            messages = (body["input"] or {}).get("messages") or []
            thread.values.setdefault("messages", []).extend(
                {**m, "id": m.get("id") or str(uuid.uuid4())} for m in messages
            )
        if body.get("command") and body["command"].get("resume") is not None:
            thread.interrupts = []
        run.task = asyncio.create_task(self._play(run, thread))
        return run

    async def _push(self, run: FakeRun, event: str, data: Any) -> None:
        self._seq += 1
        assert run.changed is not None
        async with run.changed:
            run.events.append((f"{self._seq}-0", event, data))
            run.updated_at = _now()
            run.changed.notify_all()

    async def _play(self, run: FakeRun, thread: FakeThread) -> None:
        try:
            run.status = "running"
            await self._push(run, "metadata", {"run_id": run.run_id, "attempt": 1})
            thread.checkpoint()
            for step in self.script(run):
                await self._step(run, thread, step)
            if run.ended:
                return
            await self._end(run, thread, "success")
        except asyncio.CancelledError:
            pass
        except _RunFailed as failed:
            run.error = {"error": "RuntimeError", "message": failed.message}
            await self._push(run, "error", run.error)
            await self._end(run, thread, "error")

    async def _step(self, run: FakeRun, thread: FakeThread, step: Step) -> None:
        match step:
            case Emit(event=event, data=data):
                await self._push(run, event, data)
            case Say(text=text, id=mid, node=node):
                message = {
                    "type": "ai",
                    "content": text,
                    "id": mid,
                    "tool_calls": [],
                }
                thread.values.setdefault("messages", []).append(message)
                await self._push(run, "updates", {node: {"messages": [message]}})
            case AskMany(items=items):
                thread.interrupts = [{"id": k, "value": v} for k, v in items.items()]
                await self._push(
                    run, "updates", {"__interrupt__": list(thread.interrupts)}
                )
            case Ask(value=value, id=iid):
                thread.interrupts = [{"id": iid, "value": value}]
                await self._push(
                    run, "updates", {"__interrupt__": [{"id": iid, "value": value}]}
                )
            case Sleep(seconds=seconds):
                await asyncio.sleep(seconds)
            case Drop():
                assert run.changed is not None
                async with run.changed:
                    run.drops += 1
                    run.changed.notify_all()
            case Checkpoint():
                thread.checkpoint()
            case Status(status=status):
                run.status = status
                run.updated_at = _now()
            case Hang():
                await asyncio.Event().wait()
            case Fail(message=message):
                raise _RunFailed(message)
            case WaitFor(event=event):
                while not event.is_set():
                    await asyncio.sleep(0.02)

    async def _end(self, run: FakeRun, thread: FakeThread, status: str) -> None:
        run.status = status
        run.ended = True
        thread.checkpoint()
        await self._push(run, "end", {"run_id": run.run_id, "status": status})
        if run.body.get("webhook"):
            asyncio.create_task(self._webhook(run, thread))

    async def _cancel(self, run: FakeRun, *, taken: bool) -> None:
        reason = (
            "taken: input absorbed for steering via POST /threads/{thread_id}/runs/{run_id}/cancel"
            if taken
            else "interrupt requested via POST /threads/{thread_id}/runs/{run_id}/cancel"
        )
        run.cancel_reason = reason
        if run.task is not None:
            run.task.cancel()
        await self._push(run, "error", {"error": "UserInterrupt", "message": reason})
        await self._end(run, self.threads[run.thread_id], "interrupted")

    def webhook_body(self, run: FakeRun) -> Dict[str, Any]:
        body = {**run.row(), "values": self.threads[run.thread_id].values}
        if run.error:
            body["error"] = run.error
        return body

    async def _webhook(self, run: FakeRun, thread: FakeThread) -> None:
        body = self.webhook_body(run)
        self.webhooks.append(body)
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(
                    run.body["webhook"], json=body, headers=self.webhook_headers
                )
        except httpx.HTTPError:
            pass

    # ---------------------------------------------------------------- stream

    async def _stream(
        self,
        send: Any,
        run: FakeRun,
        last_event_id: Optional[str],
        *,
        created: bool = False,
    ) -> None:
        headers = [(b"content-type", b"text/event-stream")]
        location = f"/threads/{run.thread_id}/runs/{run.run_id}"
        if created:
            headers.append((b"content-location", location.encode()))
        if self.reconnect_location:
            headers.append((b"location", f"{location}/stream".encode()))
        await send({"type": "http.response.start", "status": 200, "headers": headers})

        if created or last_event_id == "-":
            index = 0
        elif last_event_id:
            ids = [e[0] for e in run.events]
            index = ids.index(last_event_id) + 1 if last_event_id in ids else 0
        else:
            index = len(run.events) if not run.ended else len(run.events) - 1
        drops = run.drops
        assert run.changed is not None
        while True:
            async with run.changed:
                while index >= len(run.events) and run.drops == drops:
                    await run.changed.wait()
                if run.drops != drops and index >= len(run.events):
                    break
                batch = run.events[index:]
                index = len(run.events)
                dropped = run.drops != drops
            for event_id, event, data in batch:
                chunk = f"event: {event}\ndata: {json.dumps(data)}\nid: {event_id}\n\n"
                await send(
                    {
                        "type": "http.response.body",
                        "body": chunk.encode(),
                        "more_body": True,
                    }
                )
                if event == "end":
                    await send({"type": "http.response.body", "body": b""})
                    return
            if dropped:
                break
        await send({"type": "http.response.body", "body": b""})


class _HTTPError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        self.status = status
        self.detail = detail


class _RunFailed(Exception):
    def __init__(self, message: str) -> None:
        self.message = message


async def _json(send: Any, status: int, body: Any) -> None:
    data = json.dumps(body).encode() if body is not None else b"{}"
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json")],
        }
    )
    await send({"type": "http.response.body", "body": data})
