"""The parts of the Agent Server capability that need no server: grant, record, verdicts, frames."""

from __future__ import annotations

import ast
import base64
import json
import subprocess
import sys
from pathlib import Path

import msgspec
import pytest

from chainlit.agent_server import frames
from chainlit.agent_server.grant import mint_grant, verify_grant
from chainlit.agent_server.graph import AgentGraph, AgentThread, message_step_id
from chainlit.agent_server.liveness import Thresholds, assess, epoch
from chainlit.ws.agent_runs import (
    AgentRunsState,
    agent_runs_from_meta,
    agent_runs_meta,
)

BACKEND = Path(__file__).resolve().parents[2]

# ------------------------------------------------------------------ grant


def test_a_grant_verifies_for_its_thread_user_and_graph_only() -> None:
    token = mint_grant(
        "s3cret",
        thread_id="t1",
        user_identifier="alice",
        graph="hello",
        ttl=60,
        now=1000,
    )
    claims = verify_grant(
        token, secret="s3cret", thread_id="t1", user_identifier="alice", now=1001
    )
    assert claims is not None
    # Who pays is said, never left to the reader: per_op unless declared.
    assert (claims.graph, claims.pay, claims.ref, claims.expires_at) == (
        "hello",
        "per_op",
        None,
        1060,
    )
    assert token.startswith("v2.")

    def denied(**changes: object) -> bool:
        kwargs: dict = dict(
            secret="s3cret", thread_id="t1", user_identifier="alice", now=1001
        )
        kwargs.update(changes)
        return verify_grant(token, **kwargs) is None

    assert denied(thread_id="t2")
    assert denied(user_identifier="bob")
    assert denied(user_identifier=None)
    assert denied(secret="other")
    assert denied(graph="thread")
    assert not denied(graph="hello")
    assert denied(now=1060)  # expired at exp, not after it


def test_pay_and_ref_are_signed_and_cannot_be_swapped() -> None:
    """The receiving side bills by ``pay``: a run must not be able to make itself free."""
    token = mint_grant(
        "k",
        thread_id="t",
        user_identifier="alice",
        graph="hello",
        pay="run",
        ref="art-1",
        ttl=60,
        now=0,
    )
    claims = verify_grant(
        token, secret="k", thread_id="t", user_identifier="alice", now=1
    )
    assert claims is not None
    assert (claims.pay, claims.ref) == ("run", "art-1")

    version, body, signature = token.split(".")
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))

    def reissued(**changes: object) -> str:
        forged = {**payload, **changes}
        raw = json.dumps(forged, sort_keys=True, separators=(",", ":")).encode()
        return ".".join(
            (version, base64.urlsafe_b64encode(raw).rstrip(b"=").decode(), signature)
        )

    for forged in (
        reissued(pay="free"),
        reissued(pay="per_op"),
        reissued(ref="art-2"),
        reissued(ref=None),
        reissued(graph="other"),
        reissued(exp=10**9),
    ):
        assert (
            verify_grant(
                forged, secret="k", thread_id="t", user_identifier="alice", now=1
            )
            is None
        ), forged
    # Unchanged, the body round-trips to the very token: the refusals above
    # are the MAC's, not a parser tripping on a re-encoded body.
    assert reissued() == token


def test_a_grant_with_a_forged_graph_or_garbage_is_refused_without_raising() -> None:
    token = mint_grant(
        "k", thread_id="t", user_identifier=None, graph="hello", ttl=60, now=0
    )
    v1 = "v1.60.aGVsbG8." + token.split(".")[2]
    for bad in (
        "",
        "v2.x",
        "v2.x.y",
        "v2.!!.??",
        token + "x",
        token.replace("v2.", "v1.", 1),
        v1,
        token + ".extra",
    ):
        assert (
            verify_grant(bad, secret="k", thread_id="t", user_identifier=None, now=1)
            is None
        ), bad


def test_a_grant_refuses_an_unknown_pay_mode() -> None:
    with pytest.raises(ValueError, match="unknown pay mode"):
        mint_grant(
            "k",
            thread_id="t",
            user_identifier=None,
            graph="g",
            pay="later",  # type: ignore[arg-type]
            ttl=1,
        )
    with pytest.raises(ValueError, match="unknown pay"):
        AgentGraph("g-pay", recursion_limit=1, pay="later")  # type: ignore[arg-type]


def test_an_empty_secret_is_a_configuration_error_not_a_refusal() -> None:
    with pytest.raises(ValueError, match="non-empty secret"):
        mint_grant("", thread_id="t", user_identifier=None, graph="g", ttl=1)
    with pytest.raises(ValueError, match="non-empty secret"):
        verify_grant("v2.e30.AA", secret="", thread_id="t", user_identifier=None)


# ----------------------------------------------------------------- record


def test_the_record_round_trips_through_jsonb_without_key_order() -> None:
    """``latest`` is by start time: ``jsonb`` gives the keys back in its own order."""
    state = AgentRunsState()
    state.record("g", "zzz-first", server_thread="st", keep=10, now=1.0)
    state.record("g", "aaa-second", server_thread="st", keep=10, now=2.0)
    stored = agent_runs_meta(state)
    assert stored is not None
    # What Postgres does to a jsonb object: keys sorted, insertion order gone.
    reordered = {
        "g": {
            "serverThread": "st",
            "runs": dict(sorted(stored["g"]["runs"].items())),
        }
    }
    back = agent_runs_from_meta(reordered)
    latest = back.latest("g")
    assert latest is not None
    assert latest[0] == "aaa-second"
    assert [run_id for run_id, _ in back.active("g")] == ["zzz-first", "aaa-second"]


def test_claim_final_is_once_and_release_gives_it_back() -> None:
    state = AgentRunsState()
    state.record("g", "r", server_thread="st", keep=10)
    assert state.claim_final("g", "r") is True
    assert state.claim_final("g", "r") is False
    state.release_final("g", "r")
    assert state.claim_final("g", "r") is True
    # A run the record never saw (a webhook for a pruned run) is claimable once.
    assert state.claim_final("g", "unknown") is True
    assert state.claim_final("g", "unknown") is False


def test_pruning_forgets_finished_runs_only() -> None:
    state = AgentRunsState()
    for index in range(4):
        state.record("g", f"r{index}", server_thread="st", keep=2, now=float(index))
    # Nothing finalized: all four are kept, a result may still be owed.
    assert len(state.graphs["g"].runs) == 4
    state.claim_final("g", "r0")
    state.claim_final("g", "r2")
    state.record("g", "r4", server_thread="st", keep=2, now=4.0)
    assert sorted(state.graphs["g"].runs) == ["r1", "r3", "r4"]


def test_an_unreadable_record_is_an_empty_one() -> None:
    assert not agent_runs_from_meta({"g": {"runs": {"r": {"status": "exploded"}}}})
    assert not agent_runs_from_meta("nonsense")
    assert agent_runs_meta(AgentRunsState()) is None


# --------------------------------------------------------------- liveness

T = Thresholds(slow_after=30, stream_silence=120, silent_after=300, pending_stuck=300)


@pytest.mark.parametrize(
    ("status", "clocks", "expected", "action"),
    [
        ("success", {}, "done", "none"),
        ("error", {}, "failed", "retry"),
        ("timeout", {}, "failed", "retry"),
        ("interrupted", {}, "stopped", "none"),
        ("running", {"last_frame_at": 995}, "alive", "none"),
        ("running", {"last_frame_at": 960}, "slow", "none"),
        # The stream says nothing for 130 s, but the server checkpointed 5 s
        # ago: our stream died, the run did not.
        (
            "running",
            {"last_frame_at": 870, "last_checkpoint_at": 995},
            "stream_lost",
            "reconnect",
        ),
        (
            "running",
            {"last_frame_at": 600, "last_checkpoint_at": 650},
            "silent",
            "retry",
        ),
        # A webhook or a resume has no stream to lose.
        ("running", {"last_checkpoint_at": 960}, "slow", "none"),
        # A drain put the run back in the queue: fresh clocks, wait for it.
        ("pending", {"run_updated_at": 990}, "alive", "none"),
        ("pending", {}, "alive", "none"),
        ("pending", {"run_updated_at": 600}, "stuck", "give_up"),
    ],
)
def test_assess(status: str, clocks: dict, expected: str, action: str) -> None:
    verdict = assess(status, now=1000, thresholds=T, **clocks)
    assert (verdict.state, verdict.action) == (expected, action)


def test_epoch_reads_the_server_timestamps() -> None:
    assert epoch("2026-12-20T10:00:00Z") == epoch("2026-12-20T10:00:00+00:00")
    # Naive is the server's UTC, not local time.
    assert epoch("2026-12-20T10:00:00") == epoch("2026-12-20T10:00:00Z")
    assert epoch(12.5) == 12.5
    assert epoch(None) is None
    assert epoch("not a date") is None
    assert epoch(True) is None


# ----------------------------------------------------------------- frames


def test_engine_frames_decode_by_tag_and_refuse_unknown_ones() -> None:
    step = frames.decode_engine_frame(
        {"t": "step", "id": "s", "name": "search", "status": "done", "output": "3"}
    )
    assert isinstance(step, frames.StepFrame)
    progress = frames.decode_engine_frame(
        {"t": "artifact.progress", "id": "a", "progress": 0.5, "progressText": "half"}
    )
    assert isinstance(progress, frames.ArtifactProgressFrame)
    assert progress.progress_text == "half"
    with pytest.raises(msgspec.ValidationError):
        frames.decode_engine_frame({"t": "artifact.explode", "id": "a"})
    with pytest.raises(msgspec.ValidationError):
        frames.decode_engine_frame(
            {"t": "step", "id": "s", "name": "n", "status": "sideways"}
        )


def test_the_committed_frame_schema_is_current() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/gen_agent_frames.py", "--check"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


# ------------------------------------------------------------------ graph


def test_drawing_ids_are_per_chainlit_thread_not_per_run() -> None:
    """A retry from a checkpoint replays a message; its id must not change."""
    a = message_step_id("thread-1", "message", "m1")
    assert a == message_step_id("thread-1", "message", "m1")
    assert a != message_step_id("thread-2", "message", "m1")
    assert a != message_step_id("thread-1", "step", "m1")


def test_derived_threads_are_stable_and_separate() -> None:
    same = AgentThread.same().server_thread("t")
    derived = AgentThread.derived("scenario").server_thread("t")
    assert same == "t"
    assert derived == AgentThread.derived("scenario").server_thread("t")
    assert derived not in ("t", AgentThread.derived("other").server_thread("t"))
    assert AgentThread.stateless().server_thread("t") is None
    with pytest.raises(ValueError, match="non-empty key"):
        AgentThread.derived("")


def test_a_declaration_that_cannot_work_is_refused() -> None:
    with pytest.raises(ValueError, match="open composer"):
        AgentGraph("g", recursion_limit=10, multitask="interrupt", background=False)
    with pytest.raises(ValueError, match="recursion_limit"):
        AgentGraph("g", recursion_limit=0)
    with pytest.raises(ValueError, match="stream_modes"):
        AgentGraph("g", recursion_limit=10, stream_modes=("values",))
    with pytest.raises(ValueError, match="auto_retries"):
        AgentGraph("g", recursion_limit=10, auto_retries=3, max_retries=2)
    graph = AgentGraph("g-ok", recursion_limit=10)
    with pytest.raises(ValueError, match="chainlit"):
        graph.on_custom("chainlit")


# ---------------------------------------------------------------- imports


def test_only_the_client_module_imports_the_sdk() -> None:
    """``import chainlit`` (and the capability) must work without the extra."""
    script = (
        "import sys\n"
        "import chainlit, chainlit.agent_server, chainlit.agent_server.engine, "
        "chainlit.agent_server.webhook\n"
        "print(any(m.startswith('langgraph_sdk') for m in sys.modules))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, cwd=BACKEND
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"
    # Run-time imports anywhere but the client; a ``TYPE_CHECKING`` one is
    # an annotation, and mypy is the only one who reads it.
    offenders = []
    for path in (BACKEND / "chainlit").rglob("*.py"):
        tree = ast.parse(path.read_text())
        typing_only = {
            id(node)
            for block in ast.walk(tree)
            if isinstance(block, ast.If) and "TYPE_CHECKING" in ast.unparse(block.test)
            for node in ast.walk(block)
        }
        for node in ast.walk(tree):
            if id(node) in typing_only:
                continue
            names = (
                [alias.name for alias in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            if any(name.split(".")[0] == "langgraph_sdk" for name in names):
                offenders.append(path.relative_to(BACKEND).as_posix())
    assert offenders == ["chainlit/agent_server/client.py"]
