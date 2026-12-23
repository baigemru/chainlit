"""The feed journal: nothing the person saw or did goes past the graph.

Every conversation line is either in the graph's history already -- the
message a run started with, what was drawn in a run's turn while it went,
the graph's own replies -- or told with the next run's input. There is no
third place for it to be. Clicks are always told. A line is told once.
"""

from __future__ import annotations

import dataclasses
import random
import re
from datetime import UTC
from typing import Dict, List, Optional, Sequence, Tuple

import msgspec

from chainlit.agent_server.feed import (
    AGENT_MARK,
    FEED_SKIP,
    LAG,
    FeedLabels,
    journal,
    stamp,
)
from chainlit.protocol.payloads import Action, ImageElement, Step
from chainlit.ws.agent_runs import (
    FEED_CHANGED,
    AgentRunsState,
    FeedClick,
    FeedCursor,
    RunEntry,
    click_key,
)
from chainlit.ws.session import TranscriptEntry

LABELS = FeedLabels()
T0 = 1_800_000_000.0


def iso(seconds: float) -> str:
    from datetime import datetime

    moment = datetime.fromtimestamp(T0 + seconds, UTC).replace(tzinfo=None)
    return moment.isoformat() + "Z"


def line(
    id: str,
    at: float,
    *,
    type: str = "assistant_message",
    output: str = "",
    parent: Optional[str] = None,
    metadata: Optional[dict] = None,
    buttons: Sequence[str] = (),
    photo: bool = False,
) -> TranscriptEntry:
    step = Step(
        id=id,
        type=type,  # type: ignore[arg-type]
        output=output or id,
        parent_id=parent,
        created_at=iso(at),
        metadata=metadata,
    )
    return TranscriptEntry(
        step=step,
        actions=[
            Action(id=f"{id}-b{i}", name="b", label=label, for_id=id)
            for i, label in enumerate(buttons)
        ],
        elements=[ImageElement(id=f"{id}-img", name="photo.png")] if photo else [],
    )


def click(id: str, at: float, label: str = "", name: str = "go") -> FeedClick:
    return FeedClick(id=id, name=name, label=label, at=iso(at))


def run(
    turn: Optional[str], said: Optional[str], start: float, end: Optional[float]
) -> RunEntry:
    return RunEntry(
        status="success",
        started_at=T0 + start,
        ended_at=None if end is None else T0 + end,
        turn=turn,
        said=said,
    )


#: The cursor of a thread whose journal began before everything below.
START = FeedCursor(at=iso(-1000))


def told(
    transcript: Sequence[TranscriptEntry],
    clicks: Sequence[FeedClick] = (),
    runs: Sequence[RunEntry] = (),
    *,
    cursor: Optional[FeedCursor] = START,
    now: float = 1000.0,
    said: Optional[str] = None,
) -> Tuple[List[str], FeedCursor]:
    entries, moved = journal(
        transcript,
        clicks,
        runs,
        graph="thread",
        cursor=cursor,
        labels=LABELS,
        now=iso(now),
        said=said,
    )
    return [_unversioned(entry.id) for entry in entries], moved


def _unversioned(entry_id: str) -> str:
    """``feed:<step>@<version>`` as ``feed:<step>``: most tests name lines, not versions."""
    return re.sub(r"@[0-9a-f]{8}$", "", entry_id)


# ------------------------------------------------------------ the 5ef2 case


def thread_5ef2() -> Tuple[List[TranscriptEntry], List[FeedClick], List[RunEntry]]:
    """A photo search, three empty shortlists under «more», a turn of the agent."""
    transcript = [
        # The person sends a photo; the app searches by button path, no run.
        line("u-photo", 1, type="user_message", output="пирамидка телефон", photo=True),
        line("turn-photo", 1.1, type="run", parent="u-photo"),
        line("found", 2, parent="turn-photo", buttons=["Давай я разберу выдачу"]),
        # Three clicks of «analyse», each answered by the app at the root.
        line("none-1", 11, output="Сверил 20 — такого нет", buttons=["Ещё 20"]),
        line("none-2", 21, output="Сверил 20 — такого нет", buttons=["Ещё 20"]),
        line("none-3", 31, output="Сверил 20 — такого нет", buttons=["Ещё 20"]),
        # The person writes; the turn's run draws its tool step and reply.
        line("u-text", 40, type="user_message", output="Давай по тексту поищем"),
        line("turn-text", 40.1, type="run", parent="u-text"),
        line("pre", 40.2, parent="turn-text", output="Секунду…"),
        line("tool", 41, type="tool", parent="turn-text"),
        line("op-line", 42, parent="tool", output="Нашёл 20 по описанию"),
        line("reply", 43, parent="turn-text", output="Вот что нашлось"),
        line("after", 50, parent="turn-text", output="Недостаточно кредитов"),
        # A turnless run (a resumed question) the engine drew a reply for.
        line("marked", 60, metadata={AGENT_MARK: "thread"}, output="Ответ"),
    ]
    clicks = [
        click("c-analyse", 10, "Давай я разберу выдачу"),
        click("c-more-1", 20, "Ещё 20"),
        click("c-more-2", 30, "Ещё 20"),
    ]
    runs = [run("turn-text", "u-text", 40.5, 45)]
    return transcript, clicks, runs


def test_every_line_is_either_in_an_agent_turn_or_in_the_run_input() -> None:
    transcript, clicks, runs = thread_5ef2()
    ids, _ = told(transcript, clicks, runs, now=70)

    assert ids == [
        "feed:u-photo",
        "feed:found",
        "click:c-analyse",
        "feed:none-1",
        "click:c-more-1",
        "feed:none-2",
        "click:c-more-2",
        "feed:none-3",
        # Drawn in the turn before its run was created, and after it ended.
        "feed:pre",
        "feed:after",
    ]
    # Seen: the message the run started with, what the run drew in its
    # turn while it went, the reply the engine marked as the graph's.
    lines = {e.step.id for e in transcript if "message" in e.step.type}
    seen = {"u-text", "op-line", "reply", "marked"}
    in_input = {i.removeprefix("feed:") for i in ids if i.startswith("feed:")}
    assert seen | in_input == lines
    assert not seen & in_input


def test_the_run_being_started_is_not_told_its_own_message() -> None:
    transcript, clicks, _ = thread_5ef2()
    ids, _ = told(transcript[:7], clicks, said="u-text", now=40.3)
    assert "feed:u-text" not in ids
    assert "feed:u-photo" in ids


def test_the_lines_are_worded_for_the_model() -> None:
    transcript, clicks, runs = thread_5ef2()
    entries, _ = journal(
        transcript,
        clicks,
        runs,
        graph="thread",
        cursor=START,
        labels=FeedLabels(
            clicked="[нажал: «{label}»]", buttons="[кнопки: {labels}]", image="[фото]"
        ),
        now=iso(70),
    )
    by_id = {
        _unversioned(e.id): {**e.message(), "id": _unversioned(e.id)} for e in entries
    }
    assert by_id["feed:u-photo"] == {
        "type": "human",
        "content": "[фото] пирамидка телефон",
        "id": "feed:u-photo",
    }
    assert by_id["feed:none-1"] == {
        "type": "ai",
        "name": "app",
        "content": "Сверил 20 — такого нет\n[кнопки: «Ещё 20»]",
        "id": "feed:none-1",
    }
    # A click is named: the model is told it was already pressed, not asked to act.
    assert by_id["click:c-more-1"] == {
        "type": "human",
        "name": "click",
        "content": "[нажал: «Ещё 20»]",
        "id": "click:c-more-1",
    }


def test_a_long_line_is_cut_and_its_buttons_are_kept() -> None:
    entries, _ = journal(
        [line("long", 1, output="x" * 2000, buttons=["Ещё 20"])],
        [],
        [],
        graph="thread",
        cursor=None,
        labels=FeedLabels(limit=50),
        now=iso(2),
    )
    [entry] = entries
    body, tail = entry.text.split("\n")
    assert len(body) == 50
    assert body.endswith("…")
    assert tail == "[buttons: «Ещё 20»]"


# ------------------------------------------------------------- told once


def test_a_replay_tells_the_same_ids() -> None:
    transcript, clicks, runs = thread_5ef2()
    first, _ = told(transcript, clicks, runs, now=70)
    again, _ = told(transcript, clicks, runs, now=70)
    assert first == again


def test_the_cursor_tells_nothing_twice_and_tells_what_came_after() -> None:
    transcript, clicks, runs = thread_5ef2()
    _, cursor = told(transcript, clicks, runs, now=70)
    assert told(transcript, clicks, runs, cursor=cursor, now=80)[0] == []

    later = [*transcript, line("new", 75, output="Готово")]
    more = [*clicks, click("c-late", 76, "Подробнее")]
    ids, _ = told(later, more, runs, cursor=cursor, now=80)
    assert ids == ["feed:new", "click:c-late"]


def test_a_line_stamped_before_the_cursor_but_sent_after_it_is_told() -> None:
    _, cursor = told([line("a", 10)], now=20)
    # Stamped at 15, appended to the transcript only after the cursor at 20.
    ids, _ = told([line("a", 10), line("late", 15)], cursor=cursor, now=30)
    assert ids == ["feed:late"]


def test_a_thread_that_ran_before_the_journal_is_not_caught_up() -> None:
    transcript, clicks, _ = thread_5ef2()
    # No cursor and no runs: a new thread, told from its first line.
    ids, _ = told(transcript, clicks, [], cursor=None, now=70)
    assert ids[0] == "feed:u-photo"
    # No cursor but runs: the thread ran before the journal existed.
    old = [run("turn-old", "u-old", -500, -400)]
    ids, cursor = told(transcript, clicks, old, cursor=None, now=70)
    assert ids == []
    assert cursor.at == iso(70)
    ids, _ = told([*transcript, line("next", 80)], clicks, old, cursor=cursor, now=90)
    assert ids == ["feed:next"]


# -------------------------------------------------------------- property


def random_feed(
    rng: random.Random,
) -> Tuple[List[TranscriptEntry], List[FeedClick], List[RunEntry], Dict[str, str]]:
    """A random conversation and, for each line, where it must end up."""
    transcript: List[TranscriptEntry] = []
    clicks: List[FeedClick] = []
    runs: List[RunEntry] = []
    where: Dict[str, str] = {}
    t = 0.0
    for n in range(rng.randint(1, 12)):
        t += rng.uniform(0.5, 5)
        kind = rng.choice(["app", "user", "click", "turn", "marked"])
        if kind == "app":
            transcript.append(line(f"app{n}", t))
            where[f"app{n}"] = "told"
        elif kind == "user":
            transcript.append(line(f"user{n}", t, type="user_message"))
            where[f"user{n}"] = "told"
        elif kind == "click":
            clicks.append(click(f"c{n}", t))
            where[f"c{n}"] = "told"
        elif kind == "marked":
            transcript.append(line(f"mk{n}", t, metadata={AGENT_MARK: "thread"}))
            where[f"mk{n}"] = "seen"
        else:
            said, turn = f"said{n}", f"turn{n}"
            transcript.append(line(said, t, type="user_message"))
            transcript.append(line(turn, t + 0.01, type="run", parent=said))
            where[said] = "seen"
            if rng.random() < 0.5:
                transcript.append(line(f"pre{n}", t + 0.02, parent=turn))
                where[f"pre{n}"] = "told"
            start = t + 0.05
            tool = f"tool{n}"
            transcript.append(line(tool, start + 0.1, type="tool", parent=turn))
            for k in range(rng.randint(0, 3)):
                at = start + 0.2 + k * 0.1
                transcript.append(
                    line(f"in{n}_{k}", at, parent=rng.choice([turn, tool]))
                )
                where[f"in{n}_{k}"] = "seen"
            end = start + 1
            runs.append(run(turn, said, start, end))
            if rng.random() < 0.5:
                transcript.append(line(f"post{n}", end + 0.2, parent=turn))
                where[f"post{n}"] = "told"
            t = end + 0.5
    return transcript, clicks, runs, where


def test_for_any_feed_nothing_goes_past_and_nothing_is_told_twice() -> None:
    for seed in range(300):
        rng = random.Random(seed)
        transcript, clicks, runs, where = random_feed(rng)
        end = max(
            [stamp(e.step.created_at) - T0 for e in transcript]
            + [stamp(c.at) - T0 for c in clicks]
        )
        # Told in one go, or in two runs split anywhere: the same lines, once.
        split = rng.uniform(0, end)
        first_t = [e for e in transcript if stamp(e.step.created_at) - T0 <= split]
        first_c = [c for c in clicks if stamp(c.at) - T0 <= split]
        known = [
            msgspec.structs.replace(
                r,
                ended_at=None
                if r.ended_at is None or r.ended_at > T0 + split
                else r.ended_at,
            )
            for r in runs
            if r.started_at <= T0 + split
        ]
        ids_1, cursor = told(first_t, first_c, known, now=split)
        ids_2, _ = told(transcript, clicks, runs, cursor=cursor, now=end + 1)
        whole, _ = told(transcript, clicks, runs, now=end + 1)

        expected = sorted(
            (f"click:{i}" if i.startswith("c") else f"feed:{i}")
            for i, place in where.items()
            if place == "told"
        )
        assert sorted(whole) == expected, seed
        # Told across two runs: each line once, none left out.
        assert sorted(ids_1 + ids_2) == expected, seed


def test_an_artifact_card_is_left_to_the_registry() -> None:
    """A card's feed step is the artifact's plain text: the graph reads artifacts itself."""
    card = line("card", 1, output="A1 · Photo search · phone — 20 cards, ¥10-49")
    card = TranscriptEntry(
        step=msgspec.structs.replace(card.step, artifact="A1"), actions=card.actions
    )
    ids, _ = told([card, line("found", 2)], now=5)
    assert ids == ["feed:found"]


def test_two_presses_of_one_button_are_two_clicks() -> None:
    """«20 more» pressed twice: one button id, two things the person did."""
    first = FeedClick(
        id="p1", action="more-btn", name="more", label="20 more", at=iso(1)
    )
    again = FeedClick(
        id="p2", action="more-btn", name="more", label="20 more", at=iso(3)
    )
    ids, cursor = told([], [first], now=2)
    assert ids == ["click:p1"]
    ids, _ = told([], [first, again], cursor=cursor, now=4)
    assert ids == ["click:p2"]


# ------------------------------------------------- review 23.12 (Fable)


def test_a_redrawn_line_is_told_again_as_a_new_line_at_its_new_place() -> None:
    """«Checked 20» redrawn as «Checked 40» under the same step id: the model
    gets the new text, after the click that caused it -- not lost in the
    cursor's window, not swapped into the old place of the history."""
    first = line("result", 10, output="Checked 20 - none")
    ids_1, cursor = told([first], now=11)
    redrawn = dataclasses.replace(
        first,
        step=msgspec.structs.replace(first.step, output="Checked 40 - none"),
        changed_at=iso(20),
    )
    more = click("c-more", 15, "20 more")
    entries, _ = journal(
        [redrawn], [more], [], graph="thread", cursor=cursor, labels=LABELS, now=iso(21)
    )
    assert [_unversioned(e.id) for e in entries] == ["click:c-more", "feed:result"]
    assert entries[1].text == "Checked 40 - none"
    assert entries[1].id != "feed:result"
    assert entries[1].id not in ids_1
    # The same text again is the same version: told once.
    assert told([redrawn], [more], cursor=_, now=22)[0] == []


def test_a_line_the_application_marks_is_never_told() -> None:
    """A placeholder removed later, or a line the button already says."""
    ids, _ = told([line("wait", 1, metadata={FEED_SKIP: True}), line("kept", 2)], now=3)
    assert ids == ["feed:kept"]


def test_an_empty_line_is_not_told() -> None:
    ids, _ = told([line("blank", 1, output=" "), line("kept", 2)], now=3)
    assert ids == ["feed:kept"]


def test_a_long_journal_is_bounded_with_a_count_of_what_came_before() -> None:
    transcript = [line(f"l{i}", i) for i in range(10)]
    entries, _ = journal(
        transcript,
        [],
        [],
        graph="thread",
        cursor=START,
        labels=FeedLabels(max_lines=4, more="[… and {n} earlier]"),
        now=iso(20),
    )
    assert entries[0].text == "[… and 7 earlier]"
    assert [_unversioned(e.id) for e in entries][1:] == [
        "feed:l7",
        "feed:l8",
        "feed:l9",
    ]


def test_repeated_presses_held_for_one_run_are_one_line_with_a_count() -> None:
    presses = [
        FeedClick(id=f"p{i}", name="mark", label="in report", at=iso(i), count=1)
        for i in range(3)
    ]
    from chainlit.ws.agent_runs import AgentRunsState

    state = AgentRunsState()
    for press in presses:
        state.add_click("thread", press)
    held = state.graphs["thread"].clicks
    assert len(held) == 1
    # The first press's id and place, the count of all three.
    assert (held[0].count, held[0].id, held[0].at) == (3, "p0", iso(0))
    entries, _ = journal(
        [], held, [], graph="thread", cursor=START, labels=LABELS, now=iso(5)
    )
    assert entries[0].text == "[clicked: «in report»] \u00d73"


# ------------------------------------------- re-check 24.12 (Fable)


def press_at(
    id: str, at: float, *, name: str = "new", payload: object = None
) -> FeedClick:
    return FeedClick(
        id=id,
        name=name,
        label="New search · 5 credits",
        at=iso(at),
        last=iso(at),
        for_id="m1",
        key=click_key(payload),
    )


def test_a_press_after_the_run_was_told_is_told_to_the_next_one_once() -> None:
    """c1 told to run 1; c2 pressed before run 1's first checkpoint merges into
    c1. Run 1 subtracts the one press it was told: run 2 is told c2 alone --
    under an id of its own, so run 1's line in the history stays as it was,
    and after the cursor's floor though c1 was pressed long before it."""
    state = AgentRunsState()
    state.add_click("thread", press_at("c1", 0))
    held = state.graphs["thread"].clicks
    first, cursor = journal(
        [], held, [], graph="thread", cursor=START, labels=LABELS, now=iso(LAG + 300)
    )
    told_1 = {c.id: c.count for c in held}
    state.add_click("thread", press_at("c2", LAG + 301))
    state.told_clicks("thread", told_1)
    second, _ = journal(
        [],
        state.graphs["thread"].clicks,
        [],
        graph="thread",
        cursor=cursor,
        labels=LABELS,
        now=iso(LAG + 400),
    )
    assert [e.id for e in first] == ["click:c1"]
    assert [(e.id, e.text) for e in second] == [
        ("click:c1+1", "[clicked: «New search · 5 credits»]")
    ]
    assert second[0].click is not None
    assert second[0].click.count == 1
    # A late apply of a run told fewer presses moves nothing back.
    state.told_clicks("thread", {"c1": 0})
    assert state.graphs["thread"].clicks[0].told == 1
    # Told all: nothing held.
    state.told_clicks("thread", {"c1": 2})
    assert state.graphs["thread"].clicks == []


def test_one_button_under_three_cards_is_three_clicks() -> None:
    """«Check the seller» for three cards: the card is in the payload. A set
    re-sent on every toggle is state, not which button: one click."""
    state = AgentRunsState()
    for i, card in enumerate(["a", "b", "c"]):
        state.add_click(
            "thread", press_at(f"s{i}", i, name="supplier", payload={"item_id": card})
        )
    for i in range(3):
        state.add_click(
            "thread",
            # The shape CardsComposer/SkuRows send: the whole set, and the aid.
            press_at(
                f"t{i}",
                10 + i,
                name="mark",
                payload={"picked": list(range(i)), "excluded": [], "aid": "A1"},
            ),
        )
    held = state.graphs["thread"].clicks
    assert [(c.id, c.count) for c in held] == [
        ("s0", 1),
        ("s1", 1),
        ("s2", 1),
        ("t0", 3),
    ]


def test_a_faded_button_is_not_offered() -> None:
    entry = line("found", 1, buttons=["Analyse", "20 more"])
    entry.actions[0] = msgspec.structs.replace(entry.actions[0], disabled=True)
    entries, _ = journal(
        [entry], [], [], graph="thread", cursor=START, labels=LABELS, now=iso(2)
    )
    assert entries[0].buttons == ("20 more",)
    assert "Analyse" not in entries[0].text


def test_a_redraw_rebuilt_from_its_row_is_told_where_it_now_stands() -> None:
    """After a cold resume the transcript has no ``changed_at``: the time of
    the redraw comes with the row's metadata, and the cursor's floor does
    not swallow the new text."""
    first = line("result", 10, output="Checked 20 - none")
    _, cursor = told([first], now=11)
    rebuilt = line(
        "result",
        10,
        output="Checked 40 - none",
        metadata={FEED_CHANGED: iso(LAG + 500)},
    )
    entries, _ = journal(
        [rebuilt],
        [],
        [],
        graph="thread",
        cursor=FeedCursor(at=iso(LAG + 400), seen=cursor.seen),
        labels=LABELS,
        now=iso(LAG + 501),
    )
    assert [e.text for e in entries] == ["Checked 40 - none"]
