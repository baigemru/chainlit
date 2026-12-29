# Backend architecture (`backend/chainlit/`)

This fork runs on **Litestar 2.24**, msgspec, advanced-alchemy and uvicorn, Python 3.14 only,
PostgreSQL only (asyncpg). FastAPI, Starlette, pydantic and socket.io are gone and are not
coming back — `backend/tests/test_import_hygiene.py` fails the build on a direct import of any
of them. Distribution name `chainlit-litestar`; import name `chainlit`.

Everything below was read out of the source. Where a docstring states a rationale, it is
usually a bug that was fixed — treat it as normative.

---

## 1. Package map

Public API means: exported from `backend/chainlit/__init__.py` `__all__` and meant to be
called as `cl.*` by an application author. Everything else is internal.

| Path                                                                                              | Purpose                                                                                                                                                                                                                                                              | Surface                  |
| ------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------ |
| `__init__.py`                                                                                     | Re-exports the `cl.*` API; loads `.env` before any other import.                                                                                                                                                                                                     | public                   |
| `plugin.py`                                                                                       | `ChainlitPlugin(InitPlugin)` — the entire integration surface with a host `Litestar`.                                                                                                                                                                                | public (embedding)       |
| `runner.py`                                                                                       | `ApplicationRunner`: runs `config.code` on behalf of sessions; the only place that sets the context var.                                                                                                                                                             | internal                 |
| `ws/session.py`                                                                                   | `Session` — a conversation, independent of the socket carrying it. Imports nothing from the `cl.*` layer.                                                                                                                                                            | internal                 |
| `ws/connection.py`                                                                                | The `@websocket("/ws")` route, `Connection`, the reader and heartbeat loops.                                                                                                                                                                                         | internal                 |
| `ws/outbound.py`                                                                                  | `Outbound` — one bounded queue, one writer task, one owner of the close.                                                                                                                                                                                             | internal                 |
| `ws/registry.py`                                                                                  | `SessionRegistry` — one session per thread, keyed by thread and indexed by handle. Imports nothing from `chainlit` or the transport.                                                                                                                                 | internal                 |
| `ws/handshake.py`                                                                                 | `arrive` / `ready_frame` / `restore` — what a `hello` is allowed to mean.                                                                                                                                                                                            | internal                 |
| `ws/sidebar.py`                                                                                   | `SidebarState` — the element panel as session state, its invariants, what one `sidebar.user` frame does to it, and its projection to and from thread metadata (`__sidebar`).                                                                                         | internal                 |
| `ws/artifacts.py`                                                                                 | `ArtifactsState` — the topics-and-artifacts tree and the active address as session state, its limits, what one `artifacts.user` frame does to it, and its projection to and from thread metadata (`__artifacts`).                                                    | internal                 |
| `protocol/{server,client,payloads,codec}.py`                                                      | msgspec tagged unions on `t`, plus `CloseCode`/`ErrorCode`. Imports no other `chainlit` module.                                                                                                                                                                      | internal (stable wire)   |
| `protocol/README.md`                                                                              | Old-event → tag map, renames, shape changes, close codes.                                                                                                                                                                                                            | docs                     |
| `controllers/auth.py`                                                                             | `/auth/*`, `/login`, `/logout`, `/user`.                                                                                                                                                                                                                             | internal                 |
| `controllers/project.py`                                                                          | Threads, elements, feedback, actions, `/project/settings`, `/health`.                                                                                                                                                                                                | internal                 |
| `controllers/files.py`                                                                            | Upload/download, `/favicon`, `/logo`, `/avatars/*`.                                                                                                                                                                                                                  | internal                 |
| `controllers/index.py`                                                                            | `render_index` — fills the built SPA shell with title, favicon, OG tags, theme.                                                                                                                                                                                      | internal                 |
| `controllers/sessions.py`                                                                         | `LiveSession` / `SessionRegistry` protocols the routes are allowed to see.                                                                                                                                                                                           | internal                 |
| `controllers/account.py`                                                                          | `AccountController` (`/project/account`, its `/actions/{name}`) and the `require_identity` guard.                                                                                                                                                                    | internal                 |
| `controllers/caller.py`                                                                           | `caller`, `caller_identifier`, `assert_session_owner` — reading the scope safely.                                                                                                                                                                                    | internal                 |
| `persistence/`                                                                                    | `records` → `models` → `statements` → `repositories`/`services` → `config` → `writer`.                                                                                                                                                                               | internal                 |
| `persist.py`                                                                                      | The `cl.*` → rows seam: `save_step`, `save_element`, `delete_*`, `open_thread`, `thread_state`; the panel's `drop_elements`, `patch_sidebar`; `split_engine_metadata`.                                                                                               | internal                 |
| `security.py`                                                                                     | `ChainlitAuth(JWTCookieAuth)`, `Identity`, `identity_from_token`, `chainlit_auth()`.                                                                                                                                                                                 | internal                 |
| `oauth_providers.py`                                                                              | The configured OAuth providers and their token exchanges.                                                                                                                                                                                                            | internal                 |
| `transit_store.py`                                                                                | `TransitStore` — the TTL'd one-shot profile-switch handover on a `litestar.stores` store.                                                                                                                                                                            | internal                 |
| `config.py`                                                                                       | `.chainlit/config.toml` decoded with msgspec, plus `config.code` (the registered callbacks).                                                                                                                                                                         | internal                 |
| `account.py`                                                                                      | `@cl.account`'s rules, the JSON Schema, the lenient decode of a stored object, the action outcomes and `element_type_at`.                                                                                                                                            | public (`cl.account`)    |
| `account_badge.py`                                                                                | The one recompute-and-push of the `account.badge` frame, called from the handshake, the route and the emitter.                                                                                                                                                       | internal                 |
| `callbacks.py`                                                                                    | The `@cl.on_*` decorators; each stores a wrapped function on `config.code`.                                                                                                                                                                                          | public                   |
| `context.py`                                                                                      | `ChainlitContext`, `context_var`, `init_context`, and the `cl.context` proxy.                                                                                                                                                                                        | public (`cl.context`)    |
| `emitter.py`                                                                                      | `Emitter` — one method per thing the app can put on screen; produces frames, never rows.                                                                                                                                                                             | internal                 |
| `message.py`                                                                                      | `Message`, `ErrorMessage`, `AskUserMessage`, `AskActionMessage`, `AskFileMessage`, `AskElementMessage`.                                                                                                                                                              | public                   |
| `step.py`                                                                                         | `Step` and the `@cl.step` decorator.                                                                                                                                                                                                                                 | public                   |
| `element.py`                                                                                      | `Image`, `Pdf`, `Text`, `File`, `Video`, `Audio`, `Plotly`, `Pyplot`, `Dataframe`, `CustomElement`, `TaskList`.                                                                                                                                                      | public                   |
| `action.py`                                                                                       | `Action` — a button attached to a message.                                                                                                                                                                                                                           | public                   |
| `user_session.py`                                                                                 | `cl.user_session` — a thin view over `Session.state`.                                                                                                                                                                                                                | public                   |
| `chat_context.py`                                                                                 | `cl.chat_context` — the conversation's messages, kept on the session's state.                                                                                                                                                                                        | public                   |
| `sidebar.py`, `types.py`, `user.py`                                                               | `Sidebar` (the element panel's application half; the model itself is `ws/sidebar.py`), `ThreadDict`/`ChatProfile`/`Starter` plus the profile rules (`matches_device`, `is_offered`, `pick_default_profile`, `check_one_default_per_device`), `User`/`PersistedUser`. | public                   |
| `artifacts.py`                                                                                    | `Artifacts` (the tree's application half: `upsert_topic`, `upsert`, `select`, `replace`, limits, the feed card, `pin_registry_tab`; the model itself is `ws/artifacts.py`).                                                                                          | public                   |
| `host.py`                                                                                         | The way in from code the engine never launched — a route of the application's, a webhook, a job: `deliver_to_thread`, `refresh_account_badge`, `persistence`, `uow`.                                                                                                 | public                   |
| `agent_server/`                                                                                   | The LangGraph Agent Server as an engine capability: `AgentGraph` and its handlers, the stream drawn into messages/steps/artifacts, recovery (rejoin, retry, drain, Stop, steer), the webhook, the grant. See §2 “Agent Server” and its `README.md`.                  | public (`cl.AgentGraph`) |
| `ws/agent_runs.py`                                                                                | `AgentRunsState` — a thread's runs on the Agent Server (`__agent_runs`): status, cursor, the finalize dedup.                                                                                                                                                         | internal                 |
| `background.py`                                                                                   | `cl.run_in_background` — work that runs in the session without holding the composer shut.                                                                                                                                                                            | public                   |
| `cli/__init__.py`                                                                                 | The `chainlit` command: `run`, `hello`, `init`, `create-secret`, `lint-translations`.                                                                                                                                                                                | public (CLI)             |
| `utils.py`, `_utils.py`, `secret.py`, `markdown.py`, `logger.py`, `translations.py`, `version.py` | Helpers, secret generation, `chainlit.md` bootstrap, the `chainlit` logger, translation linting, `__version__`.                                                                                                                                                      | internal                 |
| `frontend/dist`, `translations/*.json`, `sample/`                                                 | Built JS artefacts (not in git), shipped UI translations (the base `load_translation` lays the app's `.chainlit/translations/` copy over, so a key a release adds arrives without the app touching its copy), the `chainlit hello` demo apps.                        | assets                   |

---

## 2. How an application is assembled

There is **one** Litestar application. `ChainlitPlugin.on_app_init` contributes everything
Chainlit needs into the host's own `AppConfig` (`plugin.py`):

- **Routes** — `AuthController`, `ProjectController`, `FilesController` and the `/ws` handler,
  gathered under one `Router(path="/")` that owns Chainlit's `request_max_body_size` and a
  `NotFoundException` handler that refuses to fall back to the SPA. Plus static routers for
  `/public/elements`, `/public` (the app's `public/`) and `/assets` (the bundle), all
  `exclude_from_auth`. The first two overlap on purpose and the more specific one wins:
  `/public/elements` is the same directory with `cache_control=CacheControlHeader(max_age=60)`,
  because an element's `.jsx` is compiled in the browser and an edit to it is a deploy, and
  without a `Cache-Control` a browser applies heuristic freshness. `max_age` and not
  `no-cache, must-revalidate`: Litestar 2.24 never reads `If-None-Match`, so a revalidation
  could only ever be a full download. A host needs no ASGI middleware of its own for this.
- **SPA fallback** — `make_spa_fallback`, registered with `setdefault` on both
  `NotFoundException` **and** `MethodNotAllowedException` (`/login` is a POST route _and_ a
  page). It answers only when `Accept` contains `text/html`; an API miss stays a JSON 404.
- **Auth middleware** — when auth is on, `self._auth.on_app_init(app_config)` inserts
  `JWTCookieAuth`'s middleware at position 0. Its scopes are `{http, websocket}`, which is how
  the upgrade request is authenticated.
- **Dependencies** — `sessions`, `transit`, `runner`, `persistence_enabled`, `security`, `user_service`, all with
  `setdefault` so a host keeps its own bindings. With no persistence, `_bind_absent_services`
  binds `users`/`threads`/`steps`/`elements`/`feedbacks` to providers that raise
  `ServiceUnavailableException`, so routes that do not need a database still mount.
- **Persistence plugin** — when `persistence` is passed, the plugin appends
  `persistence.plugin()` (advanced-alchemy's `SQLAlchemyPlugin`) to `app_config.plugins` and
  merges `persistence.dependencies()`. Litestar iterates `config.plugins` lazily, so appending
  during `on_app_init` works — and it makes plugin-ordering mistakes unreachable.
- **Stores** — the `TransitStore` is registered under `chainlit_transit`, never replacing a
  host's registry.
- **Lifespan** — `bootstrap()` (entry-point check, auth-secret check, `chainlit.md`), then
  `on_app_startup`, then the transit sweeper; on exit `on_app_shutdown` and `rmtree(FILES_DIRECTORY)`.

There is deliberately **no** `create_app` factory and no `mount_chainlit`.

**The account page.** An application declares **one** `msgspec.Struct` with `@cl.account`, and
the engine derives everything else from it: `msgspec.json.schema` is the form the client
renders, `msgspec.convert` is the validator a save runs through, `msgspec.to_builtins` is what
goes into `users.account`, and the same type documents the route. Nothing is mirrored by hand.
`chainlit/account.py` holds the rules: the argument must be a Struct, every top-level field is a
section (a nested Struct) with a non-empty `x-group` or is `x-widget: "hidden"` — anything else
is refused at registration by name, since the page has no place for a scalar at the top or a
section under no caption — and **every** field must have a default, recursively, or the page cannot be drawn for a
user who has never saved and a stale stored value has no baseline to be dropped back to. The
walk is over `msgspec.inspect.type_info`, so `Annotated`, `X | None` and `list[X]` are not
places to hide a required field.

`AccountController` (`controllers/account.py`) serves `GET`/`PUT /project/account` behind
`guards=[require_identity]` — a guard, so an anonymous request never reaches a database session;
it reads the scope the way `controllers/caller.py` does, because with no `CHAINLIT_AUTH_SECRET`
the `user` property _raises_. The GET answers the schema, the values and a `readonly` flag. The
values come from one function, `_render`, that all three routes go through: it decodes the
stored object leniently (a key the Struct no longer declares, or a value that no longer
converts, is dropped with a warning and the rest is kept) — or takes the defaults — and hands
that instance to `on_account_load(user, account, tab)`. The PUT converts the body strictly and
passes msgspec's own message through as the 400 `detail` — "Expected `float` <= 100.0 - at
`$.calculation.margin`" — because the path in it is the only field addressing the client has;
then `on_account_update`, then the **merge** below, then `_render` again with what it stored as
the baseline instead of a second `SELECT`.
`405` when there is neither a hook nor a data layer, `404` when no Struct is registered.
The hooks are stored unwrapped, not through `wrap_user_function`: a hook that raises fails the
request as a 500 rather than being logged away while the engine stores and answers "saved".
There
is deliberately no `[UI]` mirror of "is an account registered": the 404 **is** the
not-configured state. `/account` itself stays a client-side route — no server handler may live
there, or the SPA loses the page.

**The load hook is handed the values, and its return is stored.** `on_account_load(user,
account, tab)` receives what _this request's_ session read, so an application never opens a session
of its own — which, after a `PUT`, answered with the values from before the save, because the
request's session commits in `before_send`. What it returns is the page, and it is also the
next stored value: the engine compares its return with what it handed over, both through
`strip_readonly`, and writes through the same session **only** when they differ. Marking a feed
seen as the page opens is therefore a return value, not a write of the application's own, and a
hook that returns its argument unchanged causes no `UPDATE`. It must return an **instance** —
`account.as_account` refuses a mapping, because `msgspec.convert` would fill every key the
mapping omits with the field's default and the engine would then store those defaults over
everything the user had saved; the way to change one thing is
`msgspec.structs.replace(account, plan="pro")`. `None` is refused with a `TypeError`
naming the fix: the hook is given the stored values, so "fall back to the store" has nothing
left to mean, and a missing `return` would otherwise blank the page. `@cl.on_account_load`
checks the arity at import (`inspect.signature(...).bind(None, None, None)`), so the retired
one- and two-argument hooks are a `TypeError` where the application is read rather than a 500
on the first page load.

**The hook is told which section is on screen.** All three routes take an optional
`FromQuery` `tab`, the Struct field name the dialog's `?tab=` carries, and `_render` hands it
through as the hook's third argument — `None` when the address names no section (the dialog then
opens on its first) or names it empty. It exists because "the page was opened" and "this section
was looked at" are different events: a hook that marks a feed seen on every load clears the
count for a user who came for their balance. The client asks again whenever the user picks a
section, so the hook hears each one; the name is passed through unchecked — which sections exist
is the application's knowledge, and a stale `?tab=` from a shared link reaches the hook as it
was written. The PUT and an action's `AccountRefresh` rebuild the page for the `tab` they were
sent from; the action hook itself is not given it, because it is handed the element it sits on.

**A save stores the user's edit, not the user's document.** `users.account` has a second
writer: an application may put a background arrival — a measurement, a notification — into the
same JSONB row while a page is open on it, and the whole-document `PUT` this replaces dropped it
silently. So `PUT /project/account` carries two documents, `{"values": …, "base": …}`: `base` is
the page the form was filled from, and a save without one is a `428`, because a save that cannot
say what it was editing can only be stored by overwriting. The route then takes the leaves that
differ between `base` and what came back, reads the row **`FOR UPDATE` in the request's own
transaction** (`UserService.locked_account`) and applies the difference to what it finds
(`account.merge_account`); the lock is released when the session commits in `before_send`. The
load hook's write goes the same way, because a hook that spends a second on the network before
it answers is a window of exactly the same kind. `base` comes from the browser and does not have
to be trusted: it decides only which leaves the save claims, which is authority the client
already has over `values`. Lists are matched by identity rather than by position — an arrival
that prepends a row moves every index under it — and the identity is `x-key` where the
application declared one, the element's own contents where it did not; the two rules and what
each gives up are in `account.merge_account`'s docstring. Two writes are **not** merged: an
action's `AccountRefresh(account=…)`, because the hook built its answer from a read of its own
and there is no "what the page showed" to take a difference against, and the first-ever write
for a user, because `FOR UPDATE` locks nothing when there is no row yet.

**`readOnly` leaves are never stored.** A field marked `readOnly` in the schema
(`Meta(extra_json_schema={"readOnly": True})`) is derived — a rate, a balance, a quota — and the
application recomputes it on every load. `account.strip_readonly` puts every one of them back to
**the field's default**, and it runs at each of the three doors into the store: on the `PUT`
before `on_account_update` (so the hook is shown what will be stored, not what the browser
echoed back), on `on_account_load`'s return, and on an `AccountRefresh`'s `account`. Reset to
the default rather than carried over from the stored value because a card in a `list[Struct]`
has no stored twin to carry anything from — the list is rewritten whole and an element's
position is not an identity — and because it is also what a row written under this rule holds,
so the two sides of the "has anything changed" comparison agree and a legacy row does not
provoke an `UPDATE` on every load. `readOnly` on a nested Struct field resets that subtree
whole; the walk goes into Struct fields and into the Struct elements of a list, read off
`msgspec.inspect`'s `Metadata.extra_json_schema`, which is the same thing
`msgspec.json.schema` copies into the document the client renders. An application that shows
derived values therefore needs a load hook to compute them: nothing else can, because nothing
stores them.

The schema conventions the client understands are plain JSON Schema plus a handful of `x-` keys
carried through `Meta(extra_json_schema=...)`: `x-enum-labels` maps an enum value to its label,
`x-widget` picks a control (`slider`, `textarea`, `password`, `radio`, `markdown`, `link` —
a `readOnly` string rendered as a button-styled anchor to the value, which is how an
application puts «Платёжный кабинет» on the page pointing at its own `/billing/portal`
redirect — `cards`, `image`, `title` for a `list[Struct]` drawn as one card per element, and
`hidden` for a leaf the page never draws but the store keeps: a card's id, the run behind a feed
entry, whether it was seen. The form carries a hidden leaf and sends it back untouched, and it is
the opposite of `readOnly` on the server too — `strip_readonly` leaves it alone even when the
same field also says `readOnly`, since resetting it would drop the value it exists to hold),
and `x-actions` puts buttons on a card array or on a tab — each `{name, label, icon?,
variant?}`, `variant` one of `primary`/`ghost` (absent is the outlined button) and `label`
free to carry `{field}` placeholders the client fills from the card — while
`x-actions-field: "<field>"` on a card array names the element field (normally `hidden`)
listing which of those actions that card offers, so a subscription offers «Оплатить» only
while it waits for payment. On a card's string or enum field `x-widget: "badge"` draws the
value as a status chip in the card's header, worded by `x-enum-labels` and coloured by
`x-tones: {value: "success"|"warning"|"danger"|"muted"}`. A `markdown` field may add `x-appearance: "lead"|"muted"|"boxed"` to read as a price, a status line or fine print. `x-widget: "quota"` on a `readOnly` `list[Struct]` draws quota bars from
the element keys `label`, `left`, `total`, `text`, `note`, `badge` (the element Struct is the
application's; `left`/`total` are `int | None`, the rest strings) — the load hook fills it on
every page, `strip_readonly` stores `[]`, and no `x-key` is needed. `x-group: "<caption>"` on a
section field puts that caption over the section in the menu (required, see above). `x-pinned: true` on a section field
marks it for the pinned block in the left panel, and `x-key: true` on a field of a list's
element names that element, which is what lets a save be merged into a list a background write
has since reordered. `[UI.account]` in `config.toml`
decides only whether the user menu shows the row and what it is called; what the page
_contains_ is the Struct.

`[UI.wallet]` (`WalletSection`) is the user's balance beside the avatar and in the user
menu: `label_url` (required) answers `{"label", "short"?, "tone"?: "ok"|"low"|"debt",
"note"?, "plan"?, "plan_url"?}` in the application's words; `refresh_interval` (60 s,
`0` = off), `topup_url`/`topup_target`/`topup_label` make the «Пополнить» button. Absent
table, no chip and no block. The engine passes the table through `/project/settings`
untouched and never calls the endpoint itself.

The panel needs those sections **before** anybody opens the dialog, and `GET /project/account`
is behind `require_identity` and runs `on_account_load`. So `/project/settings` carries the
form as well: when a Struct is registered and `[UI.account]` is enabled, the controller puts
`schema_of(code.account)` at `ui.account.schema` — the same document the page's own route
serves. It is added at the controller, not declared on `AccountSection`: a field there would be
a `schema` key a `config.toml` could write, which is a second description of a shape the Struct
already describes and free to disagree with it. That is what the retired widget layer was.
No Struct, or the section disabled, and the key is simply absent; no `[UI.account]` table at
all and there is no `ui.account` for it to hang off.

**Actions.** `POST /project/account/actions/{name}` runs the hook `@cl.account_action(name)`
registered, under the same controller and the same guard. The body is
`{"path": "watch.items.3", "item": {…}}`: `path` is the dotted address of the card the button
sits on, or the field name of a tab (whose `item` is `null`). The element's **type is resolved
from the registered Struct by walking that path** (`account.element_type_at`, over
`msgspec.inspect.type_info`, peeling `Annotated` and `X | None` and stepping into a list's item
type on a numeric segment) — never from an annotation on the hook, which would be a second
declaration of the thing the user's form was drawn from and free to disagree with it. The item
is then `msgspec.convert`ed to that type, so the hook is handed a typed object. An unknown
action is a 404, an unaddressable `path` or an item that does not fit is a 400 carrying
msgspec's own message, and the hook is stored unwrapped like the other two.

The hook returns one of four Structs, and the answer is a **tagged union** discriminated on
`t` — not one Struct with an optional field per outcome, which could mean two things at once:

| returns                                                                 | answer                                                                                                    | what the client does                                                                             |
| ----------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| `cl.AccountToast(message)`                                              | `{"t": "toast", …}`                                                                                       | toasts                                                                                           |
| `cl.AccountRefresh(message=None, account=None)`                         | `{"t": "page", "page": …}`                                                                                | replaces the page without a reload; the page is built by the same `_render` the GET and PUT use  |
| `cl.AccountOpenThread(chat_profile, transit_message=None, parent=None)` | `{"t": "open_thread", "thread_id" (null when nothing was parked), "chat_profile", "has_transit_message"}` | takes the same code path `session.handoff` takes                                                 |
| `cl.AccountOpenUrl(url, message=None)`                                  | `{"t": "open_url", "url", "message"}`                                                                     | `window.location.assign(url)` in the same tab — a `window.open` after the await is popup-blocked |

Anything else is a `TypeError` and a 500 — and so is an `AccountOpenUrl` whose scheme is not
`http` or `https`, since the client would execute a `javascript:` address in the page's origin.

`AccountRefresh(account=…)` is how an action **changes** what is stored — «Убрать» on a notice,
say. The engine writes it with the request's own session, `strip_readonly` first, and then draws
the page from it through `_render`, so the load hook enriches the action's values rather than
re-reading a row its own session could not see yet. Without it an action had to open a session,
commit behind the request, and watch the page the request went on to build show the value it had
just retired. `account=None` stores nothing — an action that only looked at something is not a
write — and the page is still rebuilt, because the load hook may have something new to say.

The handover is **the existing transit, one
implementation**: `transit_store.mint_handover` mints the successor's thread and parks the
record under it, and both `emitter.set_chat_profile` and this route call it — the emitter keeps
only the session state around it (discarding the id a previous switch parked). The value never
travels through the browser: the client is told a thread id and a boolean, the arriving socket
claims the record in `ws/handshake.py`, `TransitStore.claim` refuses a foreign owner, and the
application reads `cl.user_session.get("transit_message")` in `on_chat_start`. The route
receives the store through the `transit` dependency the plugin provides by `setdefault`,
next to `sessions`.

**The badge.** `@cl.on_account_badge(user, account) -> int` says how many things the page holds
that the user has not seen, and the number is **pushed** on the socket as `account.badge` —
there is no route to poll and nothing on the client zeroes it. `chainlit/account_badge.py` holds
the one recompute-and-push, and three places call it: `runner.on_ready` (every hello, because a
browser that has been shut for a day knows nothing and a reconnect is exactly when its copy is
stale), `AccountController.read` after the page is built (the application marks things seen
inside `on_account_load`, so the count changes as the page is served), and
`cl.context.emitter.refresh_account_badge()` (a run in the chat moved it). Each pushes to
**every** live session of that user — `SessionRegistry.sessions_of`, scanning with the same
`is_owned_by` the takeover uses — because the page and the chat are usually two tabs and only
one of them did the thing. No hook means no frame, ever. The handshake's call swallows a hook
that raises: an exception escaping `on_ready` lands in the connection's task group and closes
the socket, and nobody asked for this number there. The other two let it raise, because they
are answering a request the application made.

The hook is **handed** the account values, exactly as `on_account_load` is, and the arity is
checked at import the same way. The route passes `strip_readonly` of what it just rendered — so
the mark-as-seen the load hook returned is already in what the badge counts, and the pushed
number is right in the same request rather than one page load behind; a hook that opened a
session of its own would read the row from before that write, which commits in `before_send`.
The other two have no injected session, so `ApplicationRunner.stored_account` reads the row
through the runner's own `persistence` (`isolated`, because both callers sit inside the
websocket's task group) and decodes it with the same lenient `decode_stored` the route uses —
a key the Struct retired must not take the badge down on every handshake. All three therefore
hand over the values as the **store** holds them, so the hook sees one shape whichever asked;
a derived (`readOnly`) number is the hook's to compute from them, because nothing stores one.
`account` is `None` only when the application declared no `@cl.account`.

**The welcome screen is described, not drawn.** `Starter`, `StarterCategory` and `ChatProfile`
(`types.py`) are plain dataclasses that `/project/settings` serialises with `asdict`; every
field is a statement about intent and none of them is validated here.

A `Starter` carries a `label`, a `description` (the second line: what the click will do), a
`caption` (a short note the application sets apart — a price, a duration; the fork has no
vocabulary for what a starter costs), `highlight`, and `disabled`, which is shown and refuses
the click. `href`, `profile` and `message` are three answers to the same click and the client
takes the first it is given — **`href` → `profile` → `message`**; `href` is an address inside
the application (`/account?tab=items`) and leaves the chat alone. A `StarterCategory` is a
section of that screen: `label`, `description`, `collapsible` (permission to fold, not state —
a phone folds, a desktop does not) and `layout`, one of `tiles` / `plates` / `rows`.
A `ChatProfile` adds `composer_hint` (markdown under the composer on an empty chat, in that
profile only) and `listed`: `listed=False` is a **door** — not offered in the switcher, not
eligible as the default, still reachable by a starter's `profile=`, by a server-side handoff
and by resuming a thread.

`layout` is a bare string for the reason `device` is: a value this side refuses is a value a
newer application cannot ship to an older client, which would otherwise have degraded it to
`tiles` itself. By the same rule nothing here rejects a starter that sets both `href` and
`profile`. `sample/starters_demo.py` is the smoke app that exercises the whole set in one
screen.

**The profile rules are stated once, in `types.py`.** `matches_device(label, device)`,
`is_offered(profile, device)` and `pick_default_profile(profiles, device)` are the client's own
`matchesDevice`, `offeredProfiles` and `pickDefaultProfile` — same fail-open on a label nobody
recognises, same refusal to pick an unlisted profile as the default, same last-resort fallbacks
so a list where everything is filtered out still yields a name. They are exported so an
application reasons about its own list the way the browser will, instead of keeping a Python
copy of a TypeScript rule that is one release from disagreeing.

Nothing is _enforced_ at the wire: `listed=False` with `default=True` is still advertised, for
the reason `layout` is a bare string. `check_one_default_per_device(profiles)` is the opt-in
gate, and it is meant to be called where the list is built — next to the literal, at import, so
a configuration that would land somebody nowhere is a start-up error rather than a blank page.
It raises on an unlisted default separately from a miscount, because that is a mistake about
what `listed` means rather than a wrong number.

**Two entry points, one wiring.** `chainlit run app.py` (`cli/__init__.py:build_app`) loads the
user's module, then builds `Litestar(plugins=[ChainlitPlugin(config, persistence=..., configure_logging=True)])`
and serves it with uvicorn. Persistence is opt-in via `DATABASE_URL`. A prefix is passed to
uvicorn as `root_path`, never as `Litestar(path=...)`. Embedding is the same plugin in the
host's own `Litestar(...)`; the host must set `request_max_body_size` itself if it wants
Chainlit's limit on its own routes.

**Configuration.** `.chainlit/config.toml` under `APP_ROOT` (`CHAINLIT_APP_ROOT`, default cwd)
is decoded into `msgspec.Struct` sections — a wrong type, an out-of-range literal **and a key
no section declares** are all refused at startup, by name (`Settings` sets
`forbid_unknown_fields`, and `decode_settings` checks the top-level tables itself, since no
Struct ever sees a fifth one). A retired key configures nothing, and a file that half-loads is
a file whose deployment believes it turned something on. `ChainlitConfig` itself is a plain
class; `config.code` (a `CodeSettings` dataclass) holds what the `@cl.*` decorators
registered.

Two `[UI]` switches decide what the entry screen and the header show, and both ride the wire
as plain fields (`Settings` has no `omit_defaults`, so the client never guesses one of its
own). `welcome_avatar` (default `true`) is whether the welcome screen opens with a picture —
the profile's `icon`, or the app logo where no profile names one; `false` starts it with the
profile's description instead. `header_wordmark` (default `false`, upstream's header) draws
`ui.name` as a wordmark at the left of the header. Their defaults point in opposite
directions on purpose: `_overlay` counts a field as set when it differs from its class
default, so a profile can hide an avatar and can turn a wordmark on, and neither can be
undone from a profile once the base section has moved it. The wordmark is also the one entry
`mobile_header` may name that has nothing behind the overflow button — a phone draws it only
when that list says `"wordmark"`.

### Reaching the engine from outside a session

Everything else in the `cl.*` API is written for code the engine launched: it reads the context
var, and that is how it knows which conversation it is in. An application also has code the
engine never launched — a route of its own, a webhook a background service calls back on, a
scheduled job — and `host.py` is the whole of what that code may reach.

| call                                                                                                                         | what it answers                                                                                                                                                                                                                  |
| ---------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `await cl.deliver_to_thread(thread_id, content, *, author=None, id=None, metadata=None, user_identifier=None, actions=None)` | Where a message goes when the chat may or may not be open, with its buttons. Returns `"live"` or `"stored"`.                                                                                                                     |
| `await cl.refresh_account_badge(user)`                                                                                       | The context-free half of `emitter.refresh_account_badge()`: recount and push to every session of that user.                                                                                                                      |
| `cl.persistence()` / `cl.uow()`                                                                                              | The engine's database wiring, and one unit of work over it (`unit.threads`, `unit.steps`, `unit.elements`, `unit.users`, `unit.feedbacks`), so an application writes beside the engine's rows rather than through a second pool. |
| `async with cl.in_thread(thread_id, *, user_identifier=None) as scope` (also `cl.host.in_thread`)                            | Any `cl.*` code in that thread: its live session if there is one (`scope.live`), else a session built from the stored thread for the block, whose writes the next resume reads.                                                  |
| `cl.element_file_url(thread_id, element_id)`                                                                                 | The blob route an application has to link to. It is a route, so it is the engine's to name.                                                                                                                                      |

`deliver_to_thread` is the one with a decision in it, and the decision is transport state the
application has no business reading. The registry holds a session on this thread → the message
goes out the way every other message does: bound context, `Message.send()`, so it lands on
screen, in the transcript the reconnect replays, and in that session's ordered writer. _Live_ is
not _connected_: a session inside its disconnect grace still owns the conversation, and the
frame queued now is what the reload gets back. Nobody holds the thread → one unit of work,
**owner first**: `steps.save` creates the thread row behind a step whose thread does not exist
yet, and a row created that way has no user, so the conversation would never appear in anybody's
history; then the step, then `threads.touch` so it sorts as of now. Neither a session nor
persistence is a `RuntimeError`, not a silent drop — the caller has somebody waiting for that
result. Whether a repeat is the same message is the caller's question and `id` is the answer: the
step is upserted, so a webhook that mints a deterministic id is delivered once however many times
it arrives. `actions` take whichever road the message takes: `Message(actions=…)` on the live one,
and on the stored one the row carries them under `steps.metadata["__actions"]` (each with
`forId` = the step id), so the next resume draws them — a result delivered into a closed tab
with its "what next" dropped is a result the person can read and not act on.

The runner is reached through a module-level handle set in `ApplicationRunner.__init__`
(`chainlit.runner.current_runner`), which is **not** exported: an application holding the runner
holds the transport, and every method on it is a promise this fork has not made.

`cl.run_in_background(coro)` is the other direction — application code the engine runs, from
_inside_ a session, as work that does not hold the composer shut. See §3.

### `cl.host.in_thread` — any `cl.*` code, in a thread, from outside

`deliver_to_thread` generalised: a webhook or a job binds itself to a thread and then uses the
ordinary API (`cl.Message`, `cl.Step`, `cl.Artifacts`, `cl.user_session`). The runner decides
(`ApplicationRunner.in_thread`):

- already inside that thread → the scope in force, nothing rebound;
- a session holds the thread → wait for its arrival to settle (`Session.settled`), bind to it,
  `scope.live = True`;
- nobody does → take the thread's **gate** (`thread_gate`, an in-process lock per thread), build
  a _detached_ session from the stored thread exactly as a resume would (`_restore_into`: the
  transcript, panel, composer, artifacts, `__agent_runs`, `user_session`), with an aborted outbound
  and its own writer; bind; on the way out patch the application's changed `user_session` keys,
  drain the writer, `threads.touch`, release the gate. `scope.live = False`.

A resume arriving meanwhile reads the stored thread under the same gate, so it sees every row the
block wrote, never half. `deliver_to_thread`'s stored road takes the gate as well. No persistence
→ `RuntimeError`; a thread that is not there → `LookupError`; another owner than
`user_identifier` → `PermissionError`. The gate is per process — one replica owns a thread's
sessions, as with the registry.

### Agent Server

`cl.AgentGraph` declares a graph on a LangGraph Agent Server (0.20, `langgraph-sdk` 0.4 as the
`agent-server` extra); the engine owns the rest. The contract and the recovery rules are in
`backend/chainlit/agent_server/README.md`; the structure:

| module                     | role                                                                                                                      |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| `agent_server/graph.py`    | the declaration, handlers, the public calls; deterministic drawing ids `uuid5(ns(chainlit thread), "agent:<kind>:<key>")` |
| `agent_server/engine.py`   | start, read (`drive`), recover, finish (`finalize`); the runner's Stop and resume hooks; the webhook's finish             |
| `agent_server/render.py`   | `updates`/`custom` frames → `cl.Message`/`cl.Step`/`cl.Artifacts`; reconcile from state                                   |
| `agent_server/liveness.py` | `assess`: alive / slow / stream lost / silent / stuck / failed, from three clocks — pure                                  |
| `agent_server/frames.py`   | the `{"chainlit": {...}}` engine frames; schema in `frames.schema.json` (`scripts/gen_agent_frames.py --check`)           |
| `agent_server/feed.py`     | the feed journal: conversation lines the graph did not see and clicks, in front of the next run's `messages` — pure       |
| `agent_server/grant.py`    | the run grant: mint and verify, stdlib only                                                                               |
| `agent_server/client.py`   | the only importer of `langgraph_sdk`; retries, `cancel_run(taken=…)` through `params`                                     |
| `agent_server/webhook.py`  | `POST [agent_server].webhook_path`, token-guarded, outside the app's auth                                                 |

A run is finished — `@on_end` called — once, by whichever of three readers gets there first: its
own stream, the server's webhook, or a cold resume. The dedup is `AgentRunsState.claim_final`, a
synchronous check-and-set on the thread's one session (live or detached), so in one process two
roads cannot both pass it; drawing is idempotent by id, so the losers draw nothing twice.
A run that **failed** under a live reader is the reader's (`AgentRunsState.reading`, in memory):
the webhook leaves it alone, because the reader may retry it from its checkpoint, and an `@on_end`
with the error would have closed the application's side of the work the retry goes on with.

Hooks into the runner, looked up through `sys.modules` (an app that never declared a graph pays
nothing): `_after_stop` → `engine.on_stop` (Stop cancels the runs on the server — the reading
task's cancellation alone never does, since teardown cancels it too); `_resume_hooks` →
`engine.on_resume` before `on_chat_resume`, follow-ups (rejoin, re-ask) launched after it. The
plugin mounts the webhook when `webhook_path` is set and closes the SDK clients on shutdown.

---

## 3. The websocket

One raw `@websocket("/ws")` handler (`ws/connection.py`). This is the **only** duplex option in
Litestar 2.24: `websocket_listener` is turn-taking, `websocket_stream` is send-only, Channels'
`Subscriber` drops frames on a full queue. Do not re-litigate this.

**Objects.** `Session` is the conversation and outlives its sockets. `Connection` is one
accepted socket and holds what a second socket must not share: `generation` (never reused),
`seq`/`last_ack` (this socket's heartbeat state), and `current` — the only question any loop
asks. `session.current` is the single owner; a connection that has lost it does nothing further
to the session.

**Whose turn it is.** `task.indicator` carries two booleans read off the session's tasks at the
same instant, never a counter. `running` (`session.is_busy`) is the spinner: any task alive and
no question open — a task parked on an ask is alive, but the one who has to act is the user, and
a lit spinner over a question lies about that. `accepting` (`session.accepting`) is the composer:
no **foreground** task, or a question open.

The two came apart when an application gained a way to say which kind of work it started.
`cl.run_in_background(coro)` runs a coroutine under the same bound context as `on_message` and
with the same spinner, and the one difference is where the handle is kept: a foreground turn
lives in a slot (`session.current_task`) so the next turn replaces it, and background work lives
in a **set** (`session.background_tasks`) because the whole point is that the next message starts
its own `on_message` beside it. A slot here would silently drop the running task's handle — and a
task nothing holds is one `stop` cannot cancel and teardown cannot reap.

Background is about the composer, not about outliving the chat: `_stop_work` cancels the set and
so does `cancel_work`, and `has_live_task` counts it, so the session is kept, its steps are
protected and its thread is not pruned underneath it. Work that must outlive the conversation
belongs to the application and comes back in through `cl.deliver_to_thread`.

**Identity.** The client names a **thread** and nothing else — `hello` carries no session id.
The server mints the session handle and announces it in `session.ready`; the client keeps it in
memory (never in storage) and uses it to address HTTP calls that act on live objects: uploads,
action buttons, custom-element writes. There is no refusal in the handshake: every `hello`
opens.

**Handshake.** Accept → `_first_hello` (10s deadline, must be a well-formed `hello`, else close
4400/4413) → `arrive(...)` → `on_arrival` → `Connection` → `_take_over` → `_serve`.

**One arrival at a time per conversation.** Everything from `arrive` to `_take_over` runs under
a per-thread `asyncio.Lock` (`arrivals`, a `WeakValueDictionary` in the handler closure; a hello
naming no thread takes none). `arrive` registers and returns, then `on_arrival` does database
work — so without it two hellos for one thread resolved **backwards**: the second claimed the
session the first had just registered, adopted it and started replaying, and then the first woke
from its `_resume` and adopted it back. The tab the user opened last was the one closed 4409,
and the frames it had queued drained onto the tab it replaced. The key is the thread the client
_asked_ for, not the one its session ends up in — `_disown_thread` may move it, which leaves the
requested thread free for whoever was waiting, exactly as it should. Not in the registry, which
is lock-free and synchronous by design: this is the opposite concern, a stretch of the handshake
that must await.

**`_take_over` order** is load-bearing and must not be reordered:

1. `session.adopt(connection)` — become current first, so the previous handler's loops are
   already stale.
2. `await session.outbound.detach()` — stop the previous writer _before_ a frame is queued,
   or `session.ready` drains onto the dying socket.
3. `outbound.send(ready, first=True)` then `outbound.attach(socket)` — the ready frame goes to
   the _front_ of the backlog; whatever the previous socket never took is a continuation the
   client is entitled to, but after the frame it resets on.
4. The goodbye to the previous connection is **returned**, not awaited here — it runs as a task
   inside `_serve`'s group so a frozen peer's close timeout cannot hold the new client's replay.

**`_serve`** opens one `anyio.create_task_group()` with `_read_loop`, `_heartbeat`, the optional
goodbye, then `await restore(...)` and `await on_ready()` — restore runs _concurrently with the
reader_ on purpose, because an answer typed before the reload arrives during it. Exceptions are
caught with `except*` (anyio wraps even a single child exception in an `ExceptionGroup`).

**`Outbound`** belongs to the session; the writer task belongs to the socket. `send` never
blocks, awaits or raises. Frames are **peeked, not popped** — a frame lost mid-`send_text` is
resent by the next writer (upserts are idempotent; a hole is not recoverable). Backlog is
bounded at `DEFAULT_MAX_BACKLOG = 1024` frames; overflow closes the connection with 4429 rather
than dropping a frame. Three terminations: `drop` ends the _connection_ and keeps the queue,
`abort` is terminal and discards, `close` flushes then closes. A stop the writer cannot answer
within `FORCE_CLOSE_GRACE = 1.0s` cancels it and closes from the aborting task.

**`SessionRegistry`** is keyed by `thread_id` — one session per conversation — with a secondary
index by session handle for the HTTP routes (`find`, `get`, `mark_*`, `discard`). `register`
raises `ThreadHeld` if the thread is taken, and nothing may `await` between `claim` and the
`register` that acts on it. `claim(thread_id, user)` returns two outcomes: `KEPT` (the thread is
held and it is this user's — the session takes this socket and the previous one is closed 4409)
or `CREATED` (nobody is in it, **or** somebody else is; a foreign thread is answered with a
fresh one of the caller's own and its tenant is not touched). Why the socket opened is not
consulted: a reload, a duplicated tab and a transport blip all say the same sentence.
`has_live_task(thread)` and `protected_step_ids(thread)` are single lookups.

**`ApplicationRunner`** is the application half: `make_session` (mints a thread id and, with
persistence, a `SessionWriter(hold_until_interaction=True)`), `on_arrival` — the **one** place
that decides start / resume / nothing — `on_ready` (which only carries out what `on_arrival`
decided), `on_disconnect`, `_reap`, `relinquish`/`release`/`release_soon`, `teardown`,
`on_message`, `on_stop`, `call_action`.
`requested_thread_id` is what the client _asked_ to resume; `thread_id` may be the id the
session was minted with, and only an asked-for thread can be reported missing.

### Sequences

**Fresh visit.** `hello{pageLoad:true}` naming no thread → `claim` = `CREATED` →
`make_session` mints a handle and a thread → registered → `on_arrival`: `_claim_transit` finds
nothing, `_resume` returns false (nothing was requested), `chat_started = True`,
`start_chat = True` → `session.ready{restored:false}` naming both ids → `restore` sends nothing
but `task.indicator{running:false}` → `on_ready` launches `on_chat_start` as the session's
`current_task`.

**Reload or reconnect (KEPT).** `hello{threadId:T}` where `T` is held by this user → `claim` =
`KEPT` → session marked connected, its reaper cancelled → `on_arrival` returns on the first
line (this decides nothing) → `session.ready{restored:true}` queued at the front, ahead of the
frames the old socket never took → `restore` replays transcript, elements, each step's
buttons after it (`action.add`, in feed order), a live ask with **what is left** of its deadline → `on_ready` starts nothing. `pageLoad` decides only how much
the replay rebuilds. **The hooks do not run again**: a session survives F5 whole, `user_session`
and all, and `on_chat_start` / `on_chat_resume` fire only when there is no live session — a
fresh chat, or a resume after the reaper.

**Resume of a stored thread (cold).** Reachable only when nobody is in `T`: the reaper came, or
the user pressed "New chat". `hello{threadId:T}` → `claim` = `CREATED`, `requested_thread_id =
T` → `on_arrival` → `_claim_transit` (no record) → `_resume`: load `ThreadDetail`. A miss never
produces an error frame — the thread does not exist, or is someone else's, and either way
`_disown_thread` gives the session a fresh id and a fresh writer; the client learns from
`session.ready.thread_id` naming a different thread than it asked for. Otherwise
`hide_resume_deleted`, the panel's rows split out of `detail.elements` (see below), state and
profile from metadata, `session.artifacts` from `metadata["__artifacts"]`, transcript loaded, `session.sidebar` rebuilt from `metadata["__sidebar"]`
plus those rows, `first_interaction = "resume"`, `resumed_thread_id = T`, `chat_started = True`,
`writer.open_gate()` → `session.ready` → `restore` sends `thread.resume` as a snapshot, then
every step's buttons as `action.add`, then the panel's elements and `sidebar.state`, then `composer.state`, then `artifacts.state` → `on_ready` launches `on_chat_resume` followed by
`on_thread_ready` in its own slot (the second runs even if the first raised).

**The composer across a reload and a resume.** `cl.Composer.set(placeholder=, hint=)` replaces the
thread's composer state whole — the placeholder of the input and the hint line under it — and
`clear()` returns both to the configured defaults. Like the panel, the state is the engine's to
restore: it is persisted under `__composer` in thread metadata (an engine key, so neither
`user_session` nor `on_chat_resume` sees it), `_resume` reads it back, and `restore()` sends
`composer.state` after `sidebar.state` on every replay — the default too, as a bare frame, so a
client that missed a `clear()` while disconnected is corrected. The replayed `task.indicator`
carries `accepting`, so a reconnect in the middle of a turn keeps the composer and the buttons shut.

**The element panel across a cold resume.** Restoring the panel is the engine's job; an
application that had to replay a recipe of its own in `on_chat_resume` was remembering what the
server forgot. `cl.Sidebar.set_slot(..., persist=True)` (the default) sends each element with
`for_id=None`, so the row lands in `elements` with `forId NULL` — which is exactly what
`_resume` splits on. Those rows are **removed from `detail.elements` before** `_transcript_of`
and `_thread_dict` run, or a fifty-card panel would go out twice: once inside `thread.resume`
and again as the upserts `restore()` sends ahead of `sidebar.state`. What the panel _is_ lives
in thread metadata under `__sidebar` — the `sidebar.state` frame minus `rev` (a session's
counter) and minus the `preview` slot (a borrowed element of the feed) — and
`ws/sidebar.state_from_meta` reads it back: a slot keeps only the ids it has rows for, an empty
slot is dropped (except the pinned registry, below), a row nothing names is ignored, `rev` starts at 0. Only the cold path rebuilds;
a `KEPT` session keeps its live model, so an F5 is unchanged.

**Artifacts: topics, the address, the card and the registry tab.** `cl.Artifacts` is the
engine's projection of what one thread has found — topics, artifacts under them (a tree by
`parent`), the active address `{topic, aid?}` and the limits — for the three places the client
draws it: the registry «Всё в этом чате», a topic's tab, the tree in the history. There is no
address chip (owner's decision 23.12): the address is a hint to the application's agent of
what the person is looking at, carried on `message.address`; the user moves it by a tap on a
topic or by opening an artifact, and `artifacts.user` has no `clear`.
The data behind an artifact (cards, files) stays the application's; at a disagreement the
application calls `replace(state)`. The model is `ws/artifacts.ArtifactsState`, by the pair
`sidebar.py` / `ws/sidebar.py` and for its reason (`ws/session.py` cannot import a module that
reaches for `chainlit.context`). Every application mutation is one model change, one
`persist.patch_artifacts` and one `artifacts.state` frame, full and idempotent.

- **Keys.** The tree lives in thread metadata under `__artifacts` (`ARTIFACTS_META_KEY`): the
  frame minus `rev`, an engine key like `__sidebar` and `__composer` — in
  `persist.ENGINE_METADATA_KEYS`, repeated in `controllers/project.PRIVATE_METADATA_KEYS`, never
  in `user_session`, never in the hooks' metadata. `list_threads` projects it down to the tree
  without cards (`artifacts_tree_meta`, keeping `card.kindLabel`). An artifact's **feed card** is
  a step the engine creates on the first `upsert(card=…)` and remembers on the node
  (`card_step`); the step row carries `__artifact` (`ARTIFACT_STEP_KEY`) in `steps.metadata`,
  taken back out on read like `__actions`, and the wire carries it as `Step.artifact`. Which step
  is a card is decided by the tree (`card_step`), not by the key — that dict is the browser's to
  fill. The step never enters `chat_context`.
- **`rev`.** Both sides move the address, so the frame carries `rev` and `artifacts.user` quotes
  it back; the answer rule is `sidebar.user`'s for a scalar move — silence while `rev` is current,
  the whole frame for a stale `rev` or an address that names nothing. As with the panel,
  **an `artifacts.user` applied in silence does not move `rev`**. The client does
  not bump its copy for a local op, so a bump on the server would make the next tap stale and
  cost a redraw; `rev` moves only on the application's mutations. A stale op gets the full frame
  at the current `rev`. `rev` starts at 0 on a cold resume. No `sidebar.state` is ever sent in
  reply to `artifacts.user`: the panel half of `select`/`open` (activate the artifact's slot, and
  raise it for `open`) is the client's own. `@cl.on_artifact_select` runs in the background only
  when that half cannot succeed — the node has no slot, or its slot is not open.
- **Restore.** `_resume` rebuilds `session.artifacts` from `__artifacts` **before** the transcript
  (the transcript asks the tree which steps are cards) and long before `on_chat_resume`, so an
  application does not restore the tree. `restore()` replays `artifacts.state` after
  `composer.state` and before `task.indicator`, the empty state too — the composer's reason: a
  client that kept its atoms through a blip needs "this is all of it". A `KEPT` session keeps
  its live model.
- **The registry tab.** `cl.Artifacts.pin_registry_tab()` pins «Всё в этом чате» to the element
  panel as the reserved slot `__artifacts` (`ws/sidebar.REGISTRY_SLOT`; a slot id, not to be
  confused with the metadata key of the same spelling). It holds no element — the client draws
  `ArtifactRegistry` from `artifacts.state` — and so breaks two panel invariants on purpose: it may
  be empty, and a panel left holding only it is not "emptied" (it stays visible on it). It is
  never closable and always the **last** tab: `set_slot` inserts a new slot before it (a preview
  too), and `state_from_meta` puts it last whatever order was stored. Only `unpin_registry_tab`
  removes it: the user's cross is refused (it has none), `cl.Sidebar.set_slot`/`close_slot`
  refuse the id before sending anything, and `clear` keeps it while putting the panel away.
  Pinning neither activates the tab nor raises the panel, and pinning twice is once. It is a
  `persisted` slot with no rows, so `sidebar_meta` writes it into `__sidebar` and
  `state_from_meta` keeps it although no row names it — it survives a reload and a cold resume
  without `on_chat_resume`. Its title travels as `""`: the client names it from its catalog
  (`artifacts.registry.tab`).
- **A topic's tab.** A tap on a topic in the history sends `sidebar.user` op `topic`
  (`topic` field): `SidebarState.open_topic` opens the reserved slot `__topic:<id>`
  (`ws/sidebar.TOPIC_SLOT_PREFIX`), activates it and shows the panel — structural, answered with
  the full `sidebar.state`; an unknown topic is a refusal. One at a time: another topic replaces
  it where it stands. No elements (the client draws the topic's artifacts read-only from the
  tree, with `ArtifactNode.created` — the application's date, or stamped on the first `upsert`),
  closable, never persisted. `cl.Sidebar.set_slot` and the model refuse the prefix.

**A message's buttons across a reload and a resume.** The client keeps actions in memory only,
so a row of buttons under a message survives neither an F5 nor a resume unless the server gives
it back. `TranscriptEntry.actions` holds them in the session: `Emitter.add_action` files the
button under the transcript entry its `forId` names (a button re-sent under another step
_moves_), `remove_action` takes it out, `delete_step` drops it with the entry — and each returns
the entries it changed, which `Action.send`/`Action.remove` hand to `persist.save_actions`. That
writes the entry's whole row under `steps.metadata["__actions"]` (`STEP_ACTIONS_KEY`) as one
`PatchStep` — a merge that touches no other key; an empty row deletes the key. The column is
written **whole** by every other save of the step, and `Message.update()` saves the
application's metadata as it stands, so `upsert_step` carries `__actions` over when the incoming
object does not name it (`_metadata_keeping_actions`); one that does — the stored road of
`deliver_to_thread` — wins. No migration: the key rides the existing JSONB column and deleting
the step deletes it. On the way back `_transcript_of` takes the key out of each step into
`entry.actions` (`_stored_actions`: `forId` forced to the step the row was read from, and a row the wire refuses dropped with a warning rather than failing the resume), and `_thread_dict`
strips it from what the hooks and the snapshot see; `GET /project/thread/{id}` and the share
route strip it too (`without_step_actions`) — a shared link must not hand out every button's
payload. `restore` sends a step's buttons after its step on the replay branch and after the
snapshot on the resume branch, then the live ask's `restore_actions` minus any id already sent.
An ask's own buttons never enter the row: `AskActionMessage` sends them before
`send_ask_user` puts the question in the transcript, so the step is not there to hold them, and
they come back only with the question. A click (`call_action`) changes nothing here — the button
stays until the application removes it, as it does on the live screen.

**Thread held by another user.** `claim` = `CREATED` and the claim names the tenant, so nothing
is requested: the session is minted on a thread of its own, the database is never consulted,
and the stranger's session is not touched. With authentication off `is_owned_by` is true of
every pair, so the uuid4 in the URL is the whole capability — like a share link.

**Profile handoff.** `emitter.set_chat_profile` mints the successor's **thread**, parks the
transit record under it and sends `session.handoff{nextThreadId}`. The browser navigates there;
the arriving session finds the record in `_claim_transit`, which is what identifies the arrival
as a handover — so `_resume` is skipped and the freshly minted thread is not looked up and
disowned.

**Takeover by a second tab.** Two tabs on one URL is a takeover by design. The new socket adopts
the session, the old writer is detached, and the old connection is closed 4409 (`SUPERSEDED`)
from inside the new handler's task group; the client treats 4409 as terminal and does not
reconnect. The old handler's loops see `connection.current is False` at their next await and
leave without touching the session — its `finally` block is entirely conditional on
`connection.current`. There is no sweep: a thread holds one session, so there is nothing to
evict.

**"New chat" (`session.clear`), and the end of a chat.** `runner.release`: `relinquish`
(discard the entry) → **the end-of-chat step** — `on_chat_end`, then the `PatchThread` carrying
`persist.thread_state` — → `teardown` (cancel work, end any ask and write the interrupted-ask
row, close the writer, discard files, `outbound.abort(1000, "released")`). Discarding first
frees the thread in the same turn, so reopening it from the history resumes it from the database
instead of being handed the blank session that was sitting on it, and the boolean `relinquish`
returns is the guard that makes the end-of-chat step happen **exactly once** across the reaper,
`session.clear` and a deleted thread. `on_disconnect` schedules no reaper for a session the
registry no longer holds.

Three consequences worth stating plainly. `on_chat_end` is about the **conversation**, not the
socket: it does not run on an F5, a blip or a second tab, and an abandoned chat hears it at the
reaper (+300s) rather than at the drop. The metadata patch is the **only** write of
end-of-session `user_session` state — `persist.open_thread`'s patch fires once, at the first
interaction — so it has to happen before `teardown` clears `session.writer`; in `on_disconnect`
it ran after and was silently skipped. And `on_disconnect` keeps a copy of the patch as
insurance on any drop, which is cheap and costs a session nothing.

The release from `session.clear` is **scheduled, not awaited** (`Session.release_soon` →
`ApplicationRunner.release_soon`): the reader is a child of `_serve`'s task group, and a
teardown awaited there drains the database writer inside a scope the heartbeat can cancel — one
unanswered probe and `aclose` dies mid-flush with rows still in it, and `discard_files` and the
abort never run. Only the `relinquish` happens in the reader's own breath. `_reap` and
`DELETE /project/thread` keep the awaitable `release`: the second needs the drain finished
before it removes the rows.

The close code is **1000**, not `CloseCode.INTERNAL`: nothing failed, the conversation was given
up on purpose, and a client still listening should be free to reconnect into a fresh chat rather
than be told the server broke. `CloseCode` stays private-use (4000–4999) and gains nothing.

**Deleting a thread.** `DELETE /project/thread` releases the live session in that thread before
removing the rows — the teardown drains a writer that may still have something to file, and a
session left running would re-create the row the user just deleted.

**Heartbeat timeout.** `_heartbeat` wakes every `HEARTBEAT_INTERVAL_MS = 20_000` ms, checks
`connection.current`, sends `hb{seq}`, sleeps again, and if `last_ack != seq` calls
`outbound.drop(4408)` and cancels the group. `drop`, not `abort`: the socket is finished, the
conversation is not, and the queue is kept for the reconnect.

---

## 4. Wire protocol

Full map in **`backend/chainlit/protocol/README.md`**. 27 server tags, 8 client tags, msgspec
tagged unions discriminated on `t`, JSON text frames only (no binary branch — audio is gone,
files are HTTP).

Invariants:

- **`session.ready` is always the first frame** on an accepted socket, and it is the frame the
  client flushes its outbound buffer on. Nothing may be sent before it — which is why
  `on_arrival` may change state but must not send. It carries both ids: the thread the session
  ended up in (which may not be the one asked for) and the handle the HTTP routes are addressed
  with.
- **`hello` carries no session id.** The thread is the only identity a client may offer, and
  every field of `hello` is optional.
- **Upserts are idempotent**; `step.update` carries a `StepPatch` where absent means "no
  opinion". A duplicate frame after a mid-write socket loss is harmless.
- **Failures are addressed.** `error{code,message}` leaves the socket open (`ErrorCode`:
  `bad_message`, `unknown_tag`, `ask_slot_busy`, …). A failure that must also
  close sends a `CloseCode` too: 4400 bad handshake, 4401 unauthenticated, 4408 heartbeat
  timeout, 4409 superseded, 4413 frame too large, 4429 backlog exceeded, 4500 internal. 4429
  must be retried by the client; 4409 and 4401 are terminal and must **not** be. 4403 and 4404
  are retired — a refusal about a thread was an answer about a row that exists, and the server
  now answers with a thread of the caller's own instead.
- **4401 is sent by the auth middleware, not the handler.** `WebSocketAwareJWTCookieMiddleware`
  (`security.py`) accepts the upgrade itself and then closes it, because a refusal before an
  accept is an HTTP 403 by the ASGI spec and the browser's WebSocket API never exposes a status:
  the tab would see a bare 1006 with `opened: false`, the same thing an unreachable server looks
  like, and reconnect forever. The route handler never runs for a refused credential, so nothing
  in `ws/` has to answer for one. Only `NotAuthorizedException` is answered this way; any other
  failure still propagates and closes 4500.
- **`task.indicator` carries two booleans, not one inverted.** `running` is the spinner,
  `accepting` the composer, and they disagree exactly while a `cl.run_in_background` run is
  going. `accepting` is `omit_defaults`-absent when true, so a client that never hears about it
  keeps its composer open — the permissive answer is the missing one.
- **`sidebar.state.force` is the only field that is not a projection of the model.** It
  describes the instruction: "raise the panel even where the screen would rather it stayed
  put" -- the application's (`Sidebar.show()`, `activate="force"`), or the person's own, when a
  frame answers their `show`/`preview`/`topic` (`ws/sidebar.answer_frame`). A replay is built from the model, so it never forces, which is what keeps an F5 on a
  phone from putting the sheet back over the question the reload was for.
- **`account.badge{count}` is pushed, never polled.** The only frame with no request behind it
  at all: it is offered after every `session.ready`, after `GET /project/account`, and on
  `emitter.refresh_account_badge()`, each time to every live session of the user. No
  `@cl.on_account_badge` hook means the frame never exists, and the client renders nothing
  rather than a zero it was not told.
- **`hb` / `hb.ack` are per connection**, never per session: the ack is recorded on
  `Connection.last_ack` and never reaches `_dispatch`.
- Unknown _fields_ are ignored (forward compatibility); an unknown _tag_, a wrong type or a
  missing required field is rejected. `MAX_FRAME_BYTES` is 8 MiB in both directions.

---

## 5. Persistence

`Persistence` (`persistence/config.py`) holds the advanced-alchemy `SQLAlchemyAsyncConfig`, an
optional blob `storage` client, and the five service classes. `Persistence.uow()` yields a
`UnitOfWork` — one `AsyncSession` plus `users`/`threads`/`steps`/`elements`/`feedbacks`. Passed
a session it borrows it (a handler's injected one, committed by the before-send handler);
standalone it opens, commits, and always returns the connection — rollback and close run
shielded so a cancelled task cannot bleed a pool connection. `isolated()` wraps DB work called
from inside the websocket's anyio task group, where a cancel scope re-delivers cancellation at
every await and asyncpg cannot survive it.

Route handlers name one service and get it injected against the request session
(`Persistence.dependencies()`). The before-send handler is `autocommit_include_redirects`:
the OAuth callback answers 302 and its user row must still commit.

**`SessionWriter`** (`persistence/writer.py`) is **one ordered writer per session**, not per
thread. A thread holds one session, but a successor can start on it while its predecessor's
writer is still draining (the window between `release`'s discard and its `aclose` — wider now
that `session.clear` schedules the release instead of awaiting it), so `WriterRegistry` keeps a
_set_ per thread and FIFO stays a per-writer promise. It queues
`SaveStep`, `PatchStep` (a metadata merge into a written step — the buttons), `DeleteStep`,
`SaveElement`, `DeleteElement`, `PatchThread`; the consumer takes up
to `BATCH_LIMIT = 256` ops per transaction and replays op-by-op if the batch fails.
`hold_until_interaction=True` keeps ops (and _un-started_ uploads) in an ordered held list;
`open_gate(prelude)` releases them behind the `PatchThread` that names and attributes the row.
A session that closes before its first interaction discards them — and has uploaded nothing.
`drain()` is a fence ("everything issued before I was called has landed"), not "the queue is
empty". `WriterRegistry` is keyed by **thread**, because readers are: `drain_thread` waits for
every writer on a thread.

**How a `cl.*` write reaches the DB.** `Message.send()` → `context.emitter.send_step(dict)`
(frame + transcript entry) and `persist.save_step(dict)` → `writer_of()` → `msgspec.convert` to
`StepRecord` → `writer.submit(SaveStep(...))` → batch → `uow.steps.save`. Elements go through
`Element._create` → `persist.save_element`, which hands the writer a _callable_ upload; the row
is written from whatever record the upload returns, and a failed upload writes no row.
`persist.open_thread` is the one seam between the two halves: it announces
`thread.first_interaction` on the wire, looks up the user row id, then opens the writer gate.
The name it writes is a guess -- the first message's words (never its files' names: "IMG_1234.jpg"
is not a subject), an ask's files, a first click's label -- and never empty: an empty name read as
"not opened" and let the next click reopen the thread under that button's label (`persist.UNTITLED`
instead). `cl.name_thread(name)` (`persist.name_thread`) is the application's word on it: the
subject it knows. It opens a thread not opened yet; an opened one gets its row patched, the write
awaited, then `thread.renamed`, which the client applies to its history row in place -- a second
`thread.first_interaction` would refetch the history and drop the pages already loaded. Inside
`cl.host.in_thread` with nobody there it writes the row only. A rename from the history
(`PUT /project/thread`) marks the row (`__user_named`, an engine key): the person's word wins, and
`name_thread` leaves the name alone from then on. `thread.first_interaction` carries `resume: true`
on a resume (`Session.resumed`): said, not read off the name, since a thread may be called "resume".
`persist.thread_state` is what gets stored as thread metadata (volatile keys such as
`transit_message` are excluded) and it always carries the panel under `__sidebar`.

**The element panel's writes.** A slot's elements are ordinary element rows with `forId NULL`
(`persist.save_element`, same FIFO as steps). The row id is the engine's, not the application's:
`elements.id` is the table's only key, so `set_slot` mints it from the thread and the id the
application chose (`ws/sidebar.row_id`) — stable across calls, so a refresh updates in place, and
a different row in every conversation, so a name like `"cards"` is not one row every user
overwrites. `persist=False` fills a slot with something not worth a row; the slot remembers that
(`SidebarSlot.persisted`), and that flag — never the id's spelling — is what decides whether
the record names the slot, whether a delete is issued for what leaves it, and whether
`PUT /project/element` writes a row for an element in it. A persisted element may not carry an
`object_key` of its own: deleting a panel row discards the blob its key names, and that would be
the application's file — a file the application owns goes in by `url=`. Every id a slot lets go
— displaced, closed, cleared, or closed by the user — passes `ws/sidebar.orphaned` (an element
another slot or a step still shows is left alone) and then gets **both** `element.remove` on
the wire and `DeleteElement` to the writer, via `ws/sidebar.release`. Every **structural**
change also submits an immediate `PatchThread(metadata={"__sidebar": …})` after those deletes.
The rows are not strictly ordered against it: an element with a blob — and a custom element's
props are one — is written only once its upload finishes, so the record can name a row that lands
a moment later, which `state_from_meta` tolerates by dropping an id with no row. What the writer
does guard is the other order: a `DeleteElement` issued while that upload is in flight dooms it
(`_Uploading`), so no row lands after the delete meant to undo it and the blob it uploaded is
discarded. Scalar moves (`hide`/`show`/`activate`, and the `sidebar.user` ops that mirror them)
write nothing: a click must not cost a database write, and a `visible` lost to a crash costs one
tap on the panel's handle. The key stays out of the application's reach through one set,
`persist.ENGINE_METADATA_KEYS`: `thread_state` writes those keys from the engine's own state and
never from `session.state`, `split_engine_metadata` takes them out of a stored thread before
`_resume` hands the rest to `session.state`, the hooks and the snapshot, and the share route
keeps them off a public thread. A delete from the browser (`DELETE /project/element`) goes the
other way through `Session.forget_element`: the row is gone, so the transcript and the panel
let go of their copies and the panel's new shape is written down — a reload and a cold resume
must not disagree about a card the user deleted.

**`users.account`.** One `jsonb` column, `NOT NULL DEFAULT '{}'`, added by revision 0004 —
what `@cl.account` stores. Not a key in `users.metadata`: `upsert_user` replaces that column
wholesale at every sign-in (`set_={"metadata": excluded.metadata}`), so anything the engine
kept there would be gone by the next login, and a reserved-key filter on top of that would be
a patch around the wrong storage. `UserService.get_account` / `set_account` are one statement
each; the write is an `INSERT ... ON CONFLICT (identifier) DO UPDATE SET account =
excluded.account`, so a user whose row no login has written yet gets one here — and `metadata`
is not in the conflict clause, for the same reason.

**Schema and migrations.** Schema `chainlit`, mapped to the deployed layout: lowercase tables,
quoted camelCase columns, native `uuid` keys, timestamps as ISO **text** with a trailing `Z`.
Migrations live in `persistence/migrations/versions/` (four revisions) and run via
`LITESTAR_APP=your_module:app litestar database upgrade` — the `database` command group exists
because `ChainlitPlugin` registers `Persistence.plugin()`.

---

## 6. Auth

`ChainlitAuth` (`security.py`) is `JWTCookieAuth[Identity, Token]` with two defaults filled in:
`retrieve_user_handler = identity_from_token` and `key = "access_token"`. `identity_from_token`
trusts the signed token and does no database lookup — `sub` is the identifier,
`display_name`/`metadata` ride in `extras`. `Identity` is what `connection.user` holds.
`authentication_middleware_class` is `WebSocketAwareJWTCookieMiddleware`: on HTTP it is the
stock `JWTCookieAuthenticationMiddleware`, and on a websocket it accepts the upgrade and then
closes it with 4401 rather than letting the exception middleware refuse it pre-accept, which
uvicorn is obliged to turn into an HTTP 403 the browser cannot read (see §4).

`chainlit_auth()` reads the deployment settings at call time: `CHAINLIT_AUTH_SECRET`,
`CHAINLIT_AUTH_COOKIE_NAME`, `CHAINLIT_AUTH_COOKIE_PATH`, `CHAINLIT_COOKIE_SAMESITE`
(`none` forces `secure`). `ChainlitPlugin(auth=...)` accepts an instance, `None` (no middleware
at all), or the default `Empty` — meaning "on exactly when a secret is in the environment".
Because it is middleware and not a dependency, it also populates the **websocket** scope; the
browser cannot set an `Authorization` header on an upgrade, so the cookie is the only carrier.

`AuthController` (`controllers/auth.py`) serves `/auth/config`, `POST /login` (password and
direct-grant), `POST /auth/jwt`, `POST /logout`, `GET /auth/oauth/{provider}` plus
`/register`, `/idp/{shortcut_id}` and `/callback`, and `GET /user`. `/idp/{shortcut_id}` is the
one route behind every "skip the broker's own form" button: a provider that brokers others
names the parameter it takes (`OAuthProvider.idp_hint_param`, Keycloak's `kc_idp_hint`), and
the deployment lists the aliases in `[[UI.idp_shortcuts]]` (`id`, `hint`, `label`, `icon_url*`).
The id is the path segment and the hint never leaves the server; an id the config does not
declare is a 404, so the URL cannot name an alias of its own. `POST /set-session-cookie` is
gone: it pinned a session id for load-balancer affinity, and the client has no id to pin — the
server mints it and names it only after the socket is open. A multi-worker deployment needs
affinity from the balancer.
Every route except `/user` carries `opt={"exclude_from_auth": True}` (`PUBLIC`) — an _opt key_,
not a handler parameter. On an excluded route the middleware never ran, so `request.user`
**raises**; those handlers read the scope through `controllers/caller.py` instead.
`assert_session_owner` answers 404, never 403, so a stranger holding a session id cannot learn
that it is live. Providers and token exchanges live in `oauth_providers.py`; state rides in a
3-minute `oauth_state` cookie. `POST /auth/header` and the Azure AD hybrid callback are not ported.
`POST /login` logs an exception out of the application's callback (`password_auth_callback`, or
the direct grant's provider and `oauth_callback`) on the `chainlit` logger with its traceback and
re-raises it: Litestar logs an unhandled exception only under `LoggingConfig(log_exceptions=
"always")` or in debug, and its default is `"debug"`, so the 500 used to leave nothing in a
production log. An `HTTPException` is an answer and passes unlogged. The OAuth redirect
callback already logged its own.

---

## 7. Testing map

`cd backend && uv run pytest`. Everything except `tests/persistence` runs with no services.

| Suite                 | What it pins                                                                                                                                                                                                                   |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `tests/ws/`           | `test_registry` (the thread key, the claim, the protection queries), `test_handshake` (arrive/restore), `test_outbound` (queue, backlog, close semantics), `test_connection` (the route itself, plus every live-uvicorn case). |
| `tests/socketspec/`   | The scenario table: behaviour stated transport-free, driven against real objects.                                                                                                                                              |
| `tests/protocol/`     | Round-trip, unions, patch semantics, package independence, and `test_coverage.py`.                                                                                                                                             |
| `tests/controllers/`  | `test_auth`, `test_project`, `test_files`, `test_account`, `test_account_actions` against the controllers.                                                                                                                     |
| `tests/app/`          | The plugin as assembled: `test_plugin`, `test_auth`, `test_public`, `test_spa`, `test_transit_store`. Uses a fixture `frontend_dir`, because `frontend/dist` is a build artefact.                                              |
| `tests/persistence/`  | Services, statements, migrations, writer, pagination, storage backends. **Needs PostgreSQL.**                                                                                                                                  |
| `tests/agent_server/` | The Agent Server capability: units, the renderer, the engine with app + socket + database against `fake_server.py`, and `test_live.py` against `langgraph dev` 0.20.4 (`live/`, its own uv project; needs `uv`).               |
| `tests/test_*.py`     | The `cl.*` API surface, config, CLI, callbacks, import hygiene, and `test_account_badge` (the fan-out through the real registry, and a badge hook that raises not taking the socket down).                                     |

**`tests/socketspec`** — `cases/*.py` groups scenarios by behaviour family (ask, handshake,
bystanders — now "other conversations" — transcript, orphans, parents, reload, resume_delete,
resync) and `cases/__init__.py`
unions them into `SCENARIOS`. To add a case: append a `Scenario(name, why, given=Given(...),
when=(Incoming(...),), expect=(Expect(tag, fields),), forbid=(...), then=lambda result: ...)`
to the matching family. `given` states facts about the conversation, never about a transport.
`test_vocabulary.py` refuses any tag that is not a real `ServerMsg`/`ClientMsg` branch and any
field name the branch does not put on the wire. `test_spec.py` runs the table against every
registered driver; a row in a driver's `KNOWN_BUGS` becomes a **strict** xfail, and a
`superseded` row is skipped with the reversal as its reason.

**`tests/persistence`** connects to `TEST_DATABASE_URL`, else to the database
`chainlit_pytest` at `postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/`; if nothing is
listening it exits with the `docker run` that would start one. The session fixture runs
`DROP SCHEMA chainlit CASCADE` and re-migrates; the per-test fixture `TRUNCATE`s every table
with `RESTART IDENTITY CASCADE`. **Never point this at a database an application uses** — that
mistake has already destroyed a consumer's dev data twice.

**`tests/protocol/test_coverage.py`** parses every socket.io event name out of the pinned legacy
vocabulary and requires each to be mapped to a tag or listed in `INTENTIONALLY_DROPPED` with a
reason. A tag cannot be lost silently.

**`tests/test_import_hygiene.py`** walks the package AST and fails on a direct import of
`fastapi`, `starlette`, `pydantic`, `pydantic_settings`, `dataclasses_json`, `lazify`, `syncer`,
`asyncer`, `socketio`, `literalai` — with a self-check that the walk actually sees the package.

**The live-uvicorn tests** (`-k live`, all parametrized over
`("websockets", "websockets-sansio")`) cover the takeover, the superseded probe, the reload
that keeps its question, the reload on a greeting that keeps its whole session, the second tab
that takes an idle thread over, the second tab that is shown the first's open question, and
`session.clear` giving the conversation up. They exist because Litestar's in-process test client
never awaits a closing handshake: the superseded handler always unwinds in the harmless order,
and the old in-memory takeover test was green against code that reaped live sessions on every
profile change. **Rule: any transport change needs at least one live-server test.**

---

## 8. Invariants and traps

- **No compatibility shims** for the pre-rebuild API — `BaseDataLayer`, `mount_chainlit`,
  `server_route`, `cl.run_sync`, socket.io. They were deleted, not preserved.
- **The raw `@websocket` handler is the only duplex option** in Litestar 2.24. Verified against
  installed source and live spikes; do not "adopt more Litestar" inside `chainlit/ws`.
- **`except*`, not `except`,** around an anyio task group: it wraps even a single child
  exception, so a plain `except WebSocketDisconnect` is unreachable and a closed tab is reported
  as a 500.
- **Websocket exceptions never reach `exception_handlers`.** Litestar reads `exc.code` off a
  `WebSocketException` and closes 4500 for anything else; a task (the writer) reaches no
  middleware at all, so `Outbound` closes the socket itself.
- **msgspec `omit_defaults`**: an absent field means its default. That is why records use
  `UNSET` for "not provided" and why `step.update` carries a `StepPatch` — `false` and "no
  opinion" are different instructions.
- **`Outbound.send` never blocks, awaits or raises.** It returns `False` when refused. A full
  backlog closes the connection (4429) rather than dropping a delta.
- **The writer task must not be bound to a `yield` dependency.** `Outbound` belongs to the
  session, the writer task to the socket; teardown-on-disconnect would throw the backlog away on
  every blip. The same shape trap applies to `WriterRegistry`: the shutdown drain must **not**
  go in `on_shutdown`, which unwinds _after_ the SQLAlchemy plugin disposes the engine.
- **`session.state` is application state, not a bus.** It is persisted into thread metadata and
  read back on resume. Handshake decisions travel on the typed `Arrival`, never as string keys
  in that dict.
- **Only `ApplicationRunner._bind` sets the context var.** A callback that finds no context was
  launched from the wrong place.
- **`on_arrival` may not send anything**; `on_ready` may not decide anything.
- **Only the current connection tears anything down** (`connection.current`).
- **The registry decides; the caller does.** Nothing in `ws/registry.py` tears a session down.
  `ApplicationRunner.release` is the one place that discards an entry and tears down what was in
  it, and it discards **first** so the thread is free in the same turn.
- **A teardown never runs inside a connection's task group.** `_serve`'s group cancels every
  child when one fails, and a cancelled `SessionWriter.aclose` loses the rows it was flushing.
  The reaper has always been a plain `asyncio` task; `session.clear` schedules one too
  (`release_soon`).
- **The chat ends once, in `release`.** `relinquish` returning `True` is the guard — the
  registry entry _is_ the fact "this conversation is still going", so no separate flag exists to
  fall out of step. `on_chat_end` is never driven by a socket closing.
- **One session per thread, enforced by the key.** `register` raises `ThreadHeld` rather than
  overwriting, and nothing may `await` between `claim` and the `register` that acts on it.
- **There is no fan-out.** Both protection queries are a single lookup by thread.
- **The server never branches on `device`.** `Session.device` and `hello.device` are carried for
  the funnel and nothing else: `?device=pc` pins that label against the viewport the layout
  actually uses, so a server that read it would cover a phone's feed with the panel sheet this
  rule exists to keep off it — and the same conversation would behave differently depending on
  what a hello claimed. Where the screen has to decide something, the server says what it wants
  and how badly (`sidebar.state` `visible` + `force`) and the browser weighs it against its own
  viewport.
