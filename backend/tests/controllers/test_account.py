"""`/project/account`: who may ask, what a GET shows, what a PUT accepts.

In memory, no database. The store is a fake bound through the host app's own
`dependencies=` — the plugin binds `user_service` with `setdefault`, so a host
that has already named it keeps its own, and that is the seam these tests use.
"""

from typing import Annotated, Any, Dict, List, Literal, Optional

import msgspec
import pytest
from litestar.di import Provide
from litestar.testing import create_test_client
from msgspec import Meta

from chainlit.config import config
from chainlit.plugin import ChainlitPlugin
from chainlit.security import chainlit_auth

SECRET = "test-secret-not-a-real-one-but-long-enough-for-hs256"
COOKIE = "access_token"


class Calculation(msgspec.Struct):
    """Параметры расчёта"""

    margin: Annotated[float, Meta(ge=0, le=100, title="Маржа, %")] = 20
    currency: Annotated[Literal["USD", "CNY", "RUB"], Meta(title="Валюта")] = "USD"


class Card(msgspec.Struct):
    """Одна карточка ленты"""

    title: Annotated[str, Meta(title="Название")] = ""
    price: Annotated[
        float, Meta(title="Цена", extra_json_schema={"readOnly": True})
    ] = 0.0


class Feed(msgspec.Struct):
    """Лента"""

    cards: Annotated[List[Card], Meta(title="Карточки")] = []
    seen: Annotated[bool, Meta(title="Просмотрено")] = False


class Profile(msgspec.Struct):
    """Профиль"""

    notify: Annotated[bool, Meta(title="Уведомления")] = True
    plan: Annotated[str, Meta(title="Тариф", extra_json_schema={"readOnly": True})] = (
        "free"
    )


def _section(title: str, group: str) -> Meta:
    return Meta(title=title, extra_json_schema={"x-group": group})


class Account(msgspec.Struct):
    """The engine's only shape: every top-level field a grouped section."""

    calculation: Annotated[Calculation, _section("Расчёт", "Настройки")] = (
        msgspec.field(default_factory=Calculation)
    )
    profile: Annotated[Profile, _section("Профиль", "Аккаунт")] = msgspec.field(
        default_factory=Profile
    )
    feed: Annotated[Feed, _section("Лента", "Моё")] = msgspec.field(
        default_factory=Feed
    )


DEFAULTS = {
    "calculation": {"margin": 20, "currency": "USD"},
    "profile": {"notify": True, "plan": "free"},
    "feed": {"cards": [], "seen": False},
}

PROFILE_KEYS = ("notify", "plan")


def _defaults(**changes: Any) -> Dict[str, Any]:
    """`DEFAULTS` with `changes` applied; `notify` and `plan` land in `profile`."""
    profile = {key: changes.pop(key) for key in PROFILE_KEYS if key in changes}
    return {**DEFAULTS, **changes, "profile": {**DEFAULTS["profile"], **profile}}


def _profile(account: Account, **changes: Any) -> Account:
    """`account` with `changes` made to its profile section, the rest kept."""
    return msgspec.structs.replace(
        account, profile=msgspec.structs.replace(account.profile, **changes)
    )


class FakeUsers:
    """The three methods the controller asks `UserService` for.

    `locked_account` is `get_account` under the row's lock in the real
    service; in memory there is nothing to lock, and what these tests are
    about is what the route does with what it read.
    """

    def __init__(self, stored: Optional[Dict[str, Any]] = None) -> None:
        self.stored: Dict[str, Any] = dict(stored or {})
        self.written: List[Dict[str, Any]] = []

    async def get_account(self, identifier: str) -> Dict[str, Any]:
        return self.stored

    async def locked_account(self, identifier: str) -> Dict[str, Any]:
        return self.stored

    async def set_account(self, identifier: str, values: Dict[str, Any]) -> None:
        self.stored = values
        self.written.append(values)


def _save(
    values: Dict[str, Any], base: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """The body of a save: the form, and the page it was filled from.

    A save carries both because the engine stores the difference between
    them, not the document. `DEFAULTS` is the page a user who has stored
    nothing was shown, which is what most of these tests are saving from.
    """
    return {"values": values, "base": DEFAULTS if base is None else base}


@pytest.fixture(autouse=True)
def restore_code():
    """`config.code` is process-global; a test that registers an account page
    must not leave it registered for the next one."""
    code = config.code
    before = (code.account, code.on_account_load, code.on_account_update)
    yield
    code.account, code.on_account_load, code.on_account_update = before


@pytest.fixture
def registered():
    config.code.account = Account
    return Account


def _auth():
    return chainlit_auth(token_secret=SECRET)


def _client(users: Optional[FakeUsers] = None, **kwargs):
    dependencies = kwargs.pop("dependencies", {})
    if users is not None:
        dependencies["user_service"] = Provide(
            lambda: users, sync_to_thread=False, use_cache=True
        )
    return create_test_client(
        route_handlers=[],
        plugins=[ChainlitPlugin(auth=_auth())],
        dependencies=dependencies,
        debug=False,
        **kwargs,
    )


def _sign_in(client, identifier: str = "ada") -> None:
    client.cookies.set(COOKIE, _auth().create_token(identifier=identifier))


# --- who may ask -------------------------------------------------------------


def test_without_a_cookie_the_route_is_401(registered):
    with _client() as client:
        response = client.get("/project/account")

    assert response.status_code == 401


def test_nothing_registered_is_a_404_not_an_empty_page():
    """The 404 *is* the "not configured" state: the client asks this route
    rather than a flag in /project/settings, so there is one fact in one
    place."""
    with _client() as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.status_code == 404


# --- reading -----------------------------------------------------------------


def test_the_page_carries_the_schema_the_defaults_and_readonly(registered):
    with _client() as client:
        _sign_in(client)
        response = client.get("/project/account")

    body = response.json()
    assert response.status_code == 200
    assert body["schema"]["$ref"] == "#/$defs/Account"
    assert set(body["schema"]["$defs"]) == {
        "Account",
        "Calculation",
        "Profile",
        "Feed",
        "Card",
    }
    assert body["values"] == DEFAULTS
    assert body["message"] is None


def test_with_no_store_and_no_hook_the_page_is_readonly(registered):
    with _client() as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.json()["readonly"] is True


def test_with_a_store_the_page_is_writable(registered):
    with _client(FakeUsers()) as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.json()["readonly"] is False


def test_stored_values_are_merged_over_the_defaults(registered):
    users = FakeUsers({"calculation": {"margin": 35}, "profile": {"notify": False}})
    with _client(users) as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.json()["values"] == _defaults(
        calculation={"margin": 35, "currency": "USD"}, notify=False
    )


def test_a_stale_stored_key_is_dropped_and_the_rest_survives(registered):
    """The app retired a field. Refusing the whole document would take the
    page away from everyone who saved while it existed."""
    users = FakeUsers({"retired": "x", "profile": {"notify": False}})
    with _client(users) as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.status_code == 200
    assert response.json()["values"]["profile"]["notify"] is False
    assert "retired" not in response.json()["values"]


def test_on_account_load_wins_over_the_store(registered):
    async def load(user, account, tab):
        assert user is not None
        assert user.identifier == "ada"
        return _profile(account, notify=False, plan="pro")

    config.code.on_account_load = load
    users = FakeUsers({"profile": {"plan": "free"}})
    with _client(users) as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.json()["values"]["profile"]["plan"] == "pro"
    assert response.json()["values"]["profile"]["notify"] is False


def test_the_load_hook_is_handed_what_the_request_read(registered):
    """The whole point of the second argument: the application reads the row
    through the request's own session instead of opening one of its own,
    which -- after a PUT the same session has not committed yet -- answered
    with the values from before the save."""
    seen: List[Any] = []

    async def load(user, account, tab):
        seen.append(account)
        return account

    config.code.on_account_load = load
    with _client(
        FakeUsers({"feed": {"seen": True}, "profile": {"notify": False}})
    ) as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.status_code == 200
    assert isinstance(seen[0], Account)
    assert seen[0].profile.notify is False
    assert seen[0].feed.seen is True


def test_what_the_load_hook_returns_is_stored(registered):
    """Marking a feed seen as the page opens is a legitimate write on a GET,
    and it is a return value rather than a session of the app's own."""

    async def load(user, account, tab):
        return msgspec.structs.replace(account, feed=Feed(seen=True))

    config.code.on_account_load = load
    users = FakeUsers({"profile": {"notify": False}})
    with _client(users) as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.json()["values"]["feed"]["seen"] is True
    assert users.written == [_defaults(notify=False, feed={"cards": [], "seen": True})]


def test_a_load_hook_that_changes_nothing_writes_nothing(registered):
    """An UPDATE on every page load would be a write nobody asked for, and
    the row is read on every hello."""

    async def load(user, account, tab):
        return account

    config.code.on_account_load = load
    users = FakeUsers({"profile": {"notify": False}})
    with _client(users) as client:
        _sign_in(client)
        client.get("/project/account")
        client.get("/project/account")

    assert users.written == []


def test_a_readonly_field_the_load_hook_filled_in_is_shown_but_not_stored(registered):
    """`plan` is derived. The hook computes it for the page; storing it would
    put a copy of a computed value in the database whose only job is to go
    stale."""

    async def load(user, account, tab):
        return _profile(account, plan="pro", notify=False)

    config.code.on_account_load = load
    users = FakeUsers({"profile": {"notify": True}})
    with _client(users) as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.json()["values"]["profile"]["plan"] == "pro"
    assert users.written == [_defaults(notify=False)]
    assert users.written[0]["profile"]["plan"] == "free"


def test_a_readonly_field_alone_is_not_a_change(registered):
    """Both sides of the comparison go through `strip_readonly`, or a derived
    value the hook recomputes would look like a change on every load -- and a
    legacy row that still holds one would be rewritten on every load too."""

    async def load(user, account, tab):
        return _profile(account, plan="enterprise")

    config.code.on_account_load = load
    users = FakeUsers({"profile": {"notify": False, "plan": "pro"}})
    with _client(users) as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.json()["values"]["profile"]["plan"] == "enterprise"
    assert users.written == []


def test_a_readonly_leaf_inside_a_card_is_shown_but_not_stored(registered):
    """A card has no stored twin, so its derived leaf goes back to the field's
    default rather than to "what was there before"."""

    async def load(user, account, tab):
        return msgspec.structs.replace(
            account, feed=Feed(cards=[Card(title="Кружка", price=12.5)])
        )

    config.code.on_account_load = load
    users = FakeUsers()
    with _client(users) as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.json()["values"]["feed"]["cards"] == [
        {"title": "Кружка", "price": 12.5}
    ]
    assert users.written[0]["feed"]["cards"] == [{"title": "Кружка", "price": 0.0}]


def test_a_load_hook_with_nowhere_to_store_still_draws_the_page(registered):
    async def load(user, account, tab):
        return msgspec.structs.replace(account, feed=Feed(seen=True))

    config.code.on_account_load = load
    with _client() as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.status_code == 200
    assert response.json()["values"]["feed"]["seen"] is True


def test_a_load_hook_returning_none_is_a_500_naming_the_fix(registered):
    """ "Fall back to the store" has nothing left to mean: the hook is handed
    the stored values. A missing `return` would otherwise blank the page."""

    async def load(user, account, tab):
        return None

    config.code.on_account_load = load
    with _client(
        FakeUsers({"profile": {"plan": "pro"}}), raise_server_exceptions=False
    ) as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.status_code == 500


def test_a_two_argument_load_hook_is_refused_at_registration(registered):
    """The retired signature, from before the section was handed over.
    Caught at import rather than as a 500 on the first page load."""
    import chainlit as cl

    with pytest.raises(TypeError, match=r"takes \(user, account, tab\)"):

        @cl.on_account_load
        async def load(user, account):  # pragma: no cover - never registered
            return account

    assert config.code.on_account_load is None


@pytest.mark.parametrize(
    ("query", "expected"),
    [("?tab=feed", "feed"), ("", None), ("?tab=", None)],
    ids=["named", "absent", "empty"],
)
def test_the_load_hook_is_told_which_section_is_on_screen(registered, query, expected):
    """What `?tab=` is for: an application that marks its feed seen must be
    able to tell "the feed was opened" from "the page was opened". An empty
    value names no section, and the hook hears the same `None` for it that
    it hears for no value at all."""
    tabs: List[Optional[str]] = []

    async def load(user, account, tab):
        tabs.append(tab)
        return account

    config.code.on_account_load = load
    with _client(FakeUsers()) as client:
        _sign_in(client)
        response = client.get(f"/project/account{query}")

    assert response.status_code == 200
    assert tabs == [expected]


def test_a_save_draws_its_answer_for_the_section_it_was_made_from(registered):
    """The page a PUT answers with goes through the load hook like a GET's,
    and it is drawn for the same section, or a hook that fills a section in
    only when it is looked at would answer a save with that section blank."""
    tabs: List[Optional[str]] = []

    async def load(user, account, tab):
        tabs.append(tab)
        return account

    config.code.on_account_load = load
    with _client(FakeUsers()) as client:
        _sign_in(client)
        response = client.put(
            "/project/account?tab=calculation",
            json=_save(_defaults(notify=False)),
        )

    assert response.status_code == 200
    assert tabs == ["calculation"]


# --- writing -----------------------------------------------------------------


def test_a_valid_put_reaches_the_hook_as_a_struct_and_the_store_as_builtins(
    registered,
):
    seen: List[Any] = []

    async def save(user, account):
        seen.append((user.identifier, account))
        return "Сохранено"

    config.code.on_account_update = save
    users = FakeUsers()
    with _client(users) as client:
        _sign_in(client)
        response = client.put(
            "/project/account",
            json=_save(
                {
                    "calculation": {"margin": 35},
                    "profile": {"notify": False, "plan": "free"},
                }
            ),
        )

    identifier, account = seen[0]
    assert identifier == "ada"
    assert isinstance(account, Account)
    assert account.calculation.margin == 35
    assert users.written == [
        _defaults(calculation={"margin": 35, "currency": "USD"}, notify=False)
    ]
    body = response.json()
    assert response.status_code == 200
    assert body["message"] == "Сохранено"
    # Freshly built, not echoed: the page shows what is now stored.
    assert body["values"]["calculation"]["margin"] == 35
    assert body["readonly"] is False


def test_a_save_hook_that_raises_fails_the_request_and_stores_nothing(registered):
    """The hook is registered unwrapped on purpose. `wrap_user_function`
    would log the exception and answer None, and the route would then store
    the values and say "saved" about a save the application refused."""

    async def save(user, account):
        raise RuntimeError("the app's own store is down")

    config.code.on_account_update = save
    users = FakeUsers()
    with _client(users) as client:
        _sign_in(client)
        response = client.put(
            "/project/account", json=_save({"profile": {"notify": False}})
        )

    assert response.status_code == 500
    assert users.written == []


def test_a_load_hook_that_raises_is_a_500_not_the_stored_values(registered):
    async def load(user, account, tab):
        raise RuntimeError("no")

    config.code.on_account_load = load
    with _client(FakeUsers({"profile": {"notify": False}})) as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.status_code == 500


def test_a_sync_hook_is_accepted_too(registered):
    def save(user, account):
        return "ok"

    config.code.on_account_update = save
    with _client(FakeUsers()) as client:
        _sign_in(client)
        response = client.put(
            "/project/account", json=_save({"profile": {"notify": False}})
        )

    assert response.status_code == 200
    assert response.json()["message"] == "ok"


def test_a_put_never_stores_a_readonly_leaf_the_browser_sent_back(registered):
    """The client renders the whole Struct and sends the whole Struct back,
    derived fields included. Storing them would let a page that was open
    while the value changed write yesterday's number over today's."""
    users = FakeUsers()
    with _client(users) as client:
        _sign_in(client)
        response = client.put(
            "/project/account",
            json=_save({"profile": {"notify": False, "plan": "enterprise"}}),
        )

    assert response.status_code == 200
    assert users.written == [_defaults(notify=False)]
    assert users.written[0]["profile"]["plan"] == "free"


def test_a_put_strips_a_readonly_leaf_inside_a_card_too(registered):
    users = FakeUsers()
    with _client(users) as client:
        _sign_in(client)
        client.put(
            "/project/account",
            json=_save({"feed": {"cards": [{"title": "Кружка", "price": 12.5}]}}),
        )

    assert users.written[0]["feed"]["cards"] == [{"title": "Кружка", "price": 0.0}]


def test_the_update_hook_is_shown_what_will_be_stored(registered):
    """Before the hook, not after: an application that had to know which of
    its own fields are derived and clean them out by hand is exactly the
    bookkeeping this rule exists to delete."""
    seen: List[Any] = []

    async def save(user, account):
        seen.append(account)
        return None

    config.code.on_account_update = save
    with _client(FakeUsers()) as client:
        _sign_in(client)
        client.put(
            "/project/account",
            json=_save({"profile": {"notify": False, "plan": "enterprise"}}),
        )

    assert seen[0].profile.plan == "free"
    assert seen[0].profile.notify is False


def test_a_put_writes_once_when_the_load_hook_agrees_with_it(registered):
    """The PUT stores, and the page is then drawn by the same load path a GET
    uses. A second write there would be an UPDATE nobody asked for."""

    async def load(user, account, tab):
        return _profile(account, plan="pro")

    config.code.on_account_load = load
    users = FakeUsers()
    with _client(users) as client:
        _sign_in(client)
        response = client.put(
            "/project/account", json=_save({"profile": {"notify": False}})
        )

    assert len(users.written) == 1
    assert response.json()["values"]["profile"]["plan"] == "pro"


def test_the_load_hook_after_a_put_sees_what_the_put_stored(registered):
    """Not a second SELECT: the request's own session has just written these,
    and the application's separate session would not see them until the
    response has been sent."""
    seen: List[Any] = []

    async def load(user, account, tab):
        seen.append(account)
        return account

    config.code.on_account_load = load
    with _client(FakeUsers()) as client:
        _sign_in(client)
        client.put("/project/account", json=_save({"profile": {"notify": False}}))

    assert seen[0].profile.notify is False


def test_a_put_with_no_hook_still_stores(registered):
    users = FakeUsers()
    with _client(users) as client:
        _sign_in(client)
        response = client.put(
            "/project/account", json=_save({"profile": {"notify": False}})
        )

    assert response.status_code == 200
    assert users.written[0]["profile"]["notify"] is False
    assert response.json()["message"] is None


def test_an_out_of_range_value_is_a_400_naming_the_field(registered):
    """The msgspec path is the only field addressing the client has, so it
    has to survive into the response body."""
    with _client(FakeUsers()) as client:
        _sign_in(client)
        response = client.put(
            "/project/account", json=_save({"calculation": {"margin": 300}})
        )

    assert response.status_code == 400
    assert "$.calculation.margin" in response.json()["detail"]


def test_a_wrong_type_is_a_400_too(registered):
    with _client(FakeUsers()) as client:
        _sign_in(client)
        response = client.put(
            "/project/account", json=_save({"profile": {"notify": "maybe"}})
        )

    assert response.status_code == 400
    assert "$.profile.notify" in response.json()["detail"]


def test_nothing_is_stored_when_validation_fails(registered):
    users = FakeUsers()
    with _client(users) as client:
        _sign_in(client)
        client.put("/project/account", json=_save({"calculation": {"margin": 300}}))

    assert users.written == []


def test_a_put_with_nowhere_to_store_is_a_405(registered):
    with _client() as client:
        _sign_in(client)
        response = client.put(
            "/project/account", json=_save({"profile": {"notify": False}})
        )

    assert response.status_code == 405


def test_a_put_without_a_cookie_is_a_401(registered):
    with _client(FakeUsers()) as client:
        response = client.put(
            "/project/account", json=_save({"profile": {"notify": False}})
        )

    assert response.status_code == 401


def test_the_answer_is_rebuilt_not_echoed(registered):
    """The app normalises what it was handed. A PUT that echoed its own body
    back would show the user a value the server does not actually hold."""

    async def load(user, account, tab):
        return _profile(account, notify=False, plan="pro")

    async def save(user, account):
        return None

    config.code.on_account_load = load
    config.code.on_account_update = save
    with _client() as client:
        _sign_in(client)
        response = client.put(
            "/project/account",
            json=_save({"profile": {"notify": True, "plan": "free"}}),
        )

    assert response.json()["values"] == _defaults(notify=False, plan="pro")


def test_the_decorators_wire_the_same_routes(registered):
    """Through `@cl.on_account_*`, not by assigning the hooks: the decorators
    go through `wrap_user_function`, which binds the arguments by position
    onto the hook's own parameter names."""
    import chainlit as cl

    seen: List[Any] = []

    @cl.on_account_update
    async def save(user, account):
        seen.append(account)
        return "ok"

    users = FakeUsers()
    with _client(users) as client:
        _sign_in(client)
        response = client.put(
            "/project/account", json=_save({"profile": {"notify": False}})
        )

    assert response.json()["message"] == "ok"
    assert isinstance(seen[0], Account)
    assert seen[0].profile.notify is False


def test_a_hook_alone_makes_the_page_writable(registered):
    """No data layer, but the application said it would take the values."""
    seen: List[Any] = []

    async def save(user, account):
        seen.append(account)
        return None

    config.code.on_account_update = save
    with _client() as client:
        _sign_in(client)
        response = client.put(
            "/project/account", json=_save({"profile": {"notify": False}})
        )

    assert response.status_code == 200
    assert seen
    assert seen[0].profile.notify is False


def test_a_load_hook_returning_a_mapping_is_a_500(registered):
    """Converted, a mapping would be a whole Account with every key it omits
    at the field's default -- and the engine stores what the hook returns, so
    a hook meaning to change one thing would write the defaults over
    everything the user had saved."""

    async def load(user, account, tab):
        return {"profile": {"plan": "pro"}}

    config.code.on_account_load = load
    users = FakeUsers({"profile": {"notify": False}})
    with _client(users, raise_server_exceptions=False) as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.status_code == 500
    assert users.written == []


# --- two writers on one document ---------------------------------------------


def test_a_save_that_cannot_say_what_it_edited_is_refused(registered):
    """Without `base` the route could only store the document whole, and a
    whole-document write is what silently dropped the other writer's work.
    The client is shipped inside this package, so there is no caller to be
    gentle with -- only one that skipped the GET."""
    users = FakeUsers({"profile": {"notify": False}})
    with _client(users) as client:
        _sign_in(client)
        response = client.put(
            "/project/account", json={"values": {"profile": {"notify": True}}}
        )

    assert response.status_code == 428
    assert "base" in response.json()["detail"]
    assert users.written == []


def test_a_write_that_landed_while_the_page_was_open_survives_the_save(registered):
    """The race this whole mechanism exists for: the tab was opened, an
    arrival put a card in the document, and the user then pressed Save on a
    form that had never heard of it."""
    users = FakeUsers(
        {"feed": {"cards": [], "seen": False}, "profile": {"notify": True}}
    )
    with _client(users) as client:
        _sign_in(client)
        shown = client.get("/project/account").json()["values"]
        users.stored = {
            **users.stored,
            "feed": {"cards": [{"title": "Замер", "price": 0.0}], "seen": False},
        }
        response = client.put(
            "/project/account",
            json=_save({**shown, "profile": {"notify": False}}, base=shown),
        )

    assert response.status_code == 200
    assert users.stored["profile"]["notify"] is False
    assert users.stored["feed"]["cards"] == [{"title": "Замер", "price": 0.0}]
    # And the answer shows it, so the form that saved over it adopts it.
    assert response.json()["values"]["feed"]["cards"] == [
        {"title": "Замер", "price": 0.0}
    ]


def test_a_write_that_lands_while_the_load_hook_runs_survives_it(registered):
    """A GET writes too -- marking a feed seen is the usual reason -- and the
    hook that decides it may spend a second on the network first. Whatever
    arrives in that second is still there afterwards."""
    users = FakeUsers(
        {"feed": {"cards": [], "seen": False}, "profile": {"notify": True}}
    )

    async def load(user, account, tab):
        users.stored = {
            **users.stored,
            "feed": {"cards": [{"title": "Замер", "price": 0.0}], "seen": False},
        }
        return _profile(account, notify=False)

    config.code.on_account_load = load
    with _client(users) as client:
        _sign_in(client)
        response = client.get("/project/account")

    assert response.status_code == 200
    assert users.stored["profile"]["notify"] is False
    assert users.stored["feed"]["cards"] == [{"title": "Замер", "price": 0.0}]


# --- quota bars: a readOnly list the load hook fills ------------------------


class QuotaRow(msgspec.Struct):
    label: str = ""
    left: Optional[int] = None
    total: Optional[int] = None
    text: str = ""
    note: str = ""
    badge: str = ""


class Plan(msgspec.Struct):
    quotas: Annotated[
        List[QuotaRow],
        Meta(
            title="Осталось в этом периоде",
            extra_json_schema={"x-widget": "quota", "readOnly": True},
        ),
    ] = []


class QuotaAccount(msgspec.Struct):
    plan: Annotated[Plan, _section("Тариф и квоты", "Аккаунт")] = msgspec.field(
        default_factory=Plan
    )
    profile: Annotated[Profile, _section("Профиль", "Аккаунт")] = msgspec.field(
        default_factory=Profile
    )


QUOTAS = [
    {"label": "Быстрые поиски", "left": 23, "total": 30},
    {"label": "Аналитика Amazon", "text": "2 в месяц", "badge": "скоро"},
]


def test_quota_bars_are_drawn_from_the_load_hook_and_never_stored(caplog):
    """The bars are the application's numbers of the moment: the load hook
    puts them on the page, the store keeps `[]`, and a save that carries them
    back -- in `values` and in `base`, different on each side because the
    numbers moved while the page was open -- is neither refused nor merged
    element by element. There is no `x-key` on a quota row and none is
    needed: `strip_readonly` empties the list before the merge sees it."""
    config.code.account = QuotaAccount

    async def load(user, account, tab):
        return msgspec.structs.replace(
            account, plan=msgspec.convert({"quotas": QUOTAS}, Plan)
        )

    config.code.on_account_load = load
    users = FakeUsers()
    with _client(users) as client:
        _sign_in(client)
        page = client.get("/project/account").json()
        shown = page["values"]
        moved = {
            **shown,
            "plan": {"quotas": [{**shown["plan"]["quotas"][0], "left": 22}]},
        }
        response = client.put(
            "/project/account",
            json={
                "values": {**moved, "profile": {"notify": False, "plan": "free"}},
                "base": shown,
            },
        )

    plan = page["schema"]["$defs"]["QuotaAccount"]["properties"]["plan"]
    assert plan["x-group"] == "Аккаунт"
    assert [row["label"] for row in shown["plan"]["quotas"]] == [
        "Быстрые поиски",
        "Аналитика Amazon",
    ]
    assert response.status_code == 200
    assert users.stored == {
        "plan": {"quotas": []},
        "profile": {"notify": False, "plan": "free"},
    }
    # The answer is drawn by the load hook again, bars and all.
    assert response.json()["values"]["plan"]["quotas"][0]["left"] == 23
    assert "x-key" not in caplog.text


class Panel(msgspec.Struct):
    """How the user laid out the pinned sections."""

    order: List[str] = []
    more: List[str] = msgspec.field(default_factory=lambda: ["feed"])


class WithPanel(Account):
    panel: Annotated[
        Panel, Meta(extra_json_schema={"x-widget": "hidden", "x-panel": True})
    ] = msgspec.field(default_factory=Panel)


def test_the_panel_route_reads_the_x_panel_field_without_the_load_hook():
    """The panel draws on every page; the load hook marks things seen."""
    config.code.account = WithPanel
    loads: List[Any] = []
    config.code.on_account_load = lambda user, account: loads.append(1) or account
    users = FakeUsers({"panel": {"order": ["profile"], "more": []}})
    with _client(users) as client:
        _sign_in(client)
        response = client.get("/project/account/panel")
    assert response.status_code == 200
    assert response.json() == {"order": ["profile"], "more": []}
    assert loads == []


def test_a_panel_write_changes_that_field_only():
    config.code.account = WithPanel
    users = FakeUsers({"profile": {"notify": False}})
    with _client(users) as client:
        _sign_in(client)
        put = client.put("/project/account/panel", json={"order": ["feed"], "more": []})
        assert put.status_code == 200
        assert users.stored["panel"] == {"order": ["feed"], "more": []}
        assert users.stored["profile"]["notify"] is False

        bad = client.put("/project/account/panel", json={"order": "feed"})
        assert bad.status_code == 400

        reset = client.delete("/project/account/panel")
    assert reset.json() == {"order": [], "more": ["feed"]}
    assert users.stored["panel"] == {"order": [], "more": ["feed"]}


def test_without_an_x_panel_field_the_route_is_a_404(registered):
    with _client(FakeUsers()) as client:
        _sign_in(client)
        assert client.get("/project/account/panel").status_code == 404
