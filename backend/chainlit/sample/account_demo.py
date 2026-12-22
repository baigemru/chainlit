# ruff: noqa: RUF001 -- the sample is in Russian, like the product it mirrors
"""An account page with section groups and quota bars, in one app.

The smoke test for the account layout: grouped sections (``x-group``), a
section of quota bars (``x-widget: "quota"``) with every state a row can be
in -- counting, exhausted, «скоро», a price instead of a count -- and the
section's buttons as ``x-actions``. Runs without a database: the values live
in this process, the load hook draws them and the save hook keeps them.

    [UI.account]
    enabled = true

in ``.chainlit/config.toml``, then ``chainlit run chainlit/sample/account_demo.py``
and sign in as ``admin`` / ``admin``.
"""

from typing import Annotated, Dict, List, Literal, Optional

import msgspec
from msgspec import Meta

import chainlit as cl


class QuotaRow(msgspec.Struct):
    """One bar. The keys are the client's contract, the Struct is the app's."""

    label: str = ""
    left: Optional[int] = None
    total: Optional[int] = None
    text: str = ""
    note: str = ""
    badge: str = ""


def _derived(title: str = "", **extra) -> Meta:
    return Meta(title=title, extra_json_schema={"readOnly": True, **extra})


class Plan(msgspec.Struct):
    name: Annotated[
        str, _derived(**{"x-widget": "markdown", "x-appearance": "lead"})
    ] = ""
    terms: Annotated[
        str, _derived(**{"x-widget": "markdown", "x-appearance": "muted"})
    ] = ""
    quotas: Annotated[
        List[QuotaRow], _derived("Осталось в этом периоде", **{"x-widget": "quota"})
    ] = []
    fine: Annotated[
        str, _derived(**{"x-widget": "markdown", "x-appearance": "muted"})
    ] = ""


class Balance(msgspec.Struct):
    credits: Annotated[
        str, _derived(**{"x-widget": "markdown", "x-appearance": "lead"})
    ] = ""
    portal: Annotated[str, _derived("Платёжный кабинет", **{"x-widget": "link"})] = (
        "https://example.com/portal"
    )


class Home(msgspec.Struct):
    hints: Annotated[bool, Meta(title="Подсказки на главной")] = True


class Reports(msgspec.Struct):
    note: Annotated[str, Meta(title="Заметка к отчётам")] = ""


class Watch(msgspec.Struct):
    limit: Annotated[int, Meta(title="Сколько товаров держать", ge=1, le=50)] = 10


class Calc(msgspec.Struct):
    margin: Annotated[float, Meta(title="Маржа, %", ge=0, le=100)] = 20
    currency: Annotated[Literal["RUB", "CNY"], Meta(title="Валюта")] = "RUB"


def _section(title: str, group: str, icon: str, **extra) -> Meta:
    return Meta(
        title=title, extra_json_schema={"x-group": group, "x-icon": icon, **extra}
    )


@cl.account
class Account(msgspec.Struct):
    plan: Annotated[
        Plan,
        _section(
            "Тариф и квоты",
            "Аккаунт",
            "gauge",
            **{
                "x-actions": [
                    {
                        "name": "change_plan",
                        "label": "Сменить тариф",
                        "variant": "primary",
                    },
                    {"name": "top_up", "label": "Пополнить кредиты"},
                ]
            },
        ),
    ] = msgspec.field(default_factory=Plan)
    balance: Annotated[Balance, _section("Баланс и списания", "Аккаунт", "wallet")] = (
        msgspec.field(default_factory=Balance)
    )
    home: Annotated[Home, _section("Главная и подсказки", "Аккаунт", "house")] = (
        msgspec.field(default_factory=Home)
    )
    reports: Annotated[Reports, _section("Отчёты", "Моё", "file-text")] = msgspec.field(
        default_factory=Reports
    )
    watch: Annotated[Watch, _section("Мои товары", "Моё", "package")] = msgspec.field(
        default_factory=Watch
    )
    calc: Annotated[Calc, _section("Расчёт", "Настройки модулей", "calculator")] = (
        msgspec.field(default_factory=Calc)
    )


QUOTAS = [
    QuotaRow(label="Быстрые поиски", left=23, total=30),
    QuotaRow(label="Исследования «Лучшие условия»", left=3, total=4),
    QuotaRow(label="Исследования «Расширить ассортимент»", left=2, total=2),
    QuotaRow(label="Шорт-листы (PDF + Excel)", left=11, total=15),
    QuotaRow(
        label="Проверки поставщика",
        left=0,
        total=15,
        note="дальше — 2 кредита за проверку · новые 15 — 14 января",
    ),
    QuotaRow(
        label="Лента: свободные места для товаров",
        left=4,
        total=10,
        note="на слежении 6 товаров",
    ),
    QuotaRow(label="Аналитика Amazon", badge="скоро", text="2 в месяц"),
    QuotaRow(label="Тренды TikTok / Instagram", badge="скоро", text="с тарифа «Про»"),
]

#: What a save stored, per user. The sample has no database.
STORED: Dict[str, Account] = {}


@cl.password_auth_callback
async def auth_callback(username: str, password: str) -> Optional[cl.User]:
    if (username, password) == ("admin", "admin"):
        return cl.User(identifier="admin", display_name="Тест Стенд")
    return None


@cl.on_account_load
async def load(user: Optional[cl.User], account: Account, tab: Optional[str]):
    kept = STORED.get(user.identifier, account) if user else account
    return msgspec.structs.replace(
        kept,
        plan=Plan(
            name="**Селлер**",
            terms="2 990 ₽ в месяц · до 14 января · автоплатёж включён",
            quotas=QUOTAS,
            fine="Квота кончится — тот же продукт можно запускать за кредиты. "
            "На балансе 57 кредитов.",
        ),
        balance=Balance(credits="**57 кредитов**"),
    )


@cl.on_account_update
async def save(user: Optional[cl.User], account: Account) -> Optional[str]:
    if user:
        STORED[user.identifier] = account
    return None


@cl.account_action("change_plan")
async def change_plan(user, item, account):
    return cl.AccountToast(message="Здесь откроется выбор тарифа")


@cl.account_action("top_up")
async def top_up(user, item, account):
    return cl.AccountToast(message="Здесь откроется пополнение")


@cl.on_chat_start
async def start():
    await cl.Message("Откройте личный кабинет в меню аватара.").send()
