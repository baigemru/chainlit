"""What both live graphs share: the context the engine sends, and the state."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any, TypedDict

from langgraph.graph.message import add_messages


@dataclass
class Context:
    """The keys the engine puts in every run's ``context``.

    Declared, because the server drops what a schema does not declare.
    """

    thread_id: str = ""
    user_identifier: str | None = None
    grant: str | None = None


class State(TypedDict):
    messages: Annotated[list[Any], add_messages]


def last_human(state: State) -> str:
    for message in reversed(state["messages"]):
        if getattr(message, "type", None) == "human":
            return str(message.content)
    return ""
