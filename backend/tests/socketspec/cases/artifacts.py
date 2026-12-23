"""The topics and artifacts: what a reconnect owes them, and the user's moves.

The tree is session state like the panel and the composer, so a reconnect is
handed it whole -- after the composer, before the spinner, and stated even
when there is nothing in it. The user's moves of the address follow the
panel's answer rule for a scalar: silence while the client's revision is
current, the whole state when it is not or when the move names nothing.
"""

from ..frames import Expect
from ..spec import Given, Incoming, Result, Scenario, assert_that

HELLO = Incoming("hello")

TREE = {
    "topics": [{"id": "T1", "title": "Phone"}, {"id": "T2", "title": "Cases"}],
    "artifacts": [
        {
            "id": "A1",
            "topic": "T1",
            "kind": "search_photo",
            "title": "Phone",
            "slot": "art-A1",
        },
        {"id": "A2", "topic": "T2", "kind": "search_text", "title": "Cases"},
    ],
    "active": {"topic": "T2", "aid": "A2"},
    "limits": {"searches": {"max": 6}},
}


def _held(**extra: object) -> Given:
    return Given(restored=True, chat_started=True, artifacts=TREE, **extra)  # type: ignore[arg-type]


def _artifact_frames(result: Result) -> list:
    return [frame for frame in result.ledger.frames if frame.tag == "artifacts.state"]


ARTIFACTS_SCENARIOS = (
    Scenario(
        name="a reconnect is given the tree back, after the composer",
        why=(
            "The chip, the registry and the history draw the tree, and the "
            "address in it is what the next message is about. A reload that "
            "forgot it would send the user's next sentence nowhere; stated "
            "after the composer and before the spinner, it is screen like the "
            "rest of the replay."
        ),
        given=_held(),
        when=(HELLO,),
        expect=(
            Expect("composer.state"),
            Expect(
                "artifacts.state",
                {
                    "active.topic": "T2",
                    "active.aid": "A2",
                    "limits.searches.used": 2,
                    "limits.searches.max": 6,
                },
            ),
            Expect("task.indicator"),
        ),
        then=lambda result: assert_that(
            len(_artifact_frames(result)) == 1,
            f"the tree was stated {len(_artifact_frames(result))} times",
        ),
    ),
    Scenario(
        name="a brand-new session states its empty tree too",
        why=(
            "The client takes each session's first artifacts.state as its "
            "baseline, with no flash. Were a fresh handshake silent, the "
            "application's first select would become that baseline and the "
            "chip would not flash when it should."
        ),
        given=Given(),
        when=(HELLO,),
        expect=(Expect("composer.state"), Expect("artifacts.state")),
        then=lambda result: assert_that(
            [frame.payload for frame in _artifact_frames(result)] == [{}],
            f"a fresh session did not state the empty tree: {_artifact_frames(result)}",
        ),
    ),
    Scenario(
        name="an empty tree is still stated",
        why=(
            "A client that kept its atoms through a blip missed whatever the "
            "application cleared while it was away; only a frame saying "
            "'nothing' takes a stale chip off the screen."
        ),
        given=Given(restored=True, chat_started=True),
        when=(HELLO,),
        expect=(Expect("composer.state"), Expect("artifacts.state")),
        then=lambda result: assert_that(
            [frame.payload for frame in _artifact_frames(result)] == [{}],
            f"the empty tree was not a bare frame: {_artifact_frames(result)}",
        ),
    ),
    Scenario(
        name="a move against the current revision is applied in silence",
        why=(
            "The client moved its address before it said so. An echo would redraw "
            "the middle of a select-then-type, and the server's revision is "
            "left where the client's is, so the next tap is current too."
        ),
        given=_held(artifacts_rev=3),
        when=(
            HELLO,
            Incoming("artifacts.user", {"op": "select", "topic": "T1", "aid": "A1"}),
            Incoming("artifacts.user", {"op": "open", "topic": "T1", "aid": "A1"}),
            Incoming("artifacts.user", {"op": "select", "topic": "T2"}),
        ),
        then=lambda result: (
            assert_that(
                len(_artifact_frames(result)) == 1,
                f"a current move was answered: {_artifact_frames(result)}",
            ),
            assert_that(
                result.state["artifacts_active"] == {"topic": "T2"},
                f"the moves did not land: {result.state['artifacts_active']}",
            ),
            assert_that(
                sum(f.tag == "sidebar.state" for f in result.ledger.frames) == 1,
                "a move of the address was answered with the panel",
            ),
        ),
    ),
    Scenario(
        name="a move against a stale revision is answered with the whole tree",
        why=(
            "The application moved the tree after the client was last shown "
            "it, and that frame is in flight. Silence would leave the two "
            "sides apart for good; the whole state lands after the frame in "
            "flight and settles it."
        ),
        given=_held(artifacts_rev=5),
        when=(
            HELLO,
            Incoming(
                "artifacts.user", {"op": "select", "topic": "T1", "aid": "A1", "rev": 2}
            ),
        ),
        then=lambda result: (
            assert_that(
                len(_artifact_frames(result)) == 2,
                f"a stale move was passed over: {_artifact_frames(result)}",
            ),
            assert_that(
                _artifact_frames(result)[-1].payload.get("active")
                == {"topic": "T1", "aid": "A1"},
                f"the answer is not the moved tree: {_artifact_frames(result)[-1]}",
            ),
        ),
    ),
    Scenario(
        name="a move naming nothing is refused with the whole tree",
        why=(
            "The client is showing an address the server does not have. The "
            "chip has to be put back, and nothing but the whole state can say "
            "where."
        ),
        given=_held(),
        when=(
            HELLO,
            Incoming("artifacts.user", {"op": "open", "topic": "T1", "aid": "A9"}),
        ),
        then=lambda result: (
            assert_that(
                len(_artifact_frames(result)) == 2,
                f"a refusal was silent: {_artifact_frames(result)}",
            ),
            assert_that(
                result.state["artifacts_active"] == {"topic": "T2", "aid": "A2"},
                f"a refused move moved the address: {result.state['artifacts_active']}",
            ),
        ),
    ),
    Scenario(
        name="choosing an artifact whose tab is not open tells the application",
        why=(
            "The client brings a tab forward by itself, and cannot when there "
            "is none -- the user closed it. Only the application can fill it "
            "again, so it is told which artifact and whether the user asked "
            "to see it. A topic alone has no tab and is not its business."
        ),
        given=_held(hooks=("artifact_select",)),
        when=(
            HELLO,
            Incoming("artifacts.user", {"op": "open", "topic": "T1", "aid": "A1"}),
            Incoming("artifacts.user", {"op": "select", "topic": "T2"}),
        ),
        then=lambda result: assert_that(
            result.state["artifact_selects"]
            == [({"topic": "T1", "aid": "A1"}, "open")],
            f"the hook saw: {result.state['artifact_selects']}",
        ),
    ),
)
