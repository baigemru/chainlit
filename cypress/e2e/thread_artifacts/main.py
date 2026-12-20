# Russian copy is the product's language, not a confusable: the demo speaks it.
# ruff: noqa: RUF001
"""One thread, many searches: the demo of ``cl.Artifacts``.

The fork's prototype puts topics and artifacts into the engine -- the chip
over the composer, the registry, the tree in the history, the limit bar, the
artifact card in the feed -- and this application is what drives them for
the owner to look at and for Cypress to walk through. Everything a real
product would ask a catalogue or a model for is faked here: ``fake.py`` is
the catalogue, ``rules.py`` is the agent. No TMAPI, no LLM, no credits.

What the demo does *not* do is keep its own copy of the tree. Topics,
artifacts, the active address and the counters are read back from
``cl.Artifacts.state()`` every time; the session holds only what the engine
cannot know -- the query, the page and the filter of each search -- which is
enough to rebuild any tab with the deterministic generator. That is the split
the plan draws (§1.2): the engine owns the projection, the application owns
the data, and two equal truths never exist.

Tabs are ``art-{aid}`` slots of the existing panel, not persisted
(``persist=False``): the generator rebuilds one on demand, so storing twenty
to sixty cards per tab as blobs would buy nothing. A tab the user closed is
rebuilt by ``@cl.on_artifact_select``, which the engine calls only when the
chosen artifact's slot is not open.

Run it as the harness does, from the repository root::

    CHAINLIT_APP_ROOT=cypress/e2e/thread_artifacts \\
      uv --project backend/chainlit run chainlit run \\
      cypress/e2e/thread_artifacts/main.py -h --port 8010

Log in as ``demo`` / ``demo``.
"""

from __future__ import annotations

import asyncio
import mimetypes
import os
from typing import Literal, Optional, Sequence

import fake
import rules

import chainlit as cl

os.environ.setdefault("CHAINLIT_AUTH_SECRET", "thread-artifacts-demo")  # nosec B105

#: What a new chat allows before ``/limits`` changes it. The owner's numbers
#: would live in ``billing_plans.json`` in the product; here they are the
#: plan's defaults.
DEFAULT_LIMITS = (3, 6, 20)
SEARCH_PRICE = "5 кредитов"
CHECK_PRICE = "2 кредита"
#: The active tab and the two before it stay open; older ones are closed so
#: that ten searches do not mean ten tabs.
OPEN_TABS = 3
#: A search stops offering "ещё 20" after this many pages.
MAX_PAGES = 5
#: The pause between progress steps: long enough to see the bar move and
#: for Cypress to catch ``running``, short enough not to bore anyone.
STEP = 0.4

KIND_LABEL = {
    "search_photo": "Поиск по фото",
    "search_text": "Поиск по описанию",
    "shortlist": "Шорт-лист",
    "supplier_check": "Проверка продавца",
}


# --------------------------------------------------------------------------
# Reading the engine's tree
# --------------------------------------------------------------------------
#
# All in one place, so that if the model's attribute names drift from the
# frame's there is one function to fix rather than every flow.


def _state():
    return cl.Artifacts.state()


def _topics():
    return list(_state().topics)


def _nodes():
    return list(_state().artifacts)


def _node(aid: str):
    return next((n for n in _nodes() if n.id == aid), None)


def _topic(tid: str):
    return next((t for t in _topics() if t.id == tid), None)


def _last_root(tid: str) -> Optional[str]:
    roots = [n.id for n in _nodes() if n.topic == tid and n.parent is None]
    return roots[-1] if roots else None


def _root_of(aid: str) -> str:
    """Children are one level deep in the demo: a child's parent is a search."""
    node = _node(aid)
    return node.parent if node is not None and node.parent else aid


def _child(root: str, kind: str) -> Optional[str]:
    return next((n.id for n in _nodes() if n.parent == root and n.kind == kind), None)


def _target(address) -> Optional[str]:
    """The search a message is about: the chip's artifact, or its topic's last."""
    if address is None:
        return None
    if address.aid and _node(address.aid) is not None:
        return _root_of(address.aid)
    return _last_root(address.topic)


async def _put(aid: str, **changes) -> None:
    """Upsert an existing node, restating what the call does not change.

    ``upsert`` states a node whole -- its ``status`` defaults to ``running``
    -- so an update that forgot to repeat ``ready`` would put a finished
    search back into progress.
    """
    node = _node(aid)
    assert node is not None, aid
    fields = dict(
        topic=node.topic,
        kind=node.kind,
        title=node.title,
        parent=node.parent,
        status=node.status,
        summary=node.summary,
        slot=node.slot,
        badge=node.badge,
    )
    fields.update(changes)
    await cl.Artifacts.upsert(aid, **fields)


# --------------------------------------------------------------------------
# The application's own state: what the generator needs, nothing more
# --------------------------------------------------------------------------


def _searches() -> dict:
    """``{aid: {"q", "product", "pages", "max"}}`` -- words, never cards."""
    return cl.user_session.get("searches") or {}


def _save_search(aid: str, **values) -> None:
    searches = _searches()
    searches[aid] = {**searches.get(aid, {}), **values}
    cl.user_session.set("searches", searches)


def _products() -> dict:
    """``{topic: product}``: which catalogue word a topic answers to."""
    return cl.user_session.get("topic_products") or {}


def _found(root: str) -> list[fake.Card]:
    s = _searches()[root]
    return fake.pages(s["q"], s["product"], s["pages"])


def _shown(root: str) -> list[fake.Card]:
    return fake.cheaper(_found(root), _searches()[root].get("max"))


def _pool(root: str) -> list[fake.Card]:
    """What a shortlist or a check picks from: the filtered cards, or all.

    "Дешевле 5" on phones leaves nothing, and a shortlist of nothing -- or
    the best seller of nothing -- is an ``IndexError``, not an answer.
    """
    return _shown(root) or _found(root)


# --------------------------------------------------------------------------
# Tabs
# --------------------------------------------------------------------------


def _tab_props(aid: str) -> dict:
    node = _node(aid)
    root = _root_of(aid)
    s = _searches()[root]
    base = {
        "aid": aid,
        "topic": node.topic,
        "topicTitle": _topic(node.topic).title,
        "title": node.title,
    }
    if node.kind == "shortlist":
        picks = fake.shortlist(_pool(root))
        return {
            **base,
            "mode": "shortlist",
            "root": root,
            "cards": [c.as_props() for c in picks],
            "total": len(picks),
        }
    if node.kind == "supplier_check":
        best = fake.shortlist(_pool(root))[0]
        return {
            **base,
            "mode": "supplier",
            "root": root,
            "supplier": fake.supplier(best.seller),
            "cards": [c.as_props() for c in _pool(root) if c.seller == best.seller],
        }
    shown = _shown(root)
    chips = [{"key": "max", "label": f"дешевле ¥{s['max']}"}] if s.get("max") else []
    return {
        **base,
        "mode": "search",
        "cards": [c.as_props() for c in shown],
        "total": len(_found(root)),
        "chips": chips,
        "canMore": s["pages"] < MAX_PAGES,
    }


async def show_tab(aid: str, activate: bool | Literal["force"] = True) -> None:
    """(Re)build the tab of ``aid`` and keep only the latest few open.

    The same function serves the agent's own switch and the engine's hook:
    a closed tab and a tab never built are the same thing to rebuild.
    """
    node = _node(aid)
    slot = f"art-{aid}"
    # Closed before the new one opens, so the strip never shows one tab too
    # many for a frame.
    tabs = [a for a in cl.user_session.get("tabs") or [] if a != aid] + [aid]
    for old in tabs[:-OPEN_TABS]:
        if cl.Sidebar.state().slot(f"art-{old}") is not None:
            await cl.Sidebar.close_slot(f"art-{old}")
    cl.user_session.set("tabs", tabs[-OPEN_TABS:])
    await cl.Sidebar.set_slot(
        slot,
        [
            cl.CustomElement(
                name="SearchResults",
                # Stable: a refresh ("ещё 20", a filter) updates the mounted
                # element's props instead of remounting it.
                id=f"panel-art-{aid}",
                props=_tab_props(aid),
            )
        ],
        title=f"{node.topic} · {aid} · {node.title}",
        activate=activate,
        persist=False,
    )


# --------------------------------------------------------------------------
# Cards in the feed
# --------------------------------------------------------------------------


def _thumbs(found: Sequence[fake.Card]) -> list:
    return [
        cl.ArtifactThumb(url=c.image, price=f"¥{c.price}", label=c.title)
        for c in found[:4]
    ]


def _search_card(root: str, kind: str):
    found, shown = _found(root), _shown(root)
    return cl.ArtifactCard(
        kind_label=KIND_LABEL[kind],
        facts=[
            cl.ArtifactFact("карточек", str(len(found))),
            cl.ArtifactFact("цены", fake.price_range(found)),
            cl.ArtifactFact("фабрик", str(fake.factories(found))),
            cl.ArtifactFact("MOQ", fake.moq_range(found)),
        ],
        thumbs=_thumbs(shown),
        more=max(0, len(shown) - 4),
        actions=[
            cl.Action(
                name="open_artifact",
                label=f"Смотреть {len(shown)} карточек",
                payload={"aid": root},
                variant="primary",
            ),
            cl.Action(
                name="analyze", label="Давай я разберу выдачу", payload={"aid": root}
            ),
            cl.Action(
                name="shortlist", label="Собрать шорт-лист", payload={"aid": root}
            ),
        ],
    )


def _search_summary(root: str) -> str:
    found = _found(root)
    return (
        f"{len(found)} карточек, {fake.price_range(found)}, "
        f"{fake.factories(found)} фабрик"
    )


async def _progress(aid: str, kind: str, texts: Sequence[tuple[float, str]]) -> None:
    for value, text in texts:
        await asyncio.sleep(STEP)
        await _put(
            aid,
            status="running",
            card=cl.ArtifactCard(
                kind_label=KIND_LABEL[kind], progress=value, progress_text=text
            ),
        )


# --------------------------------------------------------------------------
# Flows
# --------------------------------------------------------------------------


async def limit_notice() -> None:
    """The app's half of the limit; the fork's ``LimitBar`` is the other half.

    Said before anything is spent -- the check is ``can_add`` ahead of the
    search, never a refund after it.
    """
    limits = _state().limits
    parts = []
    if limits is not None:
        for name, word in (("searches", "Поисков"), ("topics", "тем")):
            count = getattr(limits, name)
            if count.max is not None:
                parts.append(f"{word} {count.used} из {count.max}")
    await cl.Message(
        content="В этом чате больше не ищем. "
        + (" · ".join(parts) + ". " if parts else "")
        + "Деньги не списаны.\n\nВопросы по найденному задавайте здесь, "
        "а новый поиск — в новом чате.",
        actions=[cl.Action(name="continue_found", label="Продолжить с тем, что нашли")],
    ).send()


async def run_search(
    product: str, query: str, kind: str, related: Sequence[str] = ()
) -> None:
    """A new topic with one root search in it, card first, results after."""
    if not cl.Artifacts.can_add(root=True, new_topic=True):
        await limit_notice()
        return
    spec = fake.PRODUCTS[product]
    tid = cl.Artifacts.next_topic_id()
    aid = cl.Artifacts.next_id()
    try:
        await cl.Artifacts.upsert_topic(tid, spec.label, related=list(related))
        await cl.Artifacts.upsert(
            aid,
            topic=tid,
            kind=kind,
            title=spec.label,
            status="running",
            slot=f"art-{aid}",
            select=True,
            card=cl.ArtifactCard(
                kind_label=KIND_LABEL[kind],
                progress=0.1,
                progress_text=f"Ищу в каталоге 1688 · {SEARCH_PRICE}",
            ),
        )
    except cl.ArtifactLimitError:
        # ``can_add`` said yes and the model said no: only a parallel turn
        # can do that. The model is the truth.
        await limit_notice()
        return
    cl.user_session.set("topic_products", {**_products(), tid: product})
    _save_search(aid, q=query, product=product, pages=1, max=None)

    await _progress(
        aid, kind, [(0.4, "Ищу в каталоге 1688…"), (0.7, "Отбираю 20 карточек…")]
    )
    await show_tab(aid)
    # «Всё в этом чате» joins the panel once there is something in it, as its
    # last tab. Pinning again is a no-op, and the engine keeps it across a
    # reload and a cold resume -- ``resume`` does not pin it.
    await cl.Artifacts.pin_registry_tab()
    await _put(
        aid,
        status="ready",
        summary=_search_summary(aid),
        badge=str(len(_found(aid))),
        card=_search_card(aid, kind),
    )


async def more(root: str) -> None:
    """ "Ещё 20" is a page of the same artifact, not a new search or a new card."""
    s = _searches()[root]
    if s["pages"] >= MAX_PAGES:
        await cl.Message(
            content=f"Больше {MAX_PAGES * fake.PAGE_SIZE} "
            "карточек по этому запросу не показываю."
        ).send()
        return
    _save_search(root, pages=s["pages"] + 1)
    await show_tab(root)
    await _put(
        root,
        summary=_search_summary(root),
        badge=str(len(_found(root))),
        card=_search_card(root, _node(root).kind),
    )


async def cheaper(root: str, price: Optional[int]) -> None:
    """A free refinement: the same cards, a chip over them, nothing charged."""
    if price is None:
        await cl.Message(content="Дешевле скольки? Например: «дешевле 600».").send()
        return
    _save_search(root, max=price)
    await show_tab(root)
    await _put(root, card=_search_card(root, _node(root).kind))
    await cl.Message(
        content=f"Осталось {len(_shown(root))} из {len(_found(root))} — фильтр "
        f"«дешевле ¥{price}» над карточками в {root}. Бесплатно."
    ).send()


async def clear_filter(root: str) -> None:
    _save_search(root, max=None)
    await show_tab(root)
    await _put(root, card=_search_card(root, _node(root).kind))


async def analyze(root: str) -> None:
    shown = _shown(root)
    cheap = sorted(shown, key=lambda c: c.price)[:3]
    lines = "\n".join(
        f"- {c.title} — ¥{c.price}, MOQ {c.moq}, {c.seller}"
        + (" (фабрика)" if c.factory else "")
        for c in cheap
    )
    await cl.Message(
        content=f"Разбор {root}: {len(shown)} карточек, {fake.price_range(shown)}, "
        f"фабрик {fake.factories(shown)}, MOQ {fake.moq_range(shown)}.\n\n"
        f"Дешевле всех:\n{lines}\n\nСобрать из них шорт-лист?"
    ).send()


async def _child_artifact(
    root: str, kind: str, title: str, price_text: str, ready
) -> None:
    """A child of a search: one per kind, and asked for twice it is shown again."""
    existing = _child(root, kind)
    node = _node(root)
    if existing is not None:
        await cl.Artifacts.select(node.topic, existing)
        await show_tab(existing)
        return
    if not cl.Artifacts.can_add(root=False):
        await limit_notice()
        return
    aid = cl.Artifacts.next_id(parent=root)
    try:
        await cl.Artifacts.upsert(
            aid,
            topic=node.topic,
            kind=kind,
            title=title,
            parent=root,
            status="running",
            slot=f"art-{aid}",
            select=True,
            card=cl.ArtifactCard(
                kind_label=KIND_LABEL[kind], progress=0.3, progress_text=price_text
            ),
        )
    except cl.ArtifactLimitError:
        await limit_notice()
        return
    await _progress(aid, kind, [(0.8, price_text)])
    await show_tab(aid)
    await ready(aid)


async def shortlist(root: str) -> None:
    async def ready(aid: str) -> None:
        picks = fake.shortlist(_pool(root))
        await _put(
            aid,
            status="ready",
            badge=str(len(picks)),
            summary=f"{len(picks)} лучших из {root}, {fake.price_range(picks)}",
            card=cl.ArtifactCard(
                kind_label=KIND_LABEL["shortlist"],
                facts=[
                    cl.ArtifactFact("кандидатов", str(len(picks))),
                    cl.ArtifactFact("цены", fake.price_range(picks)),
                    cl.ArtifactFact("фабрик", str(fake.factories(picks))),
                ],
                thumbs=_thumbs(picks),
                more=max(0, len(picks) - 4),
                actions=[
                    cl.Action(
                        name="supplier_check",
                        label="Проверить продавца лучшего",
                        payload={"aid": aid},
                        variant="primary",
                    )
                ],
            ),
        )

    await _child_artifact(
        root, "shortlist", f"Шорт-лист из {root}", "Сравниваю карточки…", ready
    )


async def supplier_check(root: str) -> None:
    best = fake.shortlist(_pool(root))[0]

    async def ready(aid: str) -> None:
        s = fake.supplier(best.seller)
        await _put(
            aid,
            status="ready",
            badge=s["rating"],
            summary=f"{s['seller']}: {s['years']} лет, рейтинг {s['rating']}, "
            f"возвраты {s['returns']}",
            card=cl.ArtifactCard(
                kind_label=KIND_LABEL["supplier_check"],
                facts=[
                    cl.ArtifactFact("стаж", f"{s['years']} лет"),
                    cl.ArtifactFact("рейтинг", s["rating"]),
                    cl.ArtifactFact("тип", "фабрика" if s["factory"] else "посредник"),
                    cl.ArtifactFact("возвраты", s["returns"]),
                ],
                actions=[
                    cl.Action(
                        name="write_seller",
                        label="Написать продавцу",
                        payload={"aid": aid},
                    )
                ],
            ),
        )

    await _child_artifact(
        root,
        "supplier_check",
        f"Проверка: {best.seller}",
        f"Проверяю продавца · {CHECK_PRICE}",
        ready,
    )


async def about(tid: str) -> None:
    """A question about another topic, answered without touching the chip."""
    root = _last_root(tid)
    if root is None:
        return
    shown = _pool(root)
    best = fake.shortlist(shown)[0]
    topic = _topic(tid)
    where = f"{tid} · {topic.title}"
    if (sl := _child(root, "shortlist")) is not None:
        where += f" · шорт-лист {sl}"
    await cl.Message(
        content=f"В {where}: MOQ {fake.moq_range(shown)}, цены {fake.price_range(shown)}. "
        f"Лучший — {best.seller}, ¥{best.price}, MOQ {best.moq}."
    ).send()


async def ask_new(product: str, query: str, active_tid: str, root: str) -> None:
    """New goods while something is chosen: the user picks, the price is on the button."""
    if not cl.Artifacts.can_add(root=True, new_topic=True):
        await limit_notice()
        return
    spec = fake.PRODUCTS[product]
    msg = cl.Message(content=f"Это уточнение {root} или новый поиск: {spec.plural}?")
    msg.actions = [
        cl.Action(
            id=f"{msg.id}-new",
            name="new_search",
            label=f"Новый поиск: {spec.plural} · {SEARCH_PRICE}",
            variant="primary",
            payload={
                "q": msg.id,
                "product": product,
                "query": query,
                "related": active_tid,
            },
        ),
        cl.Action(
            id=f"{msg.id}-refine",
            name="refine_same",
            label=f"Уточнить {root} · бесплатно",
            variant="secondary",
            payload={"q": msg.id, "aid": root},
        ),
    ]
    await msg.send()


async def _answered(qid: str) -> bool:
    """A question is answered once: a second click must not buy a second search."""
    done = cl.user_session.get("answered") or []
    if qid in done:
        return True
    cl.user_session.set("answered", done + [qid])
    for suffix, name in (("new", "new_search"), ("refine", "refine_same")):
        await cl.Action(id=f"{qid}-{suffix}", name=name).remove()
    return False


_ACTIONS = {
    "more": more,
    "clear_filter": clear_filter,
    "shortlist": shortlist,
    "supplier": supplier_check,
    "analyze": analyze,
}


async def _run_action(turn: rules.Turn, root: str) -> None:
    if turn.action == "cheaper" or turn.op == "cheaper":
        await cheaper(root, turn.number)
    else:
        await _ACTIONS[turn.action or turn.op](root)


HINT = "Пришлите фото товара или напишите, что ищем — например, «найди термокружку»."


# --------------------------------------------------------------------------
# Callbacks
# --------------------------------------------------------------------------


@cl.password_auth_callback
def auth(username: str, password: str) -> Optional[cl.User]:
    if (username, password) == ("demo", "demo"):
        return cl.User(identifier="demo")
    return None


@cl.on_chat_start
async def start() -> None:
    topics, searches, artifacts = DEFAULT_LIMITS
    await cl.Artifacts.set_limits(topics=topics, searches=searches, artifacts=artifacts)


@cl.on_chat_resume
async def resume(thread) -> None:
    """The engine restored the tree; the open tab is ours to rebuild, quietly."""
    address = cl.Artifacts.address()
    if address is not None and (aid := address.aid or _last_root(address.topic)):
        if _root_of(aid) in _searches():
            await show_tab(aid, activate=False)


@cl.on_artifact_select
async def on_select(address, op: str) -> None:
    """Called only when the chosen artifact's tab is not open: rebuild it.

    ``open`` is the user's explicit "show me", which may raise the panel even
    on a phone; ``select`` only fills the tab behind the feed.
    """
    if address is None:
        return
    aid = address.aid or _last_root(address.topic)
    if aid is None or _root_of(aid) not in _searches():
        return
    await show_tab(aid, activate="force" if op == "open" else False)


def _is_image(element) -> bool:
    """By the browser's type, or by the name when the browser sent none."""
    mime = element.mime or mimetypes.guess_type(element.name or "")[0] or ""
    return mime.startswith("image/")


@cl.on_message
async def on_message(message: cl.Message) -> None:
    address = message.address
    active = address.topic if address is not None else None
    photo = any(_is_image(el) for el in message.elements or [])
    turn = rules.decide(
        message.content or "",
        has_photo=photo,
        topics=[rules.TopicView(t, p) for t, p in _products().items()],
        active=active,
        last_mention=cl.user_session.get("last_mention"),
    )
    # A mention counts towards a switch only if the next message is about
    # the same topic; anything else in between breaks the run.
    cl.user_session.set("last_mention", turn.topic if turn.op == "about" else None)
    root = _target(address)

    match turn.op:
        case "limits":
            topics, searches, artifacts = turn.limits
            await cl.Artifacts.set_limits(
                topics=topics, searches=searches, artifacts=artifacts
            )
            await cl.Message(
                content=f"Лимиты чата: тем {topics}, поисков {searches}, "
                f"артефактов {artifacts}."
            ).send()
        case "photo":
            n = (cl.user_session.get("photos") or 0) + 1
            cl.user_session.set("photos", n)
            await run_search(
                turn.product, f"photo-{n}|{message.content}", "search_photo"
            )
        case "search":
            await run_search(turn.product, message.content, "search_text")
        case "ask_new":
            await ask_new(turn.product, message.content, active, root)
        case "about":
            await about(turn.topic)
        case "switch":
            target = _last_root(turn.topic)
            if target is None:
                return
            # The agent's own switch: no message in the feed -- the chip
            # flashing is the signal. The engine does not call the hook for
            # this, so the tab is the demo's to bring forward.
            await cl.Artifacts.select(turn.topic, target)
            await show_tab(target)
            if turn.action is not None:
                await _run_action(turn, target)
            else:
                await about(turn.topic)
        case "more" | "cheaper" | "clear_filter" | "shortlist" | "supplier" | "analyze":
            if root is None:
                await cl.Message(
                    content="К какой выдаче? Выберите тему в чипе "
                    "над полем ввода. " + HINT
                ).send()
                return
            await _run_action(turn, root)
        case "refine_hint":
            await cl.Message(
                content=f"Это тема {active}. Могу показать ещё 20 («ещё 20»), "
                "отфильтровать («дешевле 600»), собрать шорт-лист или проверить "
                "продавца."
            ).send()
        case "nowhere":
            await cl.Message(
                content="Не понял, к какой теме это. Выберите тему в "
                "чипе над полем ввода или напишите, какой товар ищем."
            ).send()
        case _:
            await cl.Message(content=HINT).send()


def _aid(action: cl.Action) -> Optional[str]:
    aid = action.payload.get("aid")
    if aid is None or _node(aid) is None:
        return None
    return aid


@cl.action_callback("open_artifact")
async def on_open(action: cl.Action) -> None:
    if (aid := _aid(action)) is not None:
        await cl.Artifacts.select(_node(aid).topic, aid)
        await show_tab(aid, activate="force")


@cl.action_callback("analyze")
async def on_analyze(action: cl.Action) -> None:
    if (aid := _aid(action)) is not None:
        await analyze(_root_of(aid))


@cl.action_callback("shortlist")
async def on_shortlist(action: cl.Action) -> None:
    if (aid := _aid(action)) is not None:
        await shortlist(_root_of(aid))


@cl.action_callback("supplier_check")
async def on_supplier(action: cl.Action) -> None:
    if (aid := _aid(action)) is not None:
        await supplier_check(_root_of(aid))


@cl.action_callback("more")
async def on_more(action: cl.Action) -> None:
    if (aid := _aid(action)) is not None:
        await more(_root_of(aid))


@cl.action_callback("refine_clear")
async def on_refine_clear(action: cl.Action) -> None:
    if (aid := _aid(action)) is not None:
        await clear_filter(_root_of(aid))


@cl.action_callback("write_seller")
async def on_write_seller(action: cl.Action) -> None:
    await cl.Message(
        content="Черновик письма продавцу появится здесь — в демо это заглушка."
    ).send()


@cl.action_callback("new_search")
async def on_new_search(action: cl.Action) -> None:
    p = action.payload
    if await _answered(p["q"]):
        return
    await run_search(p["product"], p["query"], "search_text", related=[p["related"]])


@cl.action_callback("refine_same")
async def on_refine_same(action: cl.Action) -> None:
    if await _answered(action.payload["q"]) or (aid := _aid(action)) is None:
        return
    await cl.Artifacts.select(_node(aid).topic, aid)
    await cl.Message(
        content=f"Уточняем {aid}: «дешевле 600», «ещё 20» или "
        "«собери шорт-лист» — бесплатно."
    ).send()


@cl.action_callback("continue_found")
async def on_continue(action: cl.Action) -> None:
    lines = "\n".join(f"- {t.id} · {t.title}" for t in _topics())
    await cl.Message(
        content=f"Продолжаем с найденным:\n{lines}\n\nВыберите тему в "
        "чипе над полем ввода и спрашивайте."
    ).send()
