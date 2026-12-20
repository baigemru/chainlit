"""Fixtures of the Agent Server tests: a fresh graph registry and the fake server."""

from __future__ import annotations

from typing import Iterator

import pytest

from chainlit.agent_server import graph as graph_module


@pytest.fixture(autouse=True)
def no_graphs_left_behind() -> Iterator[None]:
    """Every test declares its own graphs; one test's must not reach the next."""
    graph_module._graphs.clear()
    yield
    graph_module._graphs.clear()
