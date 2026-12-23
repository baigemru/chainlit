# Russian copy is the product's language, not a confusable: the demo speaks it.
# ruff: noqa: RUF001, RUF002, RUF003
"""The demo's "agent": what one message is about, decided by rules.

No model reads anything here, and no engine API is touched, on purpose: the
fork's prototype is about how many searches and artifacts *live* in one
thread -- the registry, the topic's tab, the tabs, the limit -- and a model would
only make the demo slower and its e2e flaky. The rules are the product
document's ("Когда агент сам меняет активную тему", "К чему относится
сообщение") cut down to what a regex can decide:

* a photo is always a new search in a new topic;
* an explicit operation ("ещё 20", "дешевле 600", "шорт-лист", "проверь
  продавца") works on the artifact the address points at;
* a question about another topic is answered from that topic **without**
  switching -- the address is the user's, and a passing question does not
  move it;
* the agent switches the topic itself only on a second message in a row
  about it, or on a verb of action plus its word ("собери шорт-лист по
  телефонам");
* a product no topic holds, while something is active, is a question with a
  price on the button -- "refine what we have" is free, "search anew" is not,
  and the user picks.

Kept apart from ``main.py`` so it can be run, and argued with, before the
engine half of the prototype exists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Sequence

import fake

Op = Literal[
    "limits",
    "photo",
    "search",
    "ask_new",
    "about",
    "switch",
    "more",
    "cheaper",
    "clear_filter",
    "shortlist",
    "supplier",
    "analyze",
    "refine_hint",
    "nowhere",
    "fallback",
]
Action = Literal["more", "cheaper", "clear_filter", "shortlist", "supplier", "analyze"]

_LIMITS = re.compile(r"^/limits\s+(\d+)\s+(\d+)\s+(\d+)\s*$")
_ACTIONS: tuple[tuple[Action, re.Pattern[str]], ...] = (
    ("more", re.compile(r"\bещ[её]\s*20\b|\bещ[её] карточ|\bбольше карточ|\bдальше\b")),
    ("cheaper", re.compile(r"дешевле")),
    ("clear_filter", re.compile(r"сними фильтр|без фильтр|все цены")),
    ("shortlist", re.compile(r"шорт")),
    ("supplier", re.compile(r"продав|поставщик")),
    ("analyze", re.compile(r"разбер")),
)
#: Words that make a mention of another topic an instruction rather than a
#: question: "вернёмся к телефонам" switches, "а у телефонов MOQ?" does not.
_SWITCH = re.compile(r"верн[её]мся|переключ|давай по|собери|проверь|покажи")


@dataclass(frozen=True)
class TopicView:
    """What the rules need to know of one topic."""

    id: str
    product: str


@dataclass(frozen=True)
class Turn:
    op: Op
    #: The topic the turn is about, when it is not the active one.
    topic: str | None = None
    #: The product a new search would be for.
    product: str | None = None
    #: The operation to run after a switch ("собери шорт-лист по телефонам").
    action: Action | None = None
    number: int | None = None
    limits: tuple[int, int, int] | None = None


def action_of(text: str) -> Action | None:
    low = text.lower()
    for name, pattern in _ACTIONS:
        if pattern.search(low):
            return name
    return None


def decide(
    text: str,
    *,
    has_photo: bool,
    topics: Sequence[TopicView],
    active: str | None,
    last_mention: str | None,
) -> Turn:
    """One message → one turn. ``active`` is the topic of the message's address."""
    text = text.strip()
    if m := _LIMITS.match(text):
        return Turn("limits", limits=(int(m[1]), int(m[2]), int(m[3])))

    if has_photo:
        return Turn("photo", product=fake.detect(text) or fake.PHOTO_DEFAULT)

    by_product = {t.product: t.id for t in topics}  # the latest topic wins
    active_product = next((t.product for t in topics if t.id == active), None)
    named = fake.mentioned(text)
    action = action_of(text)

    # Another topic, named while the active one is not: a question about it,
    # or -- with a verb, or the second time running -- a switch to it.
    if active_product not in named:
        other = next(
            (
                by_product[p]
                for p in named
                if p in by_product and by_product[p] != active
            ),
            None,
        )
        if other is not None:
            if _SWITCH.search(text.lower()) or action or last_mention == other:
                return Turn(
                    "switch", topic=other, action=action, number=_num(text, action)
                )
            return Turn("about", topic=other)

    if action is not None:
        return Turn(action, number=_num(text, action))

    product = fake.detect(text)
    if product is not None and product not in by_product:
        # Nothing to refine when nothing is chosen: go straight to the search.
        return Turn("search" if active is None else "ask_new", product=product)
    if product is not None and product == active_product:
        return Turn("refine_hint")
    if active is None and topics:
        return Turn("nowhere")
    return Turn("fallback")


def _num(text: str, action: Action | None) -> int | None:
    return fake.first_number(text) if action == "cheaper" else None
