"""``hello_interrupt``: asks a question, then answers with what it was told."""

from __future__ import annotations

from langchain_core.messages import AIMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from live_graphs.common import Context, State, last_human


async def ask(state: State) -> dict:
    told = interrupt({"question": f"really {last_human(state)}?"})
    return {
        "messages": [
            AIMessage(
                content=f"you said {told}",
                id=f"told-{len(state['messages'])}",
            )
        ]
    }


builder = StateGraph(State, context_schema=Context)
builder.add_node("ask", ask)
builder.add_edge(START, "ask")
builder.add_edge("ask", END)
graph = builder.compile()
