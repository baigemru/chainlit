"""``[UI.wallet] sections`` against the account the application registered.

A name the account does not have is not an error -- the chip falls back to
the user menu -- but it is a typo nobody would otherwise see, so startup
says so, once, in the log.
"""

import logging

import msgspec
from msgspec import Meta
from typing_extensions import Annotated

from chainlit.account import unknown_wallet_sections
from chainlit.config import AccountSection, UISettings, WalletSection
from chainlit.plugin import ChainlitPlugin


class Plan(msgspec.Struct):
    name: str = ""


class Money(msgspec.Struct):
    topup: str = ""


class Feed(msgspec.Struct):
    note: str = ""


class Store(msgspec.Struct):
    seen: int = 0


class Account(msgspec.Struct):
    plan: Annotated[Plan, Meta(extra_json_schema={"x-group": "Кабинет"})] = (
        msgspec.field(default_factory=Plan)
    )
    money: Annotated[Money, Meta(extra_json_schema={"x-group": "Кабинет"})] = (
        msgspec.field(default_factory=Money)
    )
    feed: Annotated[
        Feed, Meta(extra_json_schema={"x-group": "Кабинет", "x-soon": True})
    ] = msgspec.field(default_factory=Feed)
    store: Annotated[Store, Meta(extra_json_schema={"x-widget": "hidden"})] = (
        msgspec.field(default_factory=Store)
    )


def ui(sections, account=True):
    return UISettings(
        name="x",
        account=AccountSection() if account else None,
        wallet=WalletSection(label_url="/b", sections=sections),
    )


def test_known_names_are_fine():
    assert unknown_wallet_sections(ui(["plan", "money"]), Account) == []


def test_a_typo_is_named():
    assert unknown_wallet_sections(ui(["plan", "mony"]), Account) == ["mony"]


def test_a_section_marked_soon_counts_as_unknown():
    """The client draws no ``x-soon`` section in «Лимиты» either."""
    assert unknown_wallet_sections(ui(["plan", "feed"]), Account) == ["feed"]


def test_a_hidden_struct_counts_as_unknown():
    """A hidden Struct is the application's storage, not a section."""
    assert unknown_wallet_sections(ui(["plan", "store"]), Account) == ["store"]


def test_every_name_is_unknown_without_an_account():
    assert unknown_wallet_sections(ui(["plan"]), None) == ["plan"]
    assert unknown_wallet_sections(ui(["plan"], account=False), Account) == ["plan"]


def test_no_wallet_or_no_sections_says_nothing():
    assert unknown_wallet_sections(UISettings(name="x"), Account) == []
    assert unknown_wallet_sections(ui([]), Account) == []


def test_startup_logs_the_unknown_names(test_config, monkeypatch, caplog):
    monkeypatch.setattr(test_config.ui, "account", AccountSection())
    monkeypatch.setattr(
        test_config.ui,
        "wallet",
        WalletSection(label_url="/b", sections=["plan", "mony"]),
    )
    monkeypatch.setattr(test_config.code, "account", Account)
    monkeypatch.setattr(test_config.code, "on_message", lambda message: None)
    plugin = ChainlitPlugin(test_config, auth=None, configure_logging=False)

    with caplog.at_level(logging.WARNING):
        plugin.bootstrap()

    assert any(
        "mony" in record.getMessage() and record.levelno == logging.WARNING
        for record in caplog.records
    )
    assert not any("'plan'" in record.getMessage() for record in caplog.records)
