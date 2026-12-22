"""The application's own surfaces: the home screen's element, its pages, the mark.

``welcome_element`` replaces the built-in welcome screen with a runtime
element (drawn above and under the composer), ``[[UI.pages]]`` puts a runtime
element at an address of the app, and ``wordmark_accent`` is the tail of the
name drawn in the brand colour. All three are absent by default: an app that
says nothing keeps the screens it had.
"""

import msgspec

from chainlit.config import AppPage, UISettings


def test_nothing_said_keeps_the_built_in_screens():
    ui = UISettings(name="test")

    assert ui.welcome_element is None
    assert ui.pages == []
    assert ui.wordmark_accent is None


def test_a_toml_section_decodes_the_pages_in_order():
    ui = msgspec.convert(
        {
            "name": "ПандаПоиск",
            "wordmark_accent": "Поиск",
            "welcome_element": "Home",
            "pages": [
                {"path": "tariffs", "element": "Tariffs", "title": "Тарифы"},
                {"path": "help", "element": "Help"},
            ],
        },
        type=UISettings,
    )

    assert ui.welcome_element == "Home"
    assert ui.wordmark_accent == "Поиск"
    assert ui.pages == [
        AppPage(path="tariffs", element="Tariffs", title="Тарифы"),
        AppPage(path="help", element="Help", title=""),
    ]
    assert msgspec.to_builtins(ui)["pages"][0]["element"] == "Tariffs"
