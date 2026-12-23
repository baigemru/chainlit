# Russian copy is the product's language, not a confusable: the demo speaks it.
# ruff: noqa: RUF001
"""A fake 1688 catalogue for the thread-artifacts demo.

Deterministic by ``(query, page)`` and nothing else, so that a tab closed by
the user -- or lost to a cold resume -- can be rebuilt from the few words the
session keeps. That is the whole reason it exists in this shape: the session
must not hold the cards themselves, because ``user_session`` rides thread
metadata and thread metadata rides every page of the history list.

The seed is ``zlib.crc32`` and not ``hash()``: string hashing is randomised
per process, and a demo restarted between a search and its "more 20" would
otherwise show a different first page under the same tab.

No network, no images from outside: thumbnails are the SVGs in
``public/thumbs/``, served by the app's own ``/public`` route. URLs rather
than ``data:`` ones, because the engine refuses an inline image on a card
that lives in thread metadata.
"""

from __future__ import annotations

import random
import re
import zlib
from dataclasses import asdict, dataclass

PAGE_SIZE = 20
THUMBS_PER_KIND = 3


@dataclass(frozen=True)
class Product:
    """One kind of goods the demo can "find"."""

    key: str
    #: Topic title, as the registry and the topic tab show it.
    label: str
    #: Word stems a message is recognised by. Stems, because Russian inflects:
    #: "чехлы", "чехол", "чехлов" share none of their endings.
    stems: tuple[str, ...]
    titles: tuple[str, ...]
    price: tuple[int, int]
    moq: tuple[int, ...]
    #: Genitive plural for the question button: "Новый поиск: чехлы".
    plural: str


PRODUCTS: dict[str, Product] = {
    p.key: p
    for p in (
        Product(
            key="phone",
            label="Смартфон",
            stems=("телефон", "смартфон", "мобильн"),
            titles=(
                "Смартфон 6.7″ 8/256 ГБ, AMOLED",
                "Смартфон 6.5″ 6/128 ГБ, NFC",
                "Смартфон с тройной камерой 108 Мп",
                "Смартфон 5G, 12/512 ГБ, 120 Гц",
                "Смартфон защищённый IP68, 6/128 ГБ",
            ),
            price=(410, 980),
            moq=(1, 2, 5, 10, 50),
            plural="смартфоны",
        ),
        Product(
            key="case",
            label="Чехлы",
            stems=("чехл", "чехол", "бампер"),
            titles=(
                "Чехол силиконовый матовый",
                "Чехол-книжка из экокожи",
                "Чехол противоударный с кольцом",
                "Чехол прозрачный MagSafe",
                "Чехол с подставкой, карбон",
            ),
            price=(4, 38),
            moq=(10, 50, 100, 200),
            plural="чехлы",
        ),
        Product(
            key="charger",
            label="Зарядки",
            stems=("заряд", "адаптер", "блок питания"),
            titles=(
                "Зарядка GaN 65 Вт, 2×USB-C",
                "Зарядка 20 Вт PD, USB-C",
                "Беспроводная зарядка 15 Вт",
                "Автомобильная зарядка 45 Вт",
            ),
            price=(12, 95),
            moq=(10, 20, 100),
            plural="зарядки",
        ),
        Product(
            key="lamp",
            label="Ночники",
            stems=("ночник", "светильник", "капибар"),
            titles=(
                "Ночник «Капибара», силикон, USB",
                "Ночник-проектор звёздное небо",
                "Ночник с датчиком движения",
                "Ночник «Луна» 3D, 16 цветов",
            ),
            price=(9, 64),
            moq=(5, 20, 50),
            plural="ночники",
        ),
        Product(
            key="mug",
            label="Термокружки",
            stems=("кружк", "термокруж", "термос", "тумблер"),
            titles=(
                "Термокружка 500 мл, сталь 304",
                "Термокружка с дисплеем температуры",
                "Тумблер 900 мл с ручкой",
                "Термокружка автомобильная 380 мл",
            ),
            price=(14, 72),
            moq=(20, 50, 100, 300),
            plural="термокружки",
        ),
    )
}

#: What a photo without a word is taken for. The demo's first trace is
#: "a photo of a phone", and the topics that follow ("cases for it", "what
#: was the phones' MOQ") need that topic to answer to "телефон".
PHOTO_DEFAULT = "phone"

_SELLERS = (
    "Shenzhen Weixin Technology",
    "Guangzhou Huaxing Electronics",
    "Yiwu Lianhe Trading",
    "Dongguan Mingda Factory",
    "Ningbo Haoyu Industrial",
    "Hangzhou Ruixin Commerce",
    "Foshan Jiale Manufacturing",
    "Xiamen Boyuan Import & Export",
)


@dataclass(frozen=True)
class Card:
    id: str
    title: str
    price: int
    moq: int
    seller: str
    factory: bool
    years: int
    image: str

    def as_props(self) -> dict:
        return asdict(self)


def detect(text: str) -> str | None:
    """The product a message names first, or ``None``.

    First in message order, so "чехлы к телефону" is about cases: the head
    noun comes first in how people actually type it.
    """
    named = mentioned(text)
    return named[0] if named else None


def mentioned(text: str) -> list[str]:
    """Every product a message names, in the order the message names them.

    Ordered by where the stem stands, not by the dictionary or a set: a set
    of strings iterates in a per-process order, and "which other topic did
    they mean" must not change between two runs of the same e2e.
    """
    low = text.lower()
    found = []
    for p in PRODUCTS.values():
        at = [i for stem in p.stems if (i := low.find(stem)) >= 0]
        if at:
            found.append((min(at), p.key))
    return [key for _, key in sorted(found)]


def thumb(product: str, n: int) -> str:
    return f"/public/thumbs/{product}-{n % THUMBS_PER_KIND + 1}.svg"


def cards(query: str, product: str, page: int = 1) -> list[Card]:
    """Page ``page`` (from 1) of the results for ``query``.

    ``product`` picks the templates; ``query`` and ``page`` pick everything
    else, so the same words give the same twenty cards in any process.
    """
    spec = PRODUCTS[product]
    rng = random.Random(zlib.crc32(f"{product}|{query}|{page}".encode()))
    out = []
    for i in range(PAGE_SIZE):
        n = (page - 1) * PAGE_SIZE + i
        out.append(
            Card(
                id=f"{zlib.crc32(f'{query}|{n}'.encode()):08x}",
                title=rng.choice(spec.titles),
                price=rng.randint(*spec.price),
                moq=rng.choice(spec.moq),
                seller=rng.choice(_SELLERS),
                factory=rng.random() < 0.45,
                years=rng.randint(1, 14),
                image=thumb(product, n),
            )
        )
    return out


def pages(query: str, product: str, count: int) -> list[Card]:
    """Everything shown so far: pages ``1..count`` in order."""
    return [c for p in range(1, count + 1) for c in cards(query, product, p)]


def cheaper(found: list[Card], max_price: int | None) -> list[Card]:
    if max_price is None:
        return found
    return [c for c in found if c.price < max_price]


def score(card: Card) -> float:
    """The shortlist's notion of "best": cheap, a factory, been around.

    Not a model of anything -- it only has to be stable, so the shortlist
    built twice from the same search is the same seven.
    """
    return card.price / 10 - (8 if card.factory else 0) - card.years * 0.6


def shortlist(found: list[Card], size: int = 7) -> list[Card]:
    return sorted(found, key=score)[:size]


def price_range(found: list[Card]) -> str:
    if not found:
        return "—"
    lo, hi = min(c.price for c in found), max(c.price for c in found)
    return f"¥{lo}–{hi}"


def factories(found: list[Card]) -> int:
    return len({c.seller for c in found if c.factory})


def moq_range(found: list[Card]) -> str:
    if not found:
        return "—"
    lo, hi = min(c.moq for c in found), max(c.moq for c in found)
    return f"{lo}–{hi} шт." if lo != hi else f"{lo} шт."


def supplier(seller: str) -> dict:
    """A fake supplier check: the same seller always checks out the same."""
    rng = random.Random(zlib.crc32(seller.encode()))
    return {
        "seller": seller,
        "years": rng.randint(2, 15),
        "rating": f"{rng.uniform(4.1, 4.95):.1f}",
        "factory": rng.random() < 0.6,
        "returns": f"{rng.randint(1, 6)} %",
        "response": f"{rng.randint(1, 12)} ч",
    }


_PRICE_RE = re.compile(r"(\d{1,6})")


def first_number(text: str) -> int | None:
    m = _PRICE_RE.search(text)
    return int(m.group(1)) if m else None
