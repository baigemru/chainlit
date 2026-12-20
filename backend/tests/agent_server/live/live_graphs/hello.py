"""``hello``: answers ``hello, <text>``. ``slow <n>`` makes it work ``n`` seconds first.

While slow it writes one engine progress frame a second -- the stream the
transport tests break, rejoin and cancel in the middle of. ``fail`` raises.
"""

from __future__ import annotations

import asyncio

from langchain_core.messages import AIMessage
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from live_graphs.common import Context, State, last_human


async def answer(state: State, runtime: Runtime[Context]) -> dict:
    text = last_human(state)
    writer = get_stream_writer()
    if text.startswith("slow "):
        seconds = int(text.split()[1])
        for second in range(seconds):
            writer(
                {
                    "chainlit": {
                        "t": "step",
                        "id": "slow",
                        "name": "working",
                        "status": "running",
                        "output": f"{second + 1}/{seconds}",
                    }
                }
            )
            await asyncio.sleep(1)
    if text == "fail":
        raise RuntimeError("asked to fail")
    writer({"app": {"seen": runtime.context.thread_id}})
    return {
        "messages": [
            AIMessage(
                content=f"hello, {text}",
                id=f"hello-{len(state['messages'])}",
            )
        ]
    }


builder = StateGraph(State, context_schema=Context)
builder.add_node("answer", answer)
builder.add_edge(START, "answer")
builder.add_edge("answer", END)
graph = builder.compile()
