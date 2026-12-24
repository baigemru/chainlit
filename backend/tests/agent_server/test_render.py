"""``Renderer``: what a run's frames become in the conversation, without a server.

Driven over a real ``Session`` and asserted on what it queued for the
socket and what it holds (``session.artifacts``) -- the same two things a
person and a resume see.
"""

from __future__ import annotations

from typing import Any, List

import pytest
import pytest_asyncio

import chainlit as cl
from chainlit.agent_server.graph import message_step_id
from chainlit.agent_server.render import Renderer, interrupts_of_state
from chainlit.protocol.server import StepUpdate, StepUpsert
from chainlit.ws.session import Session
from tests.conftest import bind_context

pytestmark = pytest.mark.usefixtures("test_config")


@pytest_asyncio.fixture
async def ctx(session: Session) -> Any:
    async with bind_context(session) as bound:
        yield bound


@pytest.fixture
def renderer(session: Session) -> Renderer:
    graph = cl.AgentGraph("g", recursion_limit=10)
    return Renderer(graph, session.thread_id or "")


def upserts(session: Session) -> List[Any]:
    return [
        f.step for f in session.outbound.pending_frames if isinstance(f, StepUpsert)
    ]


def updates(session: Session) -> List[Any]:
    return [
        f.step for f in session.outbound.pending_frames if isinstance(f, StepUpdate)
    ]


async def test_a_message_is_drawn_once_under_its_stable_id(
    ctx: Any, session: Session, renderer: Renderer
) -> None:
    ai = {"type": "ai", "content": "hi", "id": "m1"}
    await renderer.updates((), {"agent": {"messages": [ai]}})
    await renderer.updates((), {"agent": {"messages": [ai]}})
    # A second reader of the same run (a rejoin, the webhook) draws nothing either.
    await Renderer(renderer.graph, session.thread_id or "").reconcile(
        {"messages": [{"type": "human", "content": "q"}, ai]}
    )
    drawn = [s for s in upserts(session) if s.output == "hi"]
    assert [s.id for s in drawn] == [
        message_step_id(session.thread_id or "", "message", "m1")
    ]


async def test_reconcile_draws_only_the_last_turn(
    ctx: Any, session: Session, renderer: Renderer
) -> None:
    await renderer.reconcile(
        {
            "messages": [
                {"type": "human", "content": "first"},
                {"type": "ai", "content": "old answer", "id": "a0"},
                {"type": "human", "content": "second"},
                {
                    "type": "ai",
                    "content": "",
                    "id": "a1",
                    "tool_calls": [{"id": "c", "name": "t"}],
                },
                {"type": "tool", "content": "42", "tool_call_id": "c"},
                {"type": "ai", "content": "new answer", "id": "a2"},
            ]
        }
    )
    assert [s.output for s in upserts(session)] == ["new answer"]


async def test_tool_calls_open_and_close_one_step(
    ctx: Any, session: Session, renderer: Renderer
) -> None:
    call = {"id": "c1", "name": "search", "args": {"q": "lamp"}}
    await renderer.updates(
        (),
        {
            "agent": {
                "messages": [
                    {"type": "ai", "content": "", "id": "a", "tool_calls": [call]}
                ]
            }
        },
    )
    await renderer.updates(
        (),
        {
            "tools": {
                "messages": [
                    {
                        "type": "tool",
                        "content": "3 found",
                        "tool_call_id": "c1",
                        "name": "search",
                    }
                ]
            }
        },
    )
    step_id = message_step_id(session.thread_id or "", "call", "c1")
    opened = [s for s in upserts(session) if s.id == step_id]
    closed = [s for s in updates(session) if s.id == step_id]
    assert len(opened) == 1
    assert closed


async def test_a_subgraph_update_draws_nothing_but_its_interrupt_counts(
    ctx: Any, session: Session, renderer: Renderer
) -> None:
    await renderer.updates(
        ("child:1",),
        {
            "inner": {"messages": [{"type": "ai", "content": "inner talk", "id": "x"}]},
            "__interrupt__": [{"id": "i1", "value": {"q": "ok?"}}],
        },
    )
    assert upserts(session) == []
    assert [(i.id, i.value) for i in renderer.interrupts.values()] == [
        ("i1", {"q": "ok?"})
    ]


async def test_engine_frames_draw_messages_steps_and_artifacts(
    ctx: Any, session: Session, renderer: Renderer
) -> None:
    await renderer.custom(
        {
            "chainlit": {
                "t": "artifact.upsert",
                "id": "art-1",
                "topic": "lamps",
                "topicTitle": "Lamps",
                "kind": "shortlist",
                "title": "Shortlist",
            }
        }
    )
    await renderer.custom(
        {
            "chainlit": {
                "t": "artifact.progress",
                "id": "art-1",
                "progress": 0.5,
                "progressText": "half",
            }
        }
    )
    await renderer.custom(
        {"chainlit": {"t": "message", "id": "f1", "content": "from a frame"}}
    )
    await renderer.custom(
        {"chainlit": {"t": "message", "id": "f1", "content": "from a frame"}}
    )

    node = session.artifacts.node("art-1")
    assert node is not None
    assert (node.topic, node.title) == ("lamps", "Shortlist")
    assert node.card is not None
    assert (node.card.progress, node.card.progress_text) == (0.5, "half")
    assert [s.output for s in upserts(session)].count("from a frame") == 1


async def test_a_malformed_or_refused_frame_is_logged_not_raised(
    ctx: Any, session: Session, renderer: Renderer
) -> None:
    await renderer.custom({"chainlit": {"t": "nonsense"}})
    # A progress for an artifact that does not exist: refused by the model.
    await renderer.custom(
        {"chainlit": {"t": "artifact.progress", "id": "nope", "progress": 1}}
    )
    assert upserts(session) == []


async def test_custom_frames_reach_their_handler_by_key_then_the_catch_all(
    ctx: Any, session: Session, renderer: Renderer
) -> None:
    keyed: List[Any] = []
    rest: List[Any] = []

    @renderer.graph.on_custom("progress")
    async def _(value: Any) -> None:
        keyed.append(value)

    @renderer.graph.on_custom()
    async def _(value: Any) -> None:
        rest.append(value)

    @renderer.graph.on_custom("broken")
    async def _(value: Any) -> None:
        raise RuntimeError("an application bug")

    await renderer.custom({"progress": 3})
    await renderer.custom({"other": 1})
    await renderer.custom("bare string")
    await renderer.custom({"broken": 1})  # logged, the reading goes on
    assert keyed == [3]
    assert rest == [{"other": 1}, "bare string"]


def test_interrupts_of_state_reads_top_level_and_task_interrupts() -> None:
    state = {
        "interrupts": [{"id": "a", "value": 1}],
        "tasks": [{"interrupts": [{"id": "a", "value": 1}, {"id": "b", "value": 2}]}],
    }
    assert [(i.id, i.value) for i in interrupts_of_state(state)] == [("a", 1), ("b", 2)]
    assert interrupts_of_state(None) == []


async def test_a_feed_line_in_the_state_is_never_drawn_as_a_reply(
    ctx: Any, session: Session, renderer: Renderer
) -> None:
    """The journal's app lines are the feed's own: a node that re-emits them draws nothing."""
    app_line = {"type": "ai", "name": "app", "content": "found 20", "id": "feed:s1"}
    await renderer.updates((), {"agent": {"messages": [app_line]}})
    await renderer.reconcile(
        {"messages": [{"type": "human", "content": "hi"}, app_line]}
    )
    assert upserts(session) == []


@pytest.mark.parametrize("steps", [True, False])
async def test_text_beside_tool_calls_is_a_working_note_not_drawn(
    ctx: Any, session: Session, steps: bool
) -> None:
    """Text an AI message carries next to its tool calls is the model's working
    note, not its reply: the call is not done yet, and what the person should
    read comes after the result (a reply without calls) or in the tool's own
    output. Neither the live reader nor a reconcile draws it as a message."""
    renderer = Renderer(
        cl.AgentGraph("g", recursion_limit=10, steps=steps), session.thread_id or ""
    )
    noted = {
        "type": "ai",
        "content": "Оставил 7 из 37 — искать заново?",
        "id": "a1",
        "tool_calls": [{"id": "c1", "name": "offer", "args": {}}],
    }
    await renderer.updates((), {"agent": {"messages": [noted]}})
    await Renderer(renderer.graph, session.thread_id or "").reconcile(
        {"messages": [{"type": "human", "content": "q"}, noted]}
    )
    note_id = message_step_id(session.thread_id or "", "message", "a1")
    assert not [s for s in upserts(session) if s.id == note_id]
    assert all(s.type == "tool" for s in upserts(session))


async def test_a_message_with_unparsed_tool_calls_is_a_working_note_too(
    ctx: Any, session: Session, renderer: Renderer
) -> None:
    """A call the model wrote but the parser rejected (``invalid_tool_calls``)
    is still a call: its preamble is not a reply, live or on a reconcile."""
    noted = {
        "type": "ai",
        "content": "Сейчас поставлю кнопки",
        "id": "a2",
        "tool_calls": [],
        "invalid_tool_calls": [
            {"id": "c2", "name": "offer", "args": "{bad", "error": "json"}
        ],
    }
    await renderer.updates((), {"agent": {"messages": [noted]}})
    await Renderer(renderer.graph, session.thread_id or "").reconcile(
        {"messages": [{"type": "human", "content": "q"}, noted]}
    )
    assert not upserts(session)
