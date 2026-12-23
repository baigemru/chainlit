"""The account page, minus everything that knows about HTTP.

An application declares **one** ``msgspec.Struct`` and the engine derives the
rest from it: ``msgspec.json.schema`` is the form the client renders,
``msgspec.convert`` is the validator a save runs through, ``msgspec.to_builtins``
is what goes into the database, and the same type documents the route. Nothing
is mirrored by hand, because a second description of a shape is a second thing
to keep in step with the first.

The buttons an application puts on the page (``x-actions`` in the schema,
``@cl.account_action`` in the code) follow the same rule: the *schema* says
which Struct the item under a button is, so the item the client sends back is
converted through that and the hook is handed a typed object. An annotation on
the hook would be a second declaration of the same thing, free to disagree
with the form the user was looking at.

The same rule puts sections in the navigation: ``x-pinned: true`` in a
section field's ``Meta(extra_json_schema=...)`` marks it for the pinned block
of the left panel, next to ``x-icon`` for the glyph and ``x-actions`` for the
buttons. It is a hint carried in the schema rather than a list kept in
``config.toml`` because the sections *are* the Struct's fields: a second list
of their names would go stale the first time one was renamed. The engine only
carries it -- the form is served with the settings (``ui.account.schema``) as
well as with the page, and what the client does with a pinned section, and
how many of them it has room for, is the client's and the application's
business.

One field of the schema is not the application's to send back: a leaf marked
``readOnly`` is derived -- a rate, a balance, a quota -- and ``strip_readonly``
puts every one of them back to its default before anything is stored. The
engine owns that rule so no application has to keep a list of which of its own
fields are computed and clean them out of each save by hand.

Its opposite is ``x-widget: "hidden"``: a leaf the page never draws but the
store must keep -- the id a card is about, the run that produced a feed entry,
whether it has been seen. The client carries it in the form and sends it back
untouched, and the engine stores it like any other leaf. That is the whole
difference from ``readOnly``, and it is why hidden wins when a schema says
both: a hidden leaf reset to its default on every save would lose exactly the
value it exists to hold.

The engine is not the only writer of the row, either: an application may put a
background arrival into the same document while a page is open on it. So a save
is not a write of what the browser sent -- it is ``merge_account``, the leaves
the user actually changed applied to the document as the store holds it at that
moment, under the row's lock. ``x-key`` on a field of a list's element is the
one thing the application has to say for that to work on its lists: it names
the element, so an edit can be paired with it after a prepend has moved it.

This module imports no Litestar and no configuration, so the rules below can be
exercised without a request and without a process-global. The route is
``chainlit.controllers.account``.
"""

import inspect
from typing import Any, Dict, List, Mapping, Optional, Type, TypeVar, Union

import msgspec
from msgspec import inspect as msgspec_inspect, structs

from chainlit.logger import logger

__all__ = (
    "AccountActionCall",
    "AccountActionResponse",
    "AccountActionResult",
    "AccountPage",
    "AccountSave",
    "OpenThread",
    "OpenThreadOutcome",
    "OpenUrl",
    "OpenUrlOutcome",
    "PageOutcome",
    "Refresh",
    "Toast",
    "ToastOutcome",
    "as_account",
    "build_page",
    "call_hook",
    "decode_stored",
    "element_type_at",
    "merge_account",
    "register",
    "schema_of",
    "strip_readonly",
)

S = TypeVar("S", bound=msgspec.Struct)


class AccountPage(msgspec.Struct):
    """Everything the page needs in one answer.

    The schema travels with the values on purpose: an application can change
    its Struct between two page loads, and a client that had cached the form
    separately would then render yesterday's fields over today's values.
    """

    schema: Dict[str, Any]
    values: Dict[str, Any]
    readonly: bool
    message: Optional[str] = None


# --------------------------------------------------------------------------
# Actions: what a button on the page may ask for, and what it answers
# --------------------------------------------------------------------------


class Toast(msgspec.Struct, tag_field="t", tag="toast"):
    """Say something and leave the page as it is."""

    message: str


class Refresh(msgspec.Struct, tag_field="t", tag="refresh"):
    """Rebuild the page, optionally storing what the action decided.

    ``account`` is an instance of the registered Struct. Given one, the
    engine stores it -- ``strip_readonly`` first -- with the request's own
    session and then draws the page the way a ``GET`` draws it, load hook
    and all. That is the whole reason it is here: an action that dismissed
    a notice used to have to open its own session and commit behind the
    request, and the page the request went on to build then showed the
    value from *before* the dismissal.

    ``None`` means the action changed nothing of its own -- the page is
    still rebuilt, because the load hook may have something new to say.
    """

    message: Optional[str] = None
    account: Any = None


class OpenThread(msgspec.Struct, tag_field="t", tag="open_thread"):
    """Take the user into a new conversation, carrying something along.

    Exactly the handover a profile switch performs, reached from a page
    instead of from a session: the engine mints the successor's thread,
    parks ``transit_message`` under it, and the browser opens it. The value
    never travels through the client -- ``has_transit_message`` is all it is
    told -- so it may be anything the application's ``on_chat_start`` can
    read back out of ``cl.user_session``.
    """

    chat_profile: str
    transit_message: Any = None
    parent: Optional[str] = None


class OpenUrl(msgspec.Struct, tag_field="t", tag="open_url"):
    """Send the browser to an address outside the application -- a payment page.

    The client navigates the tab it is in, not a new one: the address only
    exists once the hook has answered, and a ``window.open`` after an awaited
    request is a popup Safari blocks. The page is left behind, so ``message``
    is a toast the user sees only for as long as the next page takes to load.

    ``url`` must be ``http`` or ``https``. Anything else -- a ``javascript:``
    address above all, which the client would execute in the page's origin --
    is refused by the route as a bug in the application, the way any other
    return value it cannot honour is.
    """

    url: str
    message: Optional[str] = None


AccountActionResult = Union[Toast, Refresh, OpenThread, OpenUrl]
"""What an ``@cl.account_action`` hook may return. Anything else is a bug in
the application and is reported as one."""


# The toast needs no translation: what the application returns is already
# what the client is told, down to the tag. A second Struct of the same
# shape would only be a second thing to keep in step with this one.
ToastOutcome = Toast
# The same for an address: what the hook returned is what the client needs,
# once the route has checked its scheme.
OpenUrlOutcome = OpenUrl


class PageOutcome(msgspec.Struct, tag_field="t", tag="page"):
    """The rebuilt page, for a client that must not reload to see it."""

    page: AccountPage
    message: Optional[str] = None


class OpenThreadOutcome(msgspec.Struct, tag_field="t", tag="open_thread"):
    """The thread the engine minted, and what the client does with it.

    ``transit_message`` is deliberately absent: the record is parked
    server-side under ``thread_id`` and claimed by the socket that arrives
    for it, so the browser carries a thread id and a boolean, never the
    payload. ``thread_id`` is ``None`` when there was nothing to park -- no
    message and no parent -- and the client then switches profile without a
    successor thread, exactly as a ``session.handoff`` with no
    ``next_thread_id`` does. Minting an id for an empty handover would put an
    empty conversation in the address bar; the one function that mints,
    ``mint_handover``, already refuses to, and this outcome does not second-
    guess it.
    """

    thread_id: Optional[str]
    chat_profile: str
    has_transit_message: bool = False


class AccountActionResponse(msgspec.Struct):
    """The one shape ``POST /project/account/actions/{name}`` answers with.

    A tagged union rather than one Struct with an optional field per outcome:
    those would let a response mean two things at once, and the client would
    need a rule about which wins. ``t`` decides, and a switch over it has no
    case the union does not name.
    """

    outcome: Union[ToastOutcome, PageOutcome, OpenThreadOutcome, OpenUrlOutcome]


class AccountActionCall(msgspec.Struct):
    """What the client sends when a button on the page is pressed.

    ``path`` is the dotted address of the thing the button sits on --
    ``watch.items.3`` for a card, ``watch`` for a tab -- and it is what the
    element's type is resolved from. ``item`` is the card as the form holds
    it, or ``None`` for a tab action.
    """

    path: str
    item: Any = None


class AccountSave(msgspec.Struct):
    """What the client sends when the page is saved.

    Two documents, not one. ``values`` is the form as the user left it, and
    ``base`` is the page the form was filled from -- the same document, before
    they touched it. The engine needs both because it is no longer the only
    writer of the row: an application may put a background arrival into the
    same JSONB document, and a save that carried only ``values`` could not be
    told apart from a save that meant to revert that arrival. The difference
    between ``base`` and ``values`` is the user's edit; everything else is
    whatever the store says now. See ``merge_account``.

    ``base`` is untrusted, and it does not have to be trusted: it decides only
    which leaves the save *claims*, and a client that lies about it can ask
    for exactly what a client could already ask for by putting those values in
    ``values``. It is optional in the type and refused in the route, so the
    refusal can say why rather than read as a malformed body.
    """

    values: Dict[str, Any]
    base: Optional[Dict[str, Any]] = None


def merge_account(base: S, posted: S, current: S) -> S:
    """The user's edit, applied to the document as it is stored now.

    A three-way merge at the leaves. ``base`` is what the page showed,
    ``posted`` is what came back from the form, ``current`` is what the row
    holds at the moment of the write. A leaf the user changed is taken from
    ``posted``; every other leaf is taken from ``current``, so a write that
    landed in the document while the page was open survives a save that
    knew nothing about it. The whole-document overwrite this replaces lost
    it silently, which is the one failure mode a settings page must not have.

    Lists are the hard half, because an element's position is not an identity:
    an arrival that prepends a row moves every index under it.

    * A list of scalars is a value: it is taken whole from ``posted`` if the
      user changed it, and whole from ``current`` otherwise.
    * A list of Structs whose element declares ``x-key``
      (``Meta(extra_json_schema={"x-key": True})``, read the way ``readOnly``
      is) is a list of identified things: elements are paired by that key
      across all three documents, so an edit lands on the right element
      wherever it has drifted to, a removal removes it, and an addition is
      appended.
    * Without ``x-key`` the engine has no name for an element, so it pairs
      ``base`` with ``posted`` by index -- the form edits cards in place, and
      an edit keeps the length -- and then finds the element the user was
      editing inside ``current`` by its *contents*. That is enough for the
      common case (the arrival added elements, the user edited an existing
      one) and admits it is not enough when the arrival edited the very
      element the user did: nothing in ``current`` looks like what they were
      shown, their change to it is dropped, and the drop is logged. An
      application that cares declares ``x-key``.

    Nothing here knows what any of these fields mean. The only thing the
    engine is told is which field of an element is its name, and it is told
    that in the schema, by the application.
    """
    node = msgspec_inspect.type_info(type(current))
    if not isinstance(node, msgspec_inspect.StructType):  # pragma: no cover - defensive
        return posted
    changes: Dict[str, Any] = {}
    for field in node.fields:
        merged = _merge_value(
            field.type,
            getattr(base, field.name),
            getattr(posted, field.name),
            getattr(current, field.name),
            field.encode_name,
        )
        if merged is not getattr(current, field.name):
            changes[field.name] = merged
    if not changes:
        return current
    return structs.replace(current, **changes)


def _merge_value(
    declared: msgspec_inspect.Type, base: Any, posted: Any, current: Any, where: str
) -> Any:
    """One field: recurse into a Struct, pair a list, else take a side."""
    inner = _only_type(declared)
    if (
        isinstance(inner, msgspec_inspect.StructType)
        and isinstance(base, msgspec.Struct)
        and type(base) is type(posted) is type(current)
    ):
        return merge_account(base, posted, current)
    if isinstance(inner, msgspec_inspect.ListType):
        item = _only_type(inner.item_type)
        if (
            isinstance(item, msgspec_inspect.StructType)
            and isinstance(base, list)
            and isinstance(posted, list)
            and isinstance(current, list)
        ):
            return _merge_list(item, base, posted, current, where)
    return posted if posted != base else current


def _merge_list(
    item: msgspec_inspect.StructType,
    base: list,
    posted: list,
    current: list,
    where: str,
) -> list:
    key = _key_field(item)
    if key is not None:
        return _merge_keyed(key, base, posted, current, where)
    return _merge_positional(base, posted, current, where)


def _merge_keyed(key: str, base: list, posted: list, current: list, where: str) -> list:
    """Pair elements by the field the application marked ``x-key``.

    An element whose key is empty has not been named -- a row written before
    the application introduced the key -- and is carried through from
    ``current`` untouched rather than guessed at.
    """
    base_by = _by_key(base, key)
    posted_by = _by_key(posted, key)
    merged: list = []
    for element in current:
        name = _key_of(element, key)
        if name is None or name not in base_by:
            merged.append(element)
            continue
        if name not in posted_by:
            continue  # the user removed it
        merged.append(merge_account(base_by[name], posted_by[name], element))
    known = {_key_of(element, key) for element in current}
    for element in posted:
        name = _key_of(element, key)
        if name is None or name in known:
            continue
        if name in base_by:
            # The user was editing something the other writer has since
            # deleted. Re-adding it would resurrect a row somebody removed.
            logger.warning(
                "account: %s.%s is no longer stored; the save's change to it "
                "is dropped",
                where,
                name,
            )
            continue
        merged.append(element)
    return merged


def _merge_positional(base: list, posted: list, current: list, where: str) -> list:
    """Pair ``base`` with ``posted`` by index, then find the element by value.

    The index pairing holds only while the user edited in place. A different
    length means they added or removed an element, and with no declared key
    there is no way to say which -- so the list is what they sent, and
    anything the other writer had added to it is gone. Logged, because that
    is a loss, and because ``x-key`` is the fix.
    """
    if len(base) != len(posted):
        if [_token(element) for element in current] != [
            _token(element) for element in base
        ]:
            logger.warning(
                "account: %s was rewritten by the save and has also changed in "
                "the store; the stored version is dropped. Declare x-key on the "
                "element's identifying field to merge instead.",
                where,
            )
        return posted
    merged = list(current)
    taken: set[int] = set()
    for was, sent in zip(base, posted):
        if was == sent:
            continue
        token = _token(was)
        index = next(
            (
                position
                for position, element in enumerate(merged)
                if position not in taken and _token(element) == token
            ),
            None,
        )
        if index is None:
            logger.warning(
                "account: the element of %s the save edited is not in the store "
                "as it was shown; the change to it is dropped. Declare x-key on "
                "the element's identifying field to merge instead.",
                where,
            )
            continue
        taken.add(index)
        merged[index] = merge_account(was, sent, merged[index])
    return merged


def _by_key(elements: list, key: str) -> Dict[Any, Any]:
    """The first element under each name; a repeated name names the first."""
    found: Dict[Any, Any] = {}
    for element in elements:
        name = _key_of(element, key)
        if name is not None and name not in found:
            found[name] = element
    return found


def _key_of(element: Any, key: str) -> Any:
    # An empty key is not a name: it is a row written before the application
    # introduced one, and two of those are not the same element.
    return getattr(element, key, None) or None


def _token(element: Any) -> bytes:
    """An element's contents, as one comparable value."""
    return msgspec.json.encode(element)


def _key_field(item: msgspec_inspect.StructType) -> Optional[str]:
    """The field of an element the application marked as its name."""
    for field in item.fields:
        node = field.type
        while isinstance(node, msgspec_inspect.Metadata):
            if (node.extra_json_schema or {}).get("x-key"):
                return field.name
            node = node.type
    return None


def element_type_at(cls: Type[msgspec.Struct], path: str) -> Type[msgspec.Struct]:
    """The Struct a dotted ``path`` addresses inside ``cls``.

    Resolved from the registered Struct, never from the hook's annotation:
    the schema is what the client drew the button from, so the schema is
    what decides which type the item it sends back is. An annotation would
    be a second declaration of that, free to disagree.

    Raises:
        LookupError: naming the segment that does not resolve, or saying
            that the path ends somewhere that is not a Struct.
    """
    node: msgspec_inspect.Type = msgspec_inspect.type_info(cls)
    walked = ""
    for segment in path.split("."):
        node = _step(node, segment, walked or cls.__name__)
        walked = f"{walked}.{segment}" if walked else segment
    node = _only_type(node)
    if not isinstance(node, msgspec_inspect.StructType):
        raise LookupError(
            f"{path!r} names a {type(node).__name__}, not a Struct. An action "
            "belongs to a card or to a tab, and both are Structs."
        )
    return node.cls


def _step(node: msgspec_inspect.Type, segment: str, where: str) -> msgspec_inspect.Type:
    """One segment of a path: a field by name, or a list item by index."""
    node = _only_type(node)
    if isinstance(node, msgspec_inspect.StructType):
        for field in node.fields:
            if field.encode_name == segment:
                return field.type
        raise LookupError(f"{where} has no field {segment!r}")
    if isinstance(node, msgspec_inspect.ListType) and segment.isdigit():
        return node.item_type
    raise LookupError(
        f"{where} cannot be addressed by {segment!r}: it is a {type(node).__name__}."
    )


def _only_type(node: msgspec_inspect.Type) -> msgspec_inspect.Type:
    """Peel the wrappers that carry no address of their own.

    ``Annotated[...]`` becomes ``Metadata`` and ``X | None`` a ``UnionType``,
    and neither is a step a path can name -- a form field is addressed by
    its name whether or not it is nullable. Peeled through ``_nested_types``,
    which is the one place that knows what each wrapper holds; a wrapper
    that holds more than one candidate (a genuine union of two Structs) is
    left alone, and the caller reports it as unaddressable.
    """
    while not isinstance(node, (msgspec_inspect.StructType, msgspec_inspect.ListType)):
        candidates = [
            nested
            for nested in _nested_types(node)
            if not isinstance(nested, msgspec_inspect.NoneType)
        ]
        if len(candidates) != 1:
            return node
        node = candidates[0]
    return node


async def call_hook(hook: Any, *args: Any) -> Any:
    """Run an application hook, sync or async, and let it raise.

    Not ``wrap_user_function``: that wrapper logs an exception and answers
    ``None``, which the session hooks want and the account hooks do not --
    a load hook that crashed would silently fall back to somebody's old
    data, a save hook that crashed would be followed by a store and a
    "saved", and an action that crashed would answer "done". Litestar's
    exception handling turns the raise into the 500 it is.
    """
    result = hook(*args)
    if inspect.isawaitable(result):
        return await result
    return result


def register(cls: Type[S]) -> Type[S]:
    """Check what ``@cl.account`` was handed, and hand it back.

    Both rules exist so the page can be drawn for somebody who has never saved
    anything. A missing default means ``cls()`` raises, and there would be no
    form to show a first-time visitor -- and no baseline to drop a stale stored
    field back to.
    """
    if not (isinstance(cls, type) and issubclass(cls, msgspec.Struct)):
        raise TypeError(
            f"@cl.account takes a msgspec.Struct subclass, got {cls!r}. The "
            "Struct is the schema, the validator and the storage shape at once."
        )
    _assert_every_field_has_a_default(
        msgspec_inspect.type_info(cls), cls.__name__, set()
    )
    _assert_every_field_is_a_grouped_section(cls)
    return cls


def _assert_every_field_is_a_grouped_section(cls: Type[msgspec.Struct]) -> None:
    """Every top-level field is a section with an ``x-group``, or hidden.

    The page has one layout: a menu of sections under group captions. A
    top-level scalar would need a section the application never named, and
    a section without a group a menu row under no caption -- the two shapes
    the old page drew and this one does not. Refused here, by the field's
    name, rather than drawn some other way: an application that forgot the
    key hears it at import, not from a user looking at a crooked menu.

    Read off the schema the client renders, so the rule is about exactly
    what the client will see: a ``$ref`` to a Struct is a section, and
    ``x-group`` / ``x-widget`` are the keys the client reads beside it.
    """
    schema = msgspec.json.schema(cls)
    defs = schema.get("$defs", {})
    root = defs.get(schema.get("$ref", "").removeprefix("#/$defs/"), schema)
    for name, prop in root.get("properties", {}).items():
        if prop.get("x-widget") == "hidden":
            continue
        ref = prop.get("$ref", "").removeprefix("#/$defs/")
        if defs.get(ref, {}).get("type") != "object":
            raise TypeError(
                f"{cls.__name__}.{name} is not a section. Every visible field "
                "of the account Struct is a nested Struct (a section of the "
                'menu); put it inside one, or mark it x-widget: "hidden".'
            )
        group = prop.get("x-group")
        if not (isinstance(group, str) and group):
            raise TypeError(
                f"{cls.__name__}.{name} has no x-group. Every section names the "
                "group it is listed under: "
                'Meta(extra_json_schema={"x-group": "Account"}).'
            )


def unknown_wallet_sections(ui: Any, cls: Optional[Type[msgspec.Struct]]) -> List[str]:
    """The names in ``[UI.wallet] sections`` the account does not have.

    Not an error: the client drops them, and with none left the credits chip
    opens the user menu as before. But a typo would otherwise pass unseen,
    so startup logs what this returns. With no account to show -- none
    registered, or ``[UI.account]`` absent or off -- every name is unknown;
    so is a section marked ``x-soon`` and a hidden Struct.
    """
    wallet = getattr(ui, "wallet", None)
    names = list(getattr(wallet, "sections", None) or [])
    if not names:
        return []
    account = getattr(ui, "account", None)
    if cls is None or account is None or not account.enabled:
        return names
    # The client drops an ``x-soon`` section from «Лимиты» as well, and a
    # hidden Struct is no section at all, so for the chip either is as absent
    # as a typo. The marks sit on the property, layered over the ``$ref``
    # (``schema_of`` -- what the client reads).
    schema = schema_of(cls)
    ref = str(schema.get("$ref", "")).rsplit("/", 1)[-1]
    root = schema.get("$defs", {}).get(ref, schema)
    properties = root.get("properties", {})

    def drawn(prop: Dict[str, Any]) -> bool:
        return prop.get("x-soon") is not True and prop.get("x-widget") != "hidden"

    return [
        name for name in names if name not in properties or not drawn(properties[name])
    ]


def panel_field(cls: Type[msgspec.Struct]) -> Optional[structs.FieldInfo]:
    """The top-level field marked ``x-panel: true``, if the application has one.

    It holds how the user laid out the pinned block of the left panel: which
    sections stay in it and in what order, and which went under "more". A
    field of the account Struct rather than a column of its own, so every
    writer of the row already carries it: a save of the page, an action, the
    application's own background write. Mark it ``x-widget: "hidden"`` as
    well -- it is not a section, and the page never draws it.

    Read off the schema, like ``x-pinned``: the mark sits in the field's
    ``Meta`` next to the other keys the client reads.
    """
    schema = msgspec.json.schema(cls)
    defs = schema.get("$defs", {})
    root = defs.get(schema.get("$ref", "").removeprefix("#/$defs/"), schema)
    by_encode_name = {field.encode_name: field for field in structs.fields(cls)}
    for name, prop in root.get("properties", {}).items():
        if prop.get("x-panel") is True:
            return by_encode_name.get(name)
    return None


def schema_of(cls: Type[msgspec.Struct]) -> Dict[str, Any]:
    """The JSON Schema the client builds the form from."""
    return msgspec.json.schema(cls)


def build_page(
    account: msgspec.Struct,
    *,
    readonly: bool,
    message: Optional[str] = None,
) -> AccountPage:
    """The response both routes answer with, built from one instance."""
    return AccountPage(
        schema=schema_of(type(account)),
        values=msgspec.to_builtins(account),
        readonly=readonly,
        message=message,
    )


def as_account(value: Any, cls: Type[S], *, hook: str) -> S:
    """An instance of the registered Struct, and nothing else.

    A mapping used to be converted here, and while the return only fed the
    page that was harmless. It is not any more: the return is *also* what
    gets stored, and ``msgspec.convert`` fills every key a mapping leaves out
    with the field's default -- so a hook that meant to change one thing
    would write the defaults over everything the user had ever saved. The
    hook is handed the current values precisely so that it does not have to
    describe them again: ``msgspec.structs.replace(account, plan="pro")``.

    ``None`` is refused for the same reason it is no longer "use the stored
    values": the hook is *handed* those, so the fallback has nothing left to
    mean and a missing ``return`` would blank the page it was to fill.
    """
    if isinstance(value, cls):
        return value
    if value is None:
        raise TypeError(
            f"{hook} returned None. It is handed the stored {cls.__name__} and "
            "must return the one to show -- returning it unchanged is "
            "`return account`."
        )
    raise TypeError(
        f"{hook} must return a {cls.__name__}, not {type(value).__name__}. What "
        "it returns is stored as well as shown, and a mapping would store the "
        "default of every key it leaves out -- change what you were handed with "
        "msgspec.structs.replace(account, ...) instead."
    )


def strip_readonly(value: S) -> S:
    """The same values with every ``readOnly`` leaf back at its default.

    A ``readOnly`` field is *derived* -- a rate, a balance, a quota -- and
    the application recomputes it on every load. Storing it would put a copy
    of a computed number in the database whose only job is to be stale, and
    a ``PUT`` would store whatever the browser happened to send for it. So
    the engine never stores one: this runs before every write, on the way in
    from a ``PUT``, on the way out of ``on_account_load`` and on a
    ``Refresh``'s ``account``.

    Reset to the field's default, not carried over from the stored value: a
    card in a ``list[Struct]`` has no stored twin to carry anything from --
    the list is rewritten whole, and an element's position is not an identity
    -- so a per-field rule that needed one would have to be a second, weaker
    rule for lists. The default is what ``register`` already guarantees every
    field has, and it is also what a row written under this rule holds, so
    the two sides of the "has anything changed" comparison agree.

    ``readOnly`` on a nested Struct field resets that whole subtree; the walk
    goes into plain Struct fields and into the Struct elements of a list, which
    are the two shapes the page is built from.

    A leaf that is also ``x-widget: "hidden"`` is kept, not reset: see
    ``_is_readonly``.
    """
    node = msgspec_inspect.type_info(type(value))
    if not isinstance(node, msgspec_inspect.StructType):  # pragma: no cover - defensive
        return value
    # One blank instance per Struct rather than reading ``Field.default`` and
    # ``Field.default_factory``: ``register`` guarantees ``cls()`` works, and
    # that guarantee is the one thing this needs.
    blank = type(value)()
    changes: Dict[str, Any] = {}
    for field in node.fields:
        current = getattr(value, field.name)
        if _is_readonly(field.type):
            default = getattr(blank, field.name)
            if current != default:
                changes[field.name] = default
            continue
        rebuilt = _strip_within(current)
        if rebuilt is not current:
            changes[field.name] = rebuilt
    if not changes:
        return value
    return structs.replace(value, **changes)


def _strip_within(current: Any) -> Any:
    """``strip_readonly`` through whatever holds a Struct.

    Returns the argument itself when nothing changed, so the caller can tell
    an untouched field by identity and leave the instance alone.
    """
    if isinstance(current, msgspec.Struct):
        return strip_readonly(current)
    if isinstance(current, list):
        stripped = [_strip_within(item) for item in current]
        if all(new is old for new, old in zip(stripped, current)):
            return current
        return stripped
    return current


def _is_readonly(node: msgspec_inspect.Type) -> bool:
    """Whether ``readOnly`` is what the field's schema would say.

    Read off ``Metadata.extra_json_schema``, which is where
    ``Meta(extra_json_schema={"readOnly": True})`` lands and the one thing
    ``msgspec.json.schema`` copies into the document the client renders. The
    loop only peels ``Metadata``: ``readOnly`` deeper inside -- on a list's
    item type, say -- describes that type, not this field.

    ``x-widget: "hidden"`` anywhere on the same chain answers no. A hidden
    leaf is one the application stores and the user never sees, and an
    author who adds ``readOnly`` to it is saying "not editable", not
    "derived": resetting it would drop the id or the flag it exists to keep,
    on the first save, with nothing on screen to show it went.
    """
    readonly = False
    while isinstance(node, msgspec_inspect.Metadata):
        extra = node.extra_json_schema or {}
        if extra.get("x-widget") == "hidden":
            return False
        if extra.get("readOnly"):
            readonly = True
        node = node.type
    return readonly


def decode_stored(stored: Any, cls: Type[S]) -> S:
    """The stored values as ``cls``, dropping whatever no longer fits.

    Field by field, starting from the defaults, rather than one
    ``msgspec.convert`` over the whole document: an application renames a
    field or retypes it, and a whole-object decode would then refuse the
    stored object and take the page down for every user who saved under the
    old shape. A key that is gone, or a value that no longer converts, is
    dropped with a warning naming it; the rest is kept.
    """
    applied: Dict[str, Any] = {}
    if isinstance(stored, Mapping):
        by_encode_name = {field.encode_name: field for field in structs.fields(cls)}
        for key, value in stored.items():
            field = by_encode_name.get(key)
            if field is None:
                logger.warning(
                    "account: dropping stored field %r, which %s no longer declares",
                    key,
                    cls.__name__,
                )
                continue
            try:
                applied[field.name] = msgspec.convert(value, field.type)
            except msgspec.ValidationError as error:
                logger.warning(
                    "account: dropping stored field %r of %s: %s",
                    key,
                    cls.__name__,
                    error,
                )
    return structs.replace(cls(), **applied)


def _assert_every_field_has_a_default(
    node: msgspec_inspect.Type, path: str, seen: set[int]
) -> None:
    """Walk msgspec's own view of the type and refuse a required field.

    ``msgspec.inspect`` is walked rather than the annotations: it has already
    unwrapped ``Annotated``, ``X | None``, ``list[X]`` and the rest, so this
    is one rule applied once instead of a re-implementation of msgspec's type
    resolution that would drift from it.
    """
    if id(node) in seen:
        return
    seen.add(id(node))

    if isinstance(node, msgspec_inspect.StructType):
        for field in node.fields:
            where = f"{path}.{field.encode_name}"
            if field.required:
                raise TypeError(
                    f"@cl.account: {where} has no default. Every field needs "
                    "one -- the page has to render for a user who has never "
                    "saved, and a stored value that no longer fits is dropped "
                    "back to the default field by field. A nested Struct takes "
                    "msgspec.field(default_factory=...)."
                )
            _assert_every_field_has_a_default(field.type, where, seen)
        return

    for nested in _nested_types(node):
        _assert_every_field_has_a_default(nested, path, seen)


def _nested_types(node: msgspec_inspect.Type) -> Any:
    """The types a wrapper type holds, whatever the wrapper is called.

    Read off the wrapper's own fields instead of a table of
    ``Metadata.type`` / ``ListType.item_type`` / ``UnionType.types``: every
    ``inspect.Type`` is a Struct, so this keeps working when msgspec adds one.
    """
    for field in structs.fields(node):
        value = getattr(node, field.name)
        if isinstance(value, msgspec_inspect.Type):
            yield value
        elif isinstance(value, tuple):
            yield from (
                item for item in value if isinstance(item, msgspec_inspect.Type)
            )
