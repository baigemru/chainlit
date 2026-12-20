"""The tree as a model: the invariants, the counts, the limits, the record.

No session and no application: ``ArtifactsState`` is a plain struct, and
everything the chip, the registry and the history will draw is decided here.
"""

from __future__ import annotations

import logging
from typing import List

import msgspec
import pytest

from chainlit.action import Action as AppAction
from chainlit.protocol.payloads import (
    ArtifactAddress,
    ArtifactCard,
    ArtifactFact,
    ArtifactNode,
    ArtifactThumb,
    ArtifactTopic,
)
from chainlit.ws.artifacts import (
    ArtifactLimitError,
    ArtifactsState,
    artifacts_from_meta,
    artifacts_meta,
    artifacts_tree_meta,
    check_card,
    state_frame,
)


def tree() -> ArtifactsState:
    """Two topics; a search with two children in T1, a search in T2."""
    state = ArtifactsState()
    state.upsert_topic("T1", "Phone")
    state.upsert_topic("T2", "Cases", related=["T1"])
    state.upsert("A1", topic="T1", kind="search_photo", title="Phone")
    state.upsert("A1.1", topic="T1", kind="shortlist", title="Best", parent="A1")
    state.upsert("A1.2", topic="T1", kind="check", title="Seller", parent="A1")
    state.upsert("A2", topic="T2", kind="search_text", title="Cases")
    return state


class TestInvariants:
    def test_a_node_needs_its_topic(self) -> None:
        state = ArtifactsState()
        with pytest.raises(ValueError, match="no topic"):
            state.upsert("A1", topic="T1", kind="k", title="x")

    def test_a_parent_must_exist_and_share_the_topic(self) -> None:
        state = tree()
        with pytest.raises(ValueError, match="no parent"):
            state.upsert("A3", topic="T1", kind="k", title="x", parent="A9")
        with pytest.raises(ValueError, match="its parent"):
            state.upsert("A2.1", topic="T2", kind="k", title="x", parent="A1")
        with pytest.raises(ValueError, match="no parent"):
            state.upsert("A5", topic="T1", kind="k", title="x", parent="A5")

    def test_a_node_does_not_move(self) -> None:
        state = tree()
        with pytest.raises(ValueError, match="cannot move"):
            state.upsert("A1.1", topic="T1", kind="shortlist", title="x", parent="A1.2")
        with pytest.raises(ValueError, match="cannot move"):
            state.upsert("A2", topic="T1", kind="search_text", title="x")

    def test_a_topic_relates_only_to_topics_that_exist(self) -> None:
        state = tree()
        with pytest.raises(ValueError, match="no such topic"):
            state.upsert_topic("T3", "Chargers", related=["T9"])
        with pytest.raises(ValueError, match="no such topic"):
            state.upsert_topic("T3", "Chargers", related=["T3"])

    def test_a_node_with_children_cannot_be_removed(self) -> None:
        state = tree()
        with pytest.raises(ValueError, match="children"):
            state.remove("A1")
        state.remove("A1.1")
        state.remove("A1.2")
        assert state.remove("A1").id == "A1"
        assert [node.id for node in state.artifacts] == ["A2"]

    def test_removing_the_chosen_artifact_leaves_its_topic_chosen(self) -> None:
        state = tree()
        assert state.select("T1", "A1.1")
        state.remove("A1.1")
        assert state.active == ArtifactAddress(topic="T1")

    def test_select_of_something_that_is_not_there_is_false(self) -> None:
        state = tree()
        rev = state.rev
        assert not state.select("T9")
        assert not state.select("T1", "A9")
        # In the wrong topic is not there either.
        assert not state.select("T2", "A1")
        assert state.active is None
        assert state.rev == rev
        assert state.select("T2", "A2")
        assert state.active == ArtifactAddress(topic="T2", aid="A2")

    def test_the_summary_is_cut_to_two_hundred(self) -> None:
        state = tree()
        node = state.upsert("A2", topic="T2", kind="k", title="x", summary="я" * 300)
        assert node.summary == "я" * 200

    def test_a_status_the_wire_does_not_know_is_refused(self) -> None:
        state = tree()
        with pytest.raises(ValueError, match="status"):
            state.upsert("A2", topic="T2", kind="k", title="x", status="done")  # type: ignore[arg-type]

    def test_no_card_keeps_the_card_and_a_card_replaces_it_whole(self) -> None:
        state = tree()
        first = ArtifactCard(kind_label="Photo", facts=[ArtifactFact("cards", "20")])
        state.upsert("A2", topic="T2", kind="k", title="x", card=first)
        node = state.upsert("A2", topic="T2", kind="k", title="x", status="ready")
        assert node.card == first
        node = state.upsert("A2", topic="T2", kind="k", title="x", card=ArtifactCard())
        assert node.card == ArtifactCard()


class TestCountsAndLimits:
    def test_searches_are_roots_and_every_node_is_an_artifact(self) -> None:
        state = tree()
        assert state.counts() == (2, 2, 4)
        state.set_limits(topics=3, searches=6, artifacts=20)
        assert state.limits is not None
        assert (
            state.limits.topics.used,
            state.limits.searches.used,
            state.limits.artifacts.used,
        ) == (2, 2, 4)

    def test_adding_past_a_limit_raises_and_can_add_says_so_first(self) -> None:
        state = tree()
        state.set_limits(topics=2, searches=2, artifacts=5)

        assert not state.can_add(root=True)
        with pytest.raises(ArtifactLimitError) as refused:
            state.upsert("A3", topic="T2", kind="k", title="x")
        assert (refused.value.which, refused.value.used, refused.value.max) == (
            "searches",
            2,
            2,
        )

        assert not state.can_add(root=False, new_topic=True)
        with pytest.raises(ArtifactLimitError, match="topics"):
            state.upsert_topic("T3", "Chargers")

        # A child is still an artifact: the fifth fits, the sixth does not.
        assert state.can_add(root=False)
        state.upsert("A2.1", topic="T2", kind="k", title="x", parent="A2")
        assert not state.can_add(root=False)
        with pytest.raises(ArtifactLimitError, match="artifacts"):
            state.upsert("A2.2", topic="T2", kind="k", title="x", parent="A2")
        assert state.counts() == (2, 2, 5)

    def test_over_the_limit_is_a_state_and_only_adding_is_closed(self) -> None:
        """A thread begun when the maximum was larger keeps working."""
        state = tree()
        state.set_limits(topics=1, searches=1, artifacts=1)
        assert state.limits is not None
        assert state.limits.searches.used == 2

        # Updating what is there passes; so does restating the tree.
        state.upsert("A1", topic="T1", kind="search_photo", title="Phone 2")
        state.upsert_topic("T1", "Phones")
        state.replace(tree())
        # So does coming back from the record.
        again = artifacts_from_meta(artifacts_meta(state))
        assert again.counts() == (2, 2, 4)
        assert again.limits is not None
        assert again.limits.searches.max == 1

        with pytest.raises(ArtifactLimitError):
            again.upsert("A3", topic="T1", kind="k", title="x")

    def test_no_limits_is_no_counter(self) -> None:
        state = tree()
        state.set_limits(topics=3)
        state.set_limits()
        assert state.limits is None
        assert state.can_add(root=True, new_topic=True)


class TestRevision:
    def test_every_mutation_moves_it(self) -> None:
        state = ArtifactsState()
        revs: List[int] = [state.rev]
        state.upsert_topic("T1", "Phone")
        revs.append(state.rev)
        state.upsert("A1", topic="T1", kind="k", title="x")
        revs.append(state.rev)
        state.select("T1", "A1")
        revs.append(state.rev)
        state.clear_selection()
        revs.append(state.rev)
        state.set_limits(searches=3)
        revs.append(state.rev)
        state.remove("A1")
        revs.append(state.rev)
        state.replace(ArtifactsState())
        revs.append(state.rev)
        assert revs == sorted(set(revs)), revs


class TestTheRecord:
    def test_the_record_round_trips_without_rev(self) -> None:
        state = tree()
        state.upsert(
            "A1",
            topic="T1",
            kind="search_photo",
            title="Phone",
            status="ready",
            summary="20 cards",
            slot="art-A1",
            badge="20",
            card=check_card(
                ArtifactCard(
                    kind_label="Photo",
                    progress=1.0,
                    facts=[ArtifactFact("cards", "20")],
                    thumbs=[ArtifactThumb(url="/public/thumbs/phone-1.svg")],
                    more=16,
                    actions=[AppAction(name="shortlist", payload={"aid": "A1"})],  # type: ignore[list-item]
                )
            ),
        )
        state.artifacts[0].card_step = "step-1"
        state.select("T1", "A1")
        state.set_limits(topics=3, searches=6, artifacts=20)

        record = artifacts_meta(state)
        assert record is not None
        assert "rev" not in record
        assert "t" not in record
        # Through JSON, as the row stores it.
        back = artifacts_from_meta(msgspec.json.decode(msgspec.json.encode(record)))
        assert back.rev == 0
        sent = msgspec.to_builtins(state_frame(state))
        assert sent.pop("rev") == state.rev > 0
        assert msgspec.to_builtins(state_frame(back)) == sent
        node = back.node("A1")
        assert node is not None
        assert node.card_step == "step-1"

    def test_an_empty_tree_is_no_record(self) -> None:
        assert artifacts_meta(ArtifactsState()) is None
        assert artifacts_from_meta(None) == ArtifactsState()

    def test_a_record_that_does_not_parse_is_an_empty_tree_and_a_warning(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING, logger="chainlit"):
            state = artifacts_from_meta({"topics": "not a list"})
        assert state == ArtifactsState()
        assert "does not parse" in caplog.text

    def test_the_counts_are_the_tree_s_not_the_record_s(self) -> None:
        record = artifacts_meta(tree())
        assert record is not None
        record["limits"] = {"searches": {"used": 99, "max": 6}}
        state = artifacts_from_meta(record)
        assert state.limits is not None
        assert state.limits.searches.used == 2

    def test_a_stored_address_naming_nothing_comes_back_as_none(self) -> None:
        record = artifacts_meta(tree())
        assert record is not None
        record["active"] = {"topic": "T1", "aid": "A9"}
        assert artifacts_from_meta(record).active is None

    def test_the_history_list_gets_the_tree_without_the_cards(self) -> None:
        state = tree()
        state.upsert(
            "A1",
            topic="T1",
            kind="k",
            title="x",
            card=ArtifactCard(
                kind_label="Photo search", more=3, facts=[ArtifactFact("cards", "20")]
            ),
        )
        state.upsert("A2", topic="T2", kind="k", title="y", card=ArtifactCard(more=1))
        state.artifacts[0].card_step = "step-1"
        record = artifacts_meta(state)
        listed = artifacts_tree_meta(record)
        assert [node["id"] for node in listed["artifacts"]] == [
            "A1",
            "A1.1",
            "A1.2",
            "A2",
        ]
        # Only the label that names the node survives of a card.
        by_id = {node["id"]: node for node in listed["artifacts"]}
        assert by_id["A1"]["card"] == {"kindLabel": "Photo search"}
        assert all("card" not in by_id[aid] for aid in ("A1.1", "A1.2", "A2"))
        assert all("cardStep" not in node for node in listed["artifacts"])
        # The full record is untouched: the resume reads it.
        assert record is not None
        assert "card" in record["artifacts"][0]
        # Not a record of this shape: passed through, not judged.
        assert artifacts_tree_meta("junk") == "junk"


class TestCard:
    def test_a_card_is_normalised_from_app_actions(self) -> None:
        card = check_card(
            ArtifactCard(
                actions=[
                    # Once sent under a message, so it carries that step.
                    AppAction(  # type: ignore[list-item]
                        name="analyze",
                        label="Разбери",
                        payload={"aid": "A1"},
                        forId="step-old",
                    )
                ]
            )
        )
        [action] = card.actions
        assert action.name == "analyze"
        assert action.payload == {"aid": "A1"}
        assert action.for_id is None
        # And it encodes as the wire's own struct would.
        msgspec.json.encode(card)

    @pytest.mark.parametrize(
        ("card", "why"),
        [
            (ArtifactCard(facts=[ArtifactFact("a", "1")] * 5), "facts"),
            (ArtifactCard(thumbs=[ArtifactThumb(url="/x.svg")] * 5), "thumbnails"),
            (
                ArtifactCard(actions=[AppAction(name="a")] * 4),  # type: ignore[list-item]
                "actions",
            ),
            (ArtifactCard(progress=1.5), "progress"),
            (ArtifactCard(progress=-0.1), "progress"),
            (ArtifactCard(more=-1), "more"),
            (
                ArtifactCard(thumbs=[ArtifactThumb(url="DATA:image/png;base64,xx")]),
                "data:",
            ),
        ],
    )
    def test_the_bounds_the_types_cannot_say(
        self, card: ArtifactCard, why: str
    ) -> None:
        with pytest.raises(ValueError, match=why):
            check_card(card)

    def test_the_bounds_themselves_pass(self) -> None:
        check_card(
            ArtifactCard(
                progress=0.0,
                facts=[ArtifactFact("a", "1")] * 4,
                thumbs=[ArtifactThumb(url="https://x/1.svg")] * 4,
                actions=[AppAction(name="a")] * 3,  # type: ignore[list-item]
            )
        )
        check_card(ArtifactCard(progress=1.0))


class TestReplace:
    def test_card_steps_follow_their_artifact_and_orphans_are_named(self) -> None:
        state = tree()
        for node in state.artifacts:
            node.card_step = f"step-{node.id}"

        rebuilt = ArtifactsState(
            topics=[ArtifactTopic(id="T1", title="Phone")],
            artifacts=[
                ArtifactNode(id="A1", topic="T1", kind="k", title="x", card_step="lie"),
                ArtifactNode(id="A1.1", topic="T1", kind="k", title="y", parent="A1"),
                ArtifactNode(id="A9", topic="T1", kind="k", title="new"),
            ],
            active=ArtifactAddress(topic="T2", aid="A2"),
        )
        orphaned = state.replace(rebuilt)

        assert sorted(orphaned) == ["step-A1.2", "step-A2"]
        assert {node.id: node.card_step for node in state.artifacts} == {
            "A1": "step-A1",
            "A1.1": "step-A1.1",
            "A9": None,
        }
        # The address named a topic that is gone.
        assert state.active is None

    def test_a_broken_tree_is_refused_whole(self) -> None:
        state = tree()
        before = msgspec.to_builtins(state)
        with pytest.raises(ValueError, match="bad parent"):
            state.replace(
                ArtifactsState(
                    topics=[ArtifactTopic(id="T1", title="x")],
                    artifacts=[
                        ArtifactNode(
                            id="A1", topic="T1", kind="k", title="x", parent="Z"
                        )
                    ],
                )
            )
        assert msgspec.to_builtins(state) == before

    def test_limits_are_kept_unless_the_new_state_states_them(self) -> None:
        state = tree()
        state.set_limits(searches=6)
        state.replace(tree())
        assert state.limits is not None
        assert state.limits.searches.max == 6


class TestNextId:
    def test_roots_children_and_topics(self) -> None:
        state = tree()
        assert state.next_id() == "A3"
        assert state.next_id("A1") == "A1.3"
        assert state.next_id("A2") == "A2.1"
        assert state.next_topic_id() == "T3"
        assert ArtifactsState().next_id() == "A1"
        # A gap is not refilled: A1's own number stays A1's.
        state.remove("A1.2")
        state.remove("A1.1")
        state.remove("A1")
        assert state.next_id() == "A3"
