# Client architecture

The browser side of this fork: the publishable `@chainlit/react-client` library and
the `frontend` single-page app. socket.io is
gone; everything below speaks the msgspec-tagged JSON protocol described in
`backend/chainlit/protocol/README.md` over one native websocket.

Every claim here was read out of the source at the path named next to it.

## 1. Packages and build pipeline

`pnpm-workspace.yaml` lists two packages:

| Package                  | Path                 | Output                                 | Type-check     |
| ------------------------ | -------------------- | -------------------------------------- | -------------- |
| `@chainlit/react-client` | `libs/react-client/` | `dist/` via tsup (esm + cjs + `.d.ts`) | `tsc --noemit` |
| `@chainlit/app`          | `frontend/`          | `frontend/dist/` via Vite              | `tsc --noemit` |

A third package, the embeddable `@chainlit/copilot` widget, was removed on
14.09.2026: the fork's one consumer never embedded it, and it was the only package
whose `tsc` could not be made to pass.

`react-client` must be built before `frontend`, and it is: `frontend/package.json`
declares `"@chainlit/react-client": "workspace:^"`, so the root
`pnpm build` (`pnpm run --recursive build`) orders the packages topologically.
Never run `cd frontend && pnpm build` against a stale
`libs/react-client/dist` — the app imports the built package, not the sources.

`uv build` in `backend/` runs the hatchling hook in `backend/build.py`:
`pnpm install --frozen-lockfile`, `pnpm build` at the repo root, then
`frontend/dist` → `backend/chainlit/frontend/dist`. It is `exclude`d from the source
tree but listed
as an `artifact` in `backend/pyproject.toml`, which is how built assets reach the wheel
uncommitted. The hook returns early when `../package.json` is absent — a wheel built
from an sdist that already carries the assets.

### Tailwind and the custom-element safelist

`frontend/tailwind.config.js` scans only `./index.html` and `./src/**/*`. Custom
elements are not in that content set: `frontend/src/components/Elements/CustomElement`
fetches an app's `public/elements/*.jsx` and compiles it in the browser with
`react-runner`, against the stylesheet the frontend already shipped. A utility a
host element uses therefore exists only if the application source happens to use it
too — and would silently vanish the day that usage is deleted.

The `safelist` block fixes that. It is a contract with host apps, not decoration.
Five patterns: browser filter utilities; a layout/spacing/type group (`grid-cols-1..12`,
`col-span-*`, `gap-*`, margins and paddings, `space-x|y-*`, the width/height scale,
`min-w|max-w`, tracking, leading, font weights, text sizes, `rounded*`, `items|self-*`,
`justify-*`, `flex-*`, `shrink|grow`, `line-clamp-1..6`, `truncate`, `whitespace-*`,
`overflow-*`); the group a row with a thumbnail and a table of numbers needs on top of
that (the display utilities `hidden|block|inline-block|flex|inline-flex|grid`, the
position utilities with `top|right|bottom|left|inset-0|auto` and `z-0..50`, `divide-x|y`,
`object-cover|contain|…`, `tabular-nums`, `line-through`, `underline`, `align-*`); the
same layout vocabulary again under `sm:` and `md:`, deliberately a **subset** — every
pattern there ships three times, and a phone layout needs the things that reflow, not the
whole utility surface; and an opacity/semantic-colour group
(`opacity-0..100`, `border|text|bg-(primary|muted|accent|destructive)[-foreground][/opacity]`)
with `hover` and `disabled` variants. To extend it, add to the relevant regex, keeping
the guarantee in mind: anything a host element may use must be matched here, and
anything matched here ships in every build forever. Measured when the last three groups
were added: the built stylesheet went from 173 KB to 198 KB uncompressed, 28 KB gzipped.

`frontend/tests/safelist.spec.ts` is the guard: it runs Tailwind in-process over this
config with an **empty** content set, so the only thing that can produce a class is the
safelist itself, and asserts a sample of each group is in the output. A spec that grepped
`dist/` would depend on a build the test gate does not run.

### What a custom element may rely on

A mounted element keeps its React state. `CustomElement/` compiles the source
once per instance with `react-runner`'s `generateElement`, unwraps the result to
a component **type** (`compile.ts`) and renders that type inside the shared
`ErrorBoundary`; the scope the element closes over is one object built per
`element.id` and mutated in place afterwards. So a run starting or finishing, an
Ask opening or closing, an `element.update` from the server, and a parent that
hides and shows the element all leave it mounted. It is remounted by exactly two
things: a change of `element.id`, and a change of the source text.

The consequences for an element's author, benefits and costs together:

- `props` is **one object for the element's lifetime**, never replaced. Reading
  `props.foo` during render always sees the current value, and
  `updateElement(Object.assign(props, { … }))` still works.
- `updateElement` is what makes a change **survive**. It writes the element in
  two places at once (`PUT /project/element` → `controllers/project.update_element`):
  the row, which a cold resume reads, and the session's own copy of the element —
  the transcript entry it hangs off and any panel slot showing it — which is what a
  reload replays. A change kept only in `props` is gone on the next F5, and until
  the session copy existed a change written with `updateElement` came back stale
  anyway. The row is for **display**: an application that owns the fact the element
  is showing keeps it somewhere of its own, not in the element it drew it with.
- The `id` a panel element sees on the client is the **row id the engine minted**
  from the thread and the name passed to `set_slot`, not that name itself. An element
  that needs its name at runtime gets it through `props` (the consumer's `panelId`).
- `useState(props.foo)` is the standard React trap and now bites for real: an
  initialiser runs once, and since the element no longer remounts on every update
  the state will never catch up with the prop. Derive from `props` during render,
  or key off the value yourself.
- For the same reason `useEffect(…, [props])` fires **once and never again**, and
  a memoized child handed `props` directly never re-renders. The sync deep-copies
  the server's object, so nested values do get a new identity on each update:
  depend on `[props.items]`, not on `[props]`.
- The element file must export a **function**. `export default memo(Component)`
  renders nothing, and always has — `generateElement` accepts a function, an
  element or a string, and a `memo` object is none of those. A file that is a
  bare JSX expression is worse: react-runner wraps it into a default export, the
  values in it were evaluated once at compile time, and nothing can update it
  afterwards.
- The source is fetched once per element **name** per page (`source.ts`) and
  shared by every instance. A failed fetch is _not_ remembered (`get` rejects on
  any non-2xx, and a 401 mid-refresh must not pin the Alert), so the next mount
  of that name tries again. A _successful_ one is remembered for the life of the
  page: editing `public/elements/<name>.jsx` in a dev server needs a browser
  reload, because the backend's watcher only reloads on `.py`, `chainlit.md` and
  `config.toml` (`backend/chainlit/cli/__init__.py:96`).
- A throw inside an element's own render is contained: the boundary shows an
  Alert in place of that card and logs the throw, and the rest of the message
  list survives. It does not recover — the boundary is keyed on `element.id`, so
  a card that throws once is an Alert until the page is reloaded. HEAD latched in
  the same way, one level up: its `onRendered` wrote an error the fetch effect
  never cleared, replacing the whole card.

## 2. Transport

Two objects, in two files, with a clear split of duties.

**`libs/react-client/src/socket.ts` — `ChainlitSocket`** is one reconnecting
websocket.

- `websocketUrl(httpEndpoint)` derives `ws(s)://host/<root>/ws`; `WEBSOCKET_PATH` is
  `/ws`. Auth is cookie-only — nothing in the URL or the handshake frame — and a
  refusal of those cookies arrives as close **4401 on an accepted socket**: the auth
  middleware accepts the upgrade itself before it closes, because a refusal sent
  before the accept reaches the browser as an HTTP 403 whose status the WebSocket API
  never exposes. `opened: false` therefore means one thing now — nothing completed the
  upgrade (an unreachable server, or a proxy refusing it) — and that is exactly the
  case the backoff is right for.
- On `onopen` it arms the watchdog and writes `hello()` immediately, bypassing the
  buffer. The buffer is _not_ drained until `session.ready` (socket.io drained first
  and announced later, which is how buffered events used to reach a half-initialised
  session).
- Backoff: `BACKOFF_BASE_MS` 300 doubling to `BACKOFF_MAX_MS` 10 000, full jitter in
  the upper half of the window; `attempt` resets on `session.ready`.
- Heartbeat: `hb` is answered with `hb.ack` before the fan-out. _Any_ inbound frame
  re-arms the watchdog, whose window is `heartbeatIntervalMs × 2.5` floored at 10 s
  (20 s default until `session.ready` names one). On expiry the socket is `drop()`ped
  as if the network died, so the reconnect policy applies.
- `TERMINAL_CLOSE_CODES` = 4400, 4401, 4409, 4413. 4429 `BACKLOG_EXCEEDED` is
  deliberately _not_ terminal: the reconnect and its resume are the recovery. 4403
  `SESSION_FORBIDDEN` and 4404 `THREAD_FORBIDDEN` are gone from both sides — nothing
  can refuse a name the client chose, because the client names no session and a thread
  it may not have is answered with a fresh one. Names live in
  `libs/react-client/src/protocol/index.ts` (`CloseCode`), mirroring
  `chainlit.protocol.codec.CloseCode`.
- `LIVE_ONLY` = `hb.ack`, `session.clear`: never buffered. Everything else queues in
  `sendBuffer` and flushes in send order; `flush()` peeks-writes-shifts so a throwing
  write keeps the message at the head.

**`libs/react-client/src/transport.ts` — `ChatTransport`** is the single owner: one
socket and one `sendBuffer` per `ChainlitAPI`.

- `SessionDescriptor` = `{ threadId?, chatProfile? }`. Identity is the **thread**
  and nothing else (`sameSession`): the thread is the only name this side of the wire
  has for a conversation, and `hello` carries no session id at all. `chatProfile` rides
  along as _payload_ — the server names a profile on `session.ready` and
  `thread.resume`, and treating that as identity would tear the socket down to tell the
  server what it just said. Two descriptors with no thread compare equal, which is
  safe only because `clear()` `detach()`es first and `detach` forgets the descriptor;
  that is what makes two New Chats in a row two connections, and it is pinned as such.
- `attach(descriptor, payload)` is idempotent: re-attaching the same identity only
  refreshes the hello payload, unless the phase is `closed` (then it is the retry that
  revives a given-up connection after a re-login). It opens **synchronously** — there
  is nothing to await first. `POST /set-session-cookie` used to be awaited here to pin
  a multi-worker deployment to the worker that would own the session; with the id
  minted by the server there is nothing to pin with before the handshake, so the
  endpoint and `api.stickyCookie` are deleted and affinity is the balancer's problem.
- A `generation` counter is bumped by every `attach` and `detach` and captured by the
  socket built under it: a replaced socket still owns timers and a pending close, and
  the fence is what stops its `onStatus`/`onClose` publishing a phase over its
  successor.
- `detach()` bumps the generation, drops the socket, publishes `idle`. **The buffer is
  kept, but `send()` is `this.socket?.send(...)` — with no socket the message is
  silently dropped, not queued.**
- `TransportPhase`: `idle | connecting | ready | reconnecting | closed | superseded`.
  `superseded` is close 4409, sticky, `error: false`; `publish()` clears it unless the
  next state restates it, so any fresh attach resets it.
- `subscribe` / `getSnapshot` back `useSyncExternalStore` in `useChatData`.
  `onMessage(listener)` is an additive fan-out kept across socket rebuilds;
  `setSink(sink)` is a **single slot** — `step.stream.token` appends, so a handler
  table registered twice would double every streamed token. Frames reach the sink
  first, listeners second.
- `pageHasEstablishedConnection` is a module flag set on the first `session.ready`;
  `hello.pageLoad` is its negation. It tells the server "fresh page load, restore the
  transcript, elements, actions and any pending ask in full" versus "a reconnect of a
  page whose UI state is intact". There is no `resetPageConnectionFlag()`: it existed
  for an embedder that remounted an empty widget in a live page, and that embedder is
  gone.
- `installCypressHandle()` exposes `window.__chainlitSocket` (`connected`,
  `sendBuffer`, `connect`, `close`, `io.reconnection`, `io.engine.close`) only when
  `window.Cypress` is set. It exposes the connection and never the session id: the id
  is the server's handle on this user's live objects, and a page script holding it
  could act as them.
- `chatTransportFor(client)` is a registry keyed on `client.httpEndpoint`, not on
  object identity, so a host that builds its `ChainlitAPI` in a render body is not
  handed a second socket per render.

## 3. State (`libs/react-client/src/state.ts`)

`sessionDescriptorState` is one atom holding the whole descriptor, with
`chatProfileState` and `threadIdToResumeState` as read/write selectors over it. One
atom rather than two because navigation moves both together: as separate atoms every
change reached the connect effect on its own, and the intermediate combinations were
real states a socket got opened on.

**Nothing about a conversation is written down between page loads.** The descriptor's
only effect reads `sessionDescriptorSeed.threadId` — a function the host sets before
`RecoilRoot` mounts; `frontend/src/main.tsx` points it at `/thread/:id` in
`window.location` (`frontend/src/lib/threadAddress.ts`), so the URL is the only place
a request for a thread can come from, and it is answered synchronously, before
`ThreadAddressSync` compares it on mount. There is no `sessionIdStorage`, no
Navigation-Timing reload branch and no storage effect: the session id is minted by the
server, so there is nothing per-tab to persist and nothing a duplicated tab could copy
in order to claim a live session. A second tab on the same address is a **takeover**
the server decides on (close 4409 to the first), which is the owner's rule, not a
collision this side prevents.

`sessionIdState` is a plain atom, `string | undefined`, written by the `session.ready`
handler from `msg.sessionId` and reset by `clear()`. It is an answer, not a request:
nothing connects on it, and it is only the handle uploads, action calls, feedback and
custom-element writes address the session with over HTTP. Every one of those callers
has to tolerate `undefined` — before the first `session.ready`, and from the moment
`clear()` gives the session up. `uploadFile` throws, `ActionButton` and the two
feedback handlers return early; the composer was already gated on `connected`.

Other atoms: `messagesState`, `elementState`, `tasklistState`, `actionState`,
`askUserState`, `loadingState`, `acceptingState`, `elementSidebarState`, `firstUserInteraction`,
`composerState` and the artifacts atoms (`artifactsState.ts`, §4),
`protocolErrorState` (the single error channel, filtered by `ErrorCode`),
`currentThreadIdState` (the thread the session is actually _in_, as opposed to the one
it was opened to resume), `threadHistoryState`, `configState`, `authState`, `userState`.

Two rules hold this together. **The transport is not in an atom**
(`libs/react-client/src/context.ts`): it is a live object with a socket in it, and
putting it in the store is what made `close()` write an atom from inside an atom
updater. **No atom update inside a state updater** — a component that needs another
atom's value at a moment in time reads it _through_ a setter
(`setMessages(previous => { kept = previous; return previous; })` in
`ChatProfileSwitchListener.tsx` and `useOpenThread.ts`) or through `useRecoilCallback`

- `snapshot` (`pruneStaleAskActions`, `endAsk`).

## 4. Hooks

### `useChatSession`

Owns the exhaustive frame table. `ServerMsgHandlers` is a mapped type over
`ServerMsg['t']` (`libs/react-client/src/protocol/messages.ts`), so a new tag on the
wire is a compile error rather than silence at runtime. All 27 server tags:

| Tag                        | Effect on state                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `session.ready`            | writes `msg.sessionId` to `sessionIdState` **and to a ref first**; adopts `msg.chatProfile`; writes `msg.threadId` to `currentThreadIdState` — the server's answer to whatever the URL asked                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `error`                    | writes `protocolErrorState`, warns                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `hb`                       | nothing — the socket already answered `hb.ack`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `reload`                   | sends `session.clear` — the server's cue to tear the session down and give the thread up — then `location.reload()`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `step.upsert`              | `addMessage` with the profile stamp; restates `wait` explicitly                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `step.update`              | `updateMessageById` with a patch (absent field = no opinion)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `step.delete`              | `deleteMessageById`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `step.stream.start`        | as `step.upsert`; clears a stored `wait`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `step.stream.token`        | `updateMessageContentById` (appends)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `element.upsert`           | fills `url` from `getElementUrl` when only `chainlitKey` is set; tasklists to `tasklistState`, the rest to `elementState`, by id                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `element.remove`           | drops the id from both                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `action.add`               | upserts by id (a reconnect re-emit must not duplicate)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `action.remove`            | filters `actionState`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `ask.start`                | prunes a foreign ask's orphaned buttons, sets `askUserState` with a `reply` callback sending `ask.reply`, upserts the step, `loading = false`, `accepting = true`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `ask.end`                  | ends the ask **only if** it names the current ask's `stepId`; `timeout` also clears loading and opens the composer                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `task.indicator`           | `loading = running`, `accepting = accepting ?? true` — two booleans, because an application can declare a run background and then work is running _and_ it is the user's turn. The absent value is the permissive one, so an older server never locks the composer                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `thread.resume`            | rebuilds messages/elements/tasklists, adopts `metadata.chat_profile`, sets `currentThreadId` (all skipped for `viewer_read_only`). No redirect: a thread other than the one asked for is named in `session.ready`, and the address follows it                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `thread.first_interaction` | sets `firstUserInteraction`, `currentThreadId` and `threadResumedState` (from `resume`); `ThreadHistory` refetches the list on a new interaction unless it was a resume                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `thread.renamed`           | renames the row in `threadHistoryState` in place -- no refetch, so pages already loaded stay                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `thread.parent`            | no-op here; `ThreadReturnListener` subscribes                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `thread.open`              | no-op here; `ThreadReturnListener` subscribes                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `account.badge`            | writes `accountBadgeState` as given. Pushed, never polled: the server recomputes on every occasion that can change the count, so there is nothing here to decrement and nothing to zero on a visit                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `session.handoff`          | no-op here; `ChatProfileSwitchListener` owns it (it carries `nextThreadId`, not a session id)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `sidebar.state`            | writes `elementSidebarState` **whole**: the panel is state the server owns, and this frame is its projection. Slots name their elements by id, resolved against `elementState` (the `element.upsert`s precede it on the one FIFO queue; a missing id is a server bug — skipped with a `console.warn`). `rev` is stored and quoted back in every `sidebar.user`. One branch on the screen lives here: a frame that **raises** the panel (`visible: true` where the atom had it false) on a viewport narrower than `MOBILE_BREAKPOINT` is applied hidden — slots and active tab in full — and answered with `sidebar.user decline` (dropped by the server once the panel has moved on, so it cannot shut a forced raise behind it), so the sheet does not bury the feed, which is where everything that wants an answer lives. The transition and not the level, so a frame restating `visible: true` while the panel is open does not slam it shut under the user's thumb; a page load starts from the atom's `visible: false`, so the reload case is this same rule. `force: true` is the only exemption: the application's `Sidebar.show()` / `set_slot(activate="force")`, and the server's answer to the person's own `show`/`preview`/`topic` (a tap on an artifact's title is `activate` + `show`) — a raise they asked for is never kept off the screen. Judged by the **viewport**, never by the `device` the hello carried, which `?device=pc` can pin against the layout |
| `composer.state`           | writes `composerState` **whole** from this frame alone (`composerFromFrame`): an absent field is the configured default, so spreading the previous value would keep a hint the server has just taken away                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `artifacts.state`          | writes `artifactsState` **whole** (`artifactsFromFrame`), notes whose frames these are (`artifactsSessionState`), and answers a pending focus request on a session's first frame (`resolveArtifactFocus`) — see _Topics and artifacts_ below                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `toast`                    | sonner, by `type`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |

The eight client tags are `hello`, `hb.ack`, `session.clear`, `stop`, `message.send`,
`ask.reply`, `sidebar.user` and `artifacts.user`.

**The element panel** (`useElementSidebar`, `components/ElementSideView.tsx`). The atom
is `{slots, active, visible}` and never `undefined`: hiding the panel is not closing it,
and closing one tab is not closing the rest. `dispatch(op)` applies the operation
locally — always, so the UI answers the click on the same frame — and sends
`sidebar.user` quoting the `rev` it was last shown; the server answers structural
operations and refusals with the whole state, which overwrites the guess, and says
nothing to `hide`/`show`/`activate` so a fast hide-then-show does not draw the middle
— **while the `rev` still matches**, and does not move `rev` for them either. A scalar made against a state a frame in flight
has already replaced is answered too, because nothing else ever would, and the answer
lands after that frame. The `rev` is the server's number: a local dispatch never moves
it. `dispatch(op, {local: true})` skips the
send, which is what `ReadOnlyThread` uses: its elements come from the REST record of a
thread the live session has never been in, so the server would refuse the preview and
the refusal would wipe it. The view is Radix `Tabs` with **every** `TabsContent`
`forceMount`ed and `hidden` when inactive — a conditional render would remount a custom
element on every tab switch, which is what the retired `key` field was really about.
The tab strip appears whenever there is more than one slot, on both layouts and
whatever the active slot is (`canvas` gives up the header of a _single-slot_ panel; the
handle is its way out); the "×" that closes a slot is a sibling of its `TabsTrigger`, never
a child, and a single slot carries its own beside the title — distinct from the handle and
the sheet's close, which hide.

**The back button** in the strip's line goes to the previous _tab_, like a browser's:
`useSidebarHistory` keeps the last three tabs that were on screen
(`elementSidebarHistoryState`, client-only, per session, gone with a reload). The record
is folded from the panel as drawn (`noteVisited`), so clicks, topics and server frames all
count, a switch inside a hidden panel does not, and a closed tab drops out. Going back is
an ordinary `activate` that takes a step off the trail. It is disabled with nowhere to go,
absent for a single slot, and not drawn on a phone.

On a phone **an ask whose message is anchored to the top closes the sheet**
(`open={!askClaimsScreen}`: `askUser` is set and the message with its `spec.stepId`
carries `metadata.anchor === "top"`); any other ask leaves the sheet alone. The close is a
prop change, which Radix never reports through `onOpenChange`, so no `hide` is sent and
the sheet returns on the same tab when the ask ends — at the price of element-local state
inside it, since a closed dialog unmounts its content. The desktop panel is untouched.

**The handle** (`components/SidebarHandle.tsx`) opens and closes the panel: a tab on the
right edge of the feed, half-transparent at rest, there whether the panel is empty or not.
On a phone it only opens; the open sheet has its own "×". It replaced the composer's
chevron, which was always there and never said that something had landed behind it. **Only
the live chat opens the panel with it** (`chat/index.tsx`): a `show` from anywhere else
would open the live session's panel over someone else's conversation. `ReadOnlyThread` and
the element page mount it `closeOnly` — a page that can stand beside the panel must mount
the handle, nothing else on a desktop puts the panel away.
On a desktop it sits a third of the way down the feed; on a phone it rides on top of the
composer, so a grown textarea pushes it up. The signal is `elementSidebarNewsState`,
decided frame by frame in the `sidebar.state` handler by `noteSidebarNews`: the **first
frame of a session is a baseline** (the handshake's restatement of the panel — a reload,
a resumed thread, a handoff); what a start or resume hook puts there afterwards is news
like anything else. A later frame that leaves the panel hidden is news if any slot is new
or holds different contents (the tab dots' content signature, so a reconnect's replay
stays quiet; a slot that only went away is not news), and a raise the phone rule kept off
the screen is news even with nothing changed. The panel coming on screen clears it —
through a frame or `dispatch` — and so does `clear()`. The handle flashes three times
(`animate-handle-flash`, restarted per change by `key={pulse}`, none under
`prefers-reduced-motion`), then stays lit with a dot until the panel is opened,
and says the changed tab's title through an `aria-live`
region that stays mounted while the panel is open.

**Topics and artifacts** (`artifactsState.ts`, `useArtifacts.ts`,
`components/artifacts/*`; the server half is `cl.Artifacts` in `backend.md`). Four
atoms. `artifactsState` is the thread's tree — topics, artifacts, the active address
`{topic, aid?}`, the limit counters and the server's `rev` — written whole from each
`artifacts.state` and never `undefined` (`EMPTY_ARTIFACTS`); the converter is shared with
`parseArtifactsMeta`, which reads another thread's record (`metadata.__artifacts`, cut
down to the tree by `list_threads`), so a node looks the same live and in the history.
`artifactNodeState(aid)` is a selector family, one subscription per feed card.
`artifactsSessionState` is the session whose frames the atom holds — a frame from any other
session is that session's first. `artifactFocusRequestState` is a tap on a topic in another
thread's tree waiting for that thread's session (below). `panelTopicTitleState` is the
title of the topic whose tab the panel holds (`__topic:T1`), or `null` — the composer's
placeholder asks about it (`artifacts.topic.placeholder`).

There is **no address chip** (owner's decision 23.12): the address is the thread's inner
state, a hint to the application's agent of what the person is looking at, carried on
`message.send`. Nothing on screen shows it, and the user cannot clear it.

- **`useArtifacts()`** → `{state, address, tree, select(topic, aid?), open(aid)}`.
  A thin client like the panel's: the operation is applied locally
  (`applyArtifactsOp`, pure — a choice the tree cannot back changes nothing) and sent as
  `artifacts.user` quoting the `rev` read from the snapshot; the server is silent on a
  matching `rev` and answers anything else with a full frame. The local guess never moves
  `rev`. The **panel half is the client's**, not the server's (`followInPanel`): `select`
  with an `aid` activates the node's slot without raising the panel — on a phone the
  sheet would bury the conversation the choice was for — and `open` activates and
  raises; `select` of a **topic alone** opens the topic's tab (`sidebar.user` op `topic`,
  structural, answered with `sidebar.state`) — drawn by the client from the tree,
  read-only, one at a time, never persisted. All write `elementSidebarState` with `applySidebarOp` and send the same
  `sidebar.user` frames `useElementSidebar().dispatch` would; the server never answers
  `artifacts.user` with `sidebar.state`. A slot the panel does not hold is left alone: the
  server calls the application's `on_artifact_select`, which refills it. The tap and the
  focus request both go through `performArtifactsOp`, so they cannot drift apart.
- **`useArtifactNode(aid)`** → the node a feed card draws (`Step.artifact`), `undefined`
  until a frame names it. A card update is a new `artifacts.state` and nothing else — no
  `element.*` frames, no element rows.
- **The address in `message.send`.** `sendMessage` reads `artifactsState.active` from the
  snapshot at the press of Enter — the address held _now_, not the last render's — and sends it
  as the typed `address` field (`messageAddress`); the server checks it against its model.
- **`clear()`** empties the tree (`EMPTY_ARTIFACTS`) and forgets `artifactsSessionState`,
  so the successor's first frame is known as its first. It does **not** touch the focus
  request.

**The tree under a history row** (`components/artifacts/ThreadArtifactTree.tsx`) is three
levels and no more: chat → topic → artifacts. A topic's artifacts are one flat list in
tree order; a node made from another (the shortlist `A1.1` from the search `A1`) stands on
the same level with a grey `artifacts.tree.from` («из A1»), the parent taken from the walk.
There is no «N тем» fold: the chevron (`ThreadTreeToggle`, `data-tree-toggle`) sits on the
chat row in `ThreadList`, which owns the expanded set — the session's thread starts open,
the others folded, and a chat without topics has no chevron. The searches counter is one
line at the bottom of the session's tree. A phone shows the same three levels: flat is what
lets «A1.2 Проверка продавца» read whole at 380 px.

**The tree's rows.** Only a topic is pressable: in the session's thread it opens the
topic's tab and moves the address quietly; an artifact's row is information — no button,
no hover, no pointer, no active mark (`ui_affordance_rules`).

**Opening another thread on a topic** (`useArtifactFocusRequest`). A tap on a topic in
the tree under a non-current history row (`ThreadArtifactTree`) sets
`{threadId, topic}`, navigates to `/thread/<id>` and, on a phone, closes the
history sheet. `ThreadAddressSync` then `clear()`s into a new session; the request is the
one atom meant to cross that switch. It is answered in the `artifacts.state` handler, not
by a listening component — the row that made the tap is unmounted with the sheet before
the frame comes, and only the handler knows a frame is the session's _first_
(`artifactsSessionState !== sessionIdRef.current`). The session's thread is a second ref,
`threadIdRef`, written in `session.ready` beside `sessionIdRef` — the server's answer, so
a refused resume (which comes back as another thread) is seen as one.
`resolveArtifactFocus(request, thread, first, frame)`: a frame that is not a first one —
the tail of the session the tap was made in — keeps the request untouched; a first frame
from another thread drops it, so it cannot fire the next time that thread is opened by
hand; in the right thread the topic is looked up **in the frame** and chosen — which opens
its tab, as a tap in place would — and a topic that is gone drops the request silently.
The operation is applied to the frame's state, so it quotes the frame's `rev` (not the
empty atom's 0).

`sink.onClose` has one branch: **close 4401 clears `userState`**, which is the answer
`useApi` already gives an HTTP 401 (`api.ts:63-67`). The socket learns the same thing
over its own wire, and `useAuth`'s `isAuthenticated: !!user` turns it into the
redirect — `AppWrapper` sends the tab to `/login`, and `App.tsx`'s attach effect, gated
on the same flag, stops re-attaching. Without it a cookie that expired under an open
page left the tab on "reconnecting" forever: 4401 is terminal, so the socket stopped,
but nothing told the app, and the next run of the attach effect would have re-attached
the closed transport and earned another 4401. The setter comes from
`useSetRecoilState(userState)` rather than `useAuthState()` — the same write, without
subscribing all ten callers of the hook to `userState` and `authState`. A 1006 leaves
the user alone: that is a blip the transport heals. (The branch that used to live here
reset the session id on a terminal 4403; neither half survives — the client names no
session, so there is nothing to refuse, and 4403 is not a close code any more.)

The session id reaches the element handlers through a **ref written inside the
`session.ready` handler**, not through the render-captured value. `element.upsert`
mints `?session_id=…` and can follow `session.ready` in the same tick; a handler table
rebuilt on the next render would still hold the previous session's id — or none at all
on the first connection. `session.ready` is the first frame of every socket, so the
ref is never stale and nothing has to clear it. `ThreadReturnListener` does the same
for `thread.parent`, which it scopes to the session id.

`attach(target, { userEnv })` installs the sink and calls `transport.attach`, composing
the hello payload as: `threadId: currentThreadId || target.threadId` (a session that
has moved on offers the thread it is _in_, not the one it was opened to resume),
`chatProfile: target.chatProfile`, `userEnv`.

### The rest

- **`useChatInteract`** — `clear(next)` sends `session.clear` (which now means "tear
  the session down and give the thread up", not "cancel its work"), `detach()`es
  immediately — so late frames cannot land in a wiped chat, and so the next `attach`
  has no descriptor to compare against — then mints the successor in **one** write:
  `chatProfile: next.chatProfile ?? old.chatProfile`, `threadId: next.threadId`; and
  wipes the session id, messages, elements, tasklists, actions, the element panel, the
  composer, the artifacts tree (and the pulse's session), ask, first interaction, protocol
  error and current thread id — but not `artifactFocusRequestState`, which exists to
  cross exactly this switch. `sendMessage` stamps id/`createdAt`, adds the
  step locally and sends `message.send`. `replyMessage` is a no-op while
  `askUser.awaitingReply`. `stopTask` clears streaming flags and sends `stop`.
- **`useChatData`** — atoms plus `useSyncExternalStore(transport.subscribe,
transport.getSnapshot)`. `disabled` covers not-connected, **not `accepting`**, file/action/element
  asks and `awaitingReply` — `loading` on its own no longer locks anything, because a
  background run is loading and open at once; `superseded` is returned separately from `error`.
- **`useChatMessages`** — `messages`, `firstInteraction`, `threadId`
  (= `currentThreadIdState`).
- **`useConfig`** — SWR on `/project/settings?language=…&chat_profile=…`. The key
  includes the profile, and the config on screen is **not** blanked while the new one
  loads; blanking used to unmount everything gated on it, the thread page's resume
  included, which then remounted and resumed the thread a second time on a second
  session.

## 5. Frontend app flow

`frontend/src/main.tsx` wraps everything in `ChainlitContext.Provider` + `RecoilRoot`.

`App.tsx` holds the entire connection policy. `chatProfileOk` is true when the config
has loaded and either declares no profiles or one is chosen — the server reads the
profile out of `hello` and a session is born with it, so the first handshake must not
go out early. One effect: `if (isAuthenticated && isReady && chatProfileOk)
attach(descriptor, { userEnv })`. Because attach is idempotent, it states an intent
rather than performing a transition; there is no debounce and no guard. A second
effect toasts once on `superseded`; a third picks the default profile.

`router.tsx` routes `/`, `/env`, `/thread/:id?`, `/element/:id`, `/login`,
`/login/callback`, `/share/:id`, `/account`, `*` → `/`. `/account` is the chat home:
its element is `<Home />`, and the account is a dialog over it.

**The header's wordmark.** `ui.header_wordmark` draws `ui.name` as bold text at the left
of `components/header/index.tsx`, after the `SidebarTrigger` and before the button that
starts a chat: it is the name of the place, not one of the things to do in it. Set in the
header's own type rather than fetched as a picture — a deployment with a logo file already
has `<Logo>`, and one without must not be told to draw a PNG to put its name on the
screen. Deliberately **not** in `HEADER_ITEMS`: that list is what `hasOverflow` counts, and
a wordmark has no menu row to fold into, so counting it would conjure an overflow button
with an empty menu behind it. It still answers to `staysInHeader`, which is how a narrow
screen is given the choice between the name and the three buttons it has room for — and
since `DEFAULT_MOBILE_HEADER` does not list `"wordmark"`, a phone shows it only where the
config asked. `frontend/tests/mobileScreen.spec.tsx` covers both halves, including the one
that is easy to break: a phone header with the wordmark on and unnamed grows no overflow
button for it.

**The row under a message.** `Messages/Message/Buttons/` draws the copy button, the
feedback pair, the debug link and whatever `cl.Action`s name that message. The actions
themselves are `Buttons/Actions/index.tsx`, which is the only thing there that knows a
chip from a command: chips (`variant="chip"`) go in a line of their own **above** the
commands — they are questions the user may tap about the answer just read, a question
does not belong in a row of offers, and a command leaves the answer while a chip
refines it. On a wide screen the chips wrap; on a phone they are one strip that scrolls
sideways — `.chip-strip` in `frontend/src/index.css` (`@layer utilities`: nowrap,
`overflow-x: auto`, no scrollbar, the right edge faded by a `mask-image`, children that do
not shrink), the same class the account dialog's section chips use — because six wrapped
chips were three lines of screen spent before the first command. The rule is pinned
against the stylesheet itself in `actionVariants.spec.tsx`: jsdom applies no CSS, and a
class that exists only in a `className` draws nothing. The commands
are a wrapping row on a wide screen and a two-column grid on a phone.
A column of four turned the offer after an answer into a scroll, which is the moment the
measured 24–45% of people act on.

`Action.variant` is `default | primary | secondary | chip`, and it is a _weight_: the
application says how loudly a button asks to be pressed and `ActionButton.tsx` maps that
onto the theme's own `Button` variants (`ghost`, `default`, `outline`, and `outline` plus
a `rounded-full` pill). No application ever names a colour, so a dark theme stays the
client's business. One trap is worth knowing before editing that map: `cn` is
tailwind-merge and the class list the button is handed beats the one its variant built,
so the `text-muted-foreground` the quiet variants carry must not be applied to `primary`
— it would overwrite the `text-primary-foreground` that makes the accented button
readable. `frontend/tests/actionVariants.spec.tsx` pins both the mapping and the layout.

**The welcome screen** (`components/chat/WelcomeScreen.tsx`) is four tiers on an empty
chat: the profile's logo and `markdown_description`, the composer, the profile's
`composer_hint`, and the starters. The hint is markdown in the watermark's register —
small, muted, one paragraph — and it belongs to the profile, not to the app: a profile
that set none draws nothing, and no profile ever borrows another's. The description is
markdown too, and set for two blocks: the heading keeps the size markdown gives it and
loses its top margin, every paragraph after it is a subtitle — small, muted, centred.

The first tier is optional. `ui.welcome_avatar` (default on, and `undefined` reads as on —
a client talking to a server that predates the switch must not go bare) drops the picture
alone: the profile's icon where it has one, the `<Logo>` where it has not, and nothing in
its place rather than an empty box, because the gap the flex column would keep around one
is the whole point. The description stays either way — it carries the heading the screen
opens with, and an app that says who is talking in words does not need the face above
repeating it. The picture and the words are two independent questions now: everything
used to live inside `if (currentChatProfile?.icon)`, so a profile that wrote a
description and named no icon had it dropped on the floor — already wrong, and about to
become an `icon` an app was forced to set and forbidden to show. The composer
(`chat/MessageComposer`) has **one arrangement**, the pill — textarea, attach, parent
thread and send on one line — on every width, under the welcome screen and
in the chat's footer alike. The card with a toolbar row under the textarea, once the
desktop default, is gone with its `layout` prop: both callers had come to ask for the pill
(the row took ~136px from the conversation for three buttons the pill carries beside the
text, and on an empty screen it read as a form to fill in), and a prop kept for a caller
that wants the card back was a promise to nobody. The draft's re-inject runs on mount
only — the route moving from `/` to `/thread/<id>` is the one remount left.

It is centred by `my-auto` and not by `justify-center`, and compensates for nothing: a
flex parent that centres an item taller than itself overflows it at both ends, and the
half above the scroll container's top edge cannot be scrolled back to. That, plus a
`-mt-[60px]` standing in for the header, is how the profile's avatar came to be cut off
at the top while the last section sat under the bottom edge. Auto margins collapse once
the content is the taller of the two, so a screen that does not fit simply scrolls.

**Starters are sections, not a filter.** `Starters.tsx` used to draw the categories as
pills and reveal one category's starters when a pill was pressed; a list of offers the
user has to click through to read is a list they do not read. Every category is now a
section of its own, top to bottom in the order the server sent them, and nothing on the
screen chooses between them. The device filter (`matchesDevice`) still reaches inside
each one, and a category it empties is dropped rather than offered onto nothing. A flat
`starters` list with no categories is unchanged.

`StarterCategory.tsx` draws one section — heading (`label`), `description` set against it
on the same line, and the starters in the density `layout` names. The section opens with
a `border-t`: the tiers are of different densities on purpose, and without a rule between
them a row of tiles reads as the tail of the section above. The description is upper
case, spaced and monospaced, so a line written to qualify a heading reads as an aside to
it; on a phone it is `max-sm:hidden`, where the summary has room for the fold affordance
and nothing else. `collapsible` wraps it
in native `<details>/<summary>` («‹label› · N ▸» on a phone, the count `sm:hidden`
because a section that arrives open has nothing folded away to count): the Radix
wrappers were cleaned out on 15.09 and a section that folds is exactly
what the element is for, keyboard, screen reader and find-in-page included, for no
dependency at all. It opens on a desktop and is folded on a phone, decided by
`useDeviceKey()` and not `useIsMobile()` — the latter reports `false` until its effect
lands, which on a phone is a section painted open and snapped shut a frame later. An
unrecognised `layout` falls back to `tiles`: a newer backend naming a density this build
has not heard of must still draw the offers.

`Starter.tsx` is **one** component with a `cva` over `layout` and `highlight`, the way
`sidebarMenuButtonVariants` is built. `tiles` is an outlined box of two lines — label,
then `caption` in the quiet monospaced register the captions share — laid out by
`StarterCategory` in a `grid-cols-2` at every width, because a wrapping flex line sized
every tile to its own label and two offers of equal standing came out one wide and one
narrow. A highlighted tile takes the accent on its border and its label and nothing
else: filled and full-width, which is what it used to be, it stopped being one of two
offers and became an advertisement with the section's grid thrown away. `plates` is a
card — label, `description`, `caption` in the bottom corner, `highlight` on the accent
colour; `rows` is a line of three columns — the name (never shrinks), the errand
(`flex-1`, the only part that gives ground) and the price (never wraps, right). The
overrides against `buttonVariants` are load-bearing: its
base carries `whitespace-nowrap` and its default size an `h-10`, both of which clip a
plate as soon as its description wraps. No width class in the `tiles` base, deliberately:
a grid cell stretches the button on its own, and the flat category-less list still wants
the old `w-fit`.

A press is answered by the first of three things the starter names: `href` →
`navigate(href)` and **nothing else** (the page it opens — the account — is a dialog over
a chat that goes on living behind it, so a teardown here would blank the conversation);
`profile` → the door, unchanged; otherwise `message` is sent. Two different facts wear the
disabled attribute: `loading || !connected` is the engine saying "not now",
`starter.disabled` is the application saying "not this one" — which is also announced with
`aria-disabled`, the only one of the two a screen-reader user is meant to hear about. A
withdrawn offer stays on screen, dimmed: one removed silently is indistinguishable from
one that was never made.

**An unlisted profile is a door, not a room.** `ChatProfile.listed: false` is reachable
through a starter's `profile=`, a server hand-off and a resumed thread, and is offered
nowhere. `pickDefaultProfile` (`hooks/use-mobile.tsx`) skips it — even when it carries
`default`, which the backend documents as a configuration error and the client resolves in
favour of `listed`. `ChatProfiles.tsx` keeps **two** lists for the same reason:
`offeredProfiles` (listed and matching the device) decides whether there is a selector at
all, and `visibleProfiles` is that plus the profile the user is currently in, so the
trigger still names a door they walked through. Counting the second would conjure a
two-item selector out of one entry point plus wherever a starter had just taken them.

**The account dialog.** `components/AccountDialog` is mounted in `pages/Page.tsx`
beside the other route-independent pieces and is open exactly when
`useLocation().pathname === '/account'` — so the chat behind the blurred overlay
(`DialogOverlay` carries `backdrop-blur-sm`, which every dialog in the app now does) is
the live session, not a picture of one. Nothing else opens it; the user-menu row still
navigates to `/account`, and a shared `/account?tab=watch` works as it did. Closing —
the ×, Esc, a click on the overlay, all one Radix callback — is `navigate(-1)`, or
`navigate('/', { replace: true })` when `useLocation().key === 'default'`, react-router's
own marker for an entry it did not create: a direct open has nothing behind it. Because
the fetch lives in a child that mounts only on `/account`, it never runs on another
route — `GET /project/account` is the occasion on which the application marks things
seen, so a hook on every page would blank the badge for a user who never opened the
account.

It gets back four things: the JSON Schema `msgspec.json.schema` emitted for the
`msgspec.Struct` the application registered with `@cl.account`, the current values, a
`readonly` flag and an optional message. A 404 is a configuration fact rather than a
breakage — the application declared no account page — so it renders as an info notice
and not as an error. The dialog itself knows nothing about the fields: it hands schema
and values to `components/SchemaForm`, which resolves the schema into controls (a
top-level nested Struct becomes a section, a deeper one a fieldset; `boolean` a switch, an `enum` a
select, a number an input or — with `x-widget: slider` — a range, `date`/`date-time` the
native pickers, `list[str]` a tag input, `list[Literal]` a checkbox list) and reads the
`x-` extensions this fork puts in `Meta(extra_json_schema=…)`: `x-widget` picks the
control (`slider`, `textarea`, `password`, `radio`, `markdown`, `link`, and on a
`list[Struct]` the `cards` grid, whose items read `image`, `title` and `input` — the one
string a card lets the user edit, next to its switch — and `badge`, a string or enum drawn
as a pill beside the title, its words from `x-enum-labels` and its colour from `x-tones`
(`success`/`warning`/`danger`/`muted`, the default; an empty value draws no pill); `quota` on a
`readOnly` `list[Struct]` draws one bar per element (`SchemaForm/Quota.tsx` over `ui/progress`)
from fixed keys — `label`, `left`, `total`, `text`, `note`, `badge` — the count
`account.quota.of` («23 из 30») and a bar of `left/total` when both numbers are there and
`total > 0`, otherwise the row is muted and shows `text` («2 в месяц», «не входит»); `badge`
is a chip after the label («скоро»), `note` a line under the bar, and `left <= 0` turns the
count and the note to `text-warning`; the field's title is a caption over the bars; a `markdown` read-out takes `x-appearance: lead|muted|boxed` — a price, a line of state, fine print in a dashed box — set on the `prose` root itself, since only a utility on that element outranks it; `hidden` resolves to
a kind of its own that neither `Field` nor a card draws and search does not find — the
value rides in the form's values and goes back with every save, and a hidden Struct at the
top is not made a section) and
`x-enum-labels` names the options. A control the resolver does not recognise renders
read-only rather than disappearing — the form has to keep submitting a field it cannot
draw. Saving `PUT`s two objects — `{values, base}`, the form and the page it was filled
from — and re-renders from the response, which is what the engine stored. Both halves,
because the engine stores the difference between them rather than the document: the
account row has a second writer (the application, from a background arrival), and a save
of the whole document dropped whatever landed while the page was open. `base` is the
`values` the form last `reset` from, held in a ref for that reason — sending a fresher
page would read as "the user deleted everything that arrived since" — and a save without
one is refused with `428`. a rejection carries the server's `detail`, and the msgspec path
in it (`at $.calculation.margin`) is the only field addressing the form has. That save
goes out through a copy of the context client with `onError` cleared, the way `useApi`
silences it for reads, so one failure raises one toast.

The answer is adopted **from the save's own promise**: `onSubmit` resolves with the
stored `values`, and `SchemaForm` does `base = answer; reset(answer)` right after the
`await`. It used to wait for the answer to arrive as a new `values` prop, marking "the
next page is the answer" in a ref — but `mutate(page, false)` with a page deep-equal to
the cache hands back SWR's memoised snapshot and re-renders nothing, so a Save on a clean
form left the mark set, and the next section change reset over the draft typed after it.

**The layout is the dialog's, the form is a provider.** `SchemaForm` draws no strip of
its own any more: it owns the resolved schema, react-hook-form, submit, reset and the
action wiring, and publishes them through RHF's `FormProvider` plus `useSchemaForm()`.
`components/AccountDialog/Layout.tsx` composes the rest inside that `<form>` — a left
column (search box, the signed-in user, one row per section with the lucide icon its
`x-icon` names, or `settings-2`; a section field's `x-group` — which the engine requires —
puts a caption over it wherever the group differs from the row above, declaration order is
kept, and the phone's chip strip ignores groups; a top-level hidden leaf is in no section and
rides in the values), and a right column (the section's title and description, its
`x-actions` buttons, the fields under them, Save/Reset at the foot — replaced by the
`account.readonly` notice where the engine will not store). A non-empty query swaps the
section body for `SchemaMatches`, the matches across every section, bound to the same
form; picking a section clears it. Under `useIsMobile` the column becomes a strip above
the content: the search box and the sections as scrolling chips, and the dialog takes
the whole screen (the chips are a `.chip-strip`, like an answer's). Save/Reset is also
replaced, per section, by `account.nothingToSave` when the section on screen has nothing
the user can change and **the form holds no draft** (`useSchemaForm().isDirty`, react-hook-form's
own flag; the form keeps a draft across sections, it is saved from any of them, and the
line over it would send the user away from unsaved work) — `hasEditable` over the
resolved fields: `readOnly`, `hidden`, `markdown`, `link` and `unsupported` do not count,
a `cards` list counts only for a switch or an `x-widget: input` string its elements
declare — because a feed of
read-outs under a Save button promises an edit that does not exist; it is decided from
the schema, not the values, so it does not come and go with the data, and it is not
applied while a search shows matches from every section. Two details are bugs, not taste: every menu row and chip is
`type="button"` and the search box swallows Enter, because both sit inside the form the
account is saved with and the default there is submit.

**Actions on that page.** `x-actions` puts buttons on a card or in a section header; a
`variant` of `primary` or `ghost` picks the button's weight (absent is the outlined one), and
`{field}` in a `label` is filled from the card by `fillLabel` — an empty or missing value is
removed together with the separator before it (`"Оплатить · {due_label}"` reads `"Оплатить"`),
and the result is a text child, never markup. `x-actions-field` on the card array names the
element field listing the actions that card offers: only those are drawn, in `x-actions` order,
and a card whose field is not a list offers none. A
press reaches the dialog as `(name, path, item)` — the dotted address of the element,
list index included, and the value the form is holding for it; a header button passes
the section name and a `null` item. The dialog `POST`s
`/project/account/actions/<name>` with `{path, item}` through the same silenced client
and applies one of four outcomes, tagged on `t`: `toast` says something, `page` carries
the whole page rebuilt (`mutate(page, false)` — the hook already answered with what it
stored, so a revalidation would only ask the server to repeat itself), and `open_thread`
names a thread the server has just minted with a hand-over record parked under it, and
`open_url` sends this tab to an `http(s)` address with `window.location.assign` — the same
tab because a `window.open` after the awaited POST is a popup Safari blocks. A
refusal toasts the `detail` and settles: a card button has nothing to restore but itself,
and a rejection would only reach the form as an unhandled one — which is where this
differs from the save, whose rejection is what puts the Save button back.

`open_thread` is **the hand-off path, not a second one**. The switch logic lives in
`frontend/src/hooks/useSessionHandoff.ts`, which the dialog and
`ChatProfileSwitchListener` each instantiate; the dialog calls it with a
`session.handoff` payload built from the outcome (`keepTranscript: false`), so an action
that opens a chat does exactly what the frame does — teardown order, `flushSync` and
all. The navigation it ends in leaves `/account`, so the dialog closes with no code of
its own.

**The section is the address.** The layout reads `?tab=` (`useSearchParams`) and writes
it on every pick, so a section is linkable and survives a reload. Nothing writes one into a clean URL: without the parameter the
first section opens, and a name that matches none does the same. A change is a
`replace`, so Back leaves the account rather than walking backwards through the sections
the user looked at.

The section also goes to the server: `GET`, `PUT` and action `POST`s carry `?tab=<name>`
for the section **on screen** — not the raw address: without `?tab=`, or with a name the
application has since dropped, the dialog shows the first section, and that is the name
sent. One rule, `visibleSection(form, wanted)` in `SchemaForm/resolve.ts`, serves the
layout and the request, resolved from the schema `/project/settings` already carries so
even the first request names it (only a config not yet loaded leaves the raw address to
speak). The hook
`on_account_load(user, account, tab)` hears it — the application can then mark its feed
seen when the feed is opened, not when the page is. A new section is a new SWR key, so
picking one asks again; `keepPreviousData` keeps the form on screen while it is in flight
instead of the placeholders, and `SchemaForm` adopts the page that arrives without taking
a draft with it: while the form is dirty the draft's leaves are put back over the new page
and `base` moves to it, so the save is still exactly the draft. Leaf by leaf, not
react-hook-form's `keepDirtyValues`, which keeps the whole dirty section — a hidden leaf
beside the draft would get its old value back and be saved as the user's edit. A draft
inside a list is followed there only when the new page carries that list unchanged
(deep-equal to the one the form was filled from), where positions still name the same
cards; a list that changed is the exception (positions are not identities — the old page
is kept, draft and all, and the next save merges as usual), which still drops an action's
`page` answer that rebuilt the list under a card-switch draft. The answer to a save is
adopted whole, in `submit` (above).

**The badge.** `@cl.on_account_badge` makes the server push `account.badge` — after every
`session.ready`, after a `GET /project/account` (the application marks things seen inside
`on_account_load`), and whenever a run calls `refresh_account_badge()` — to every live
session of that user. `useChatSession` writes it to `accountBadgeState`, and `UserNav`
draws a dot on the avatar (`aria-label` = `account.badge.aria`) and the number beside the
account row. `undefined` — no hook, or nothing received yet — draws nothing, and neither
does `0`: the client never invents a count, and visiting the page does not blank one.
The atom outlives `clear()` because the count belongs to the user, not to the session.

An outbound link belongs on that page as a field, not as a menu row: «Платёжный кабинет»
→ the application's own `/billing/portal` is a `readOnly` string with
`x-widget: "link"`, which `SchemaForm` draws as a button-styled anchor whose `href` is
the value. The row that opens the page lives in `components/header/UserNav.tsx` and
appears only when the config carries `ui.account.enabled`; its text is
`ui.account.title` when the application set one, else the `navigation.user.menu.account`
translation.

**The user menu and the wallet** (22.12.2026). `UserNav` is the one handle for the
person: name and address (`user.metadata.email`, else an identifier that is itself an
address), the balance block with «Пополнить», a plan row, «Личный
кабинет», the theme as three segments (`navigation.user.menu.themeOption.*`), a
separator, «Выйти». A computer gets a Radix dropdown (`w-80`), a phone a bottom
`Sheet` with the same rows — at 380 px a dropdown hangs off the edge and the segments
want the full width; the overflow rendering (`collapsed`) draws the rows straight into
the header's own menu. The theme segments are `DropdownMenuItem`s whose `onSelect`
calls `preventDefault()`, so they are reachable from the keyboard and the menu stays
open while the theme changes under it. The header no longer carries a theme switch of
its own once there is a user (`theme` is drawn by `Header` only for `!user`, and
`mobile_header: ["theme"]` is meaningful only there).

The balance is `ui.wallet` (`[UI.wallet]`, `WalletSection` in `config.py`): `label_url`
answers `IWalletLabel` — `label` («257 кредитов», the menu), `short` («257 кр.», the
header chip; `label` when absent), `tone` (`debt` paints both red), `note` (a line under
the figure), `plan` + `plan_url` (the plan row, drawn only when sent). The engine knows
nothing about money: the words are the application's, as with `HeaderLink.label_url`,
which this replaces for a balance because a header link cannot say "this is the balance,
that is its top-up" nor carry a short form or a tone. `useWallet()` keys `useApi` on
`label_url` **and** a user — no request from the login page; `refresh_interval`
seconds re-read it, and opening the menu (from the avatar or the chip) re-reads it too.
`topup_url`/`topup_target`/`topup_label` are the button; without `topup_url` there is no
button. The chip `#wallet-chip` beside the avatar opens the same menu.
`frontend/tests/userNavAccount.spec.tsx` pins all of it.

**Pinned sections in the left sidebar.** A settings page belongs behind the avatar; the
two or three sections that are where the user's work actually lives do not.
`components/LeftSidebar/PinnedAccount.tsx` draws one row per section the application
marked `x-pinned: true` — `Meta(extra_json_schema={"x-pinned": True})` on the section
field, the same mechanism as `x-icon` — between `SidebarHeader` and `<ThreadHistory/>`,
so the rows stay put while the history scrolls under them. Each row is a
`SidebarMenuButton asChild` over a router `Link` to `/account?tab=<name>`, which opens
the account dialog over whatever chat is behind it; the row is `isActive` when
`pathname === '/account'` and `?tab=` names it, and on no other address — a `?tab=`
riding along in the address of a chat opens nothing and must light nothing. Icons are
`tab.icon || 'settings-2'`, the same fallback as the dialog's own section menu, and the
order is the schema's, which is the Struct's.

The schema comes from `ui.account.schema` in `/project/settings` — attached by the
settings controller from the Struct registered with `@cl.account`, not settable from
`config.toml` — because the sidebar is drawn on every route while `GET /project/account`
is the occasion on which the application marks things seen. Section names, titles and
icons are public; the values are not, and none are read here. The block renders `null`,
leaving the markup exactly as it was, unless all of `ui.account.enabled`, a schema and a
signed-in user are present and at least one section is pinned — the same three
conditions as the user menu's row. There is no ceiling on the number of rows and no
count on them: how many sections deserve the sidebar is the application's judgement
about its own schema, and a component that enforced a limit would have to decide which
section to drop. On a phone nothing extra is needed — the sheet closes on the
`location.key` effect in `LeftSidebar/index.tsx` like every other navigation inside it.
The `SidebarSeparator` that closes the block off from the history belongs to this
component and not to the sidebar: drawn from above it would be a line under nothing
wherever the application pinned no sections, and this is the only place that knows
whether there are any. `frontend/tests/pinnedAccount.spec.tsx` pins all of it against a
real router.

**Settings pages placed in the panel** (`x-place: "panel"`, «Настройки модулей») are not
pinned sections: `components/LeftSidebar/PanelSettings.tsx` draws one row per such page
(`panelPages`) **in `SidebarHeader`, right under «Поиск по чатам»** (owner 23.12) — a
place the panel leads to, like the search, not one of «Разделы». The row opens the page's
first open section in the account layer and is active while any of its sections is open.
Both blocks read the form through one hook, `useAccountForm` (`usePinnedSections.ts`), with
the same three conditions (account enabled, a schema, a user).

**No account row at the foot of the panel**: the user menu has it. The pinned sections above the history stay — they are
destinations inside the account, not a second door to it.

The avatar itself is `components/UserAvatar.tsx` — image, initial fallback, and the
`accountBadgeState` dot positioned against a wrapper of its own rather than against a
`relative` ancestor it would otherwise demand of every caller.

`ThreadAddressSync.tsx` (mounted in `pages/Page.tsx`, so on every route) owns **both**
directions of "the URL asks and `session.ready` answers". They used to be two
components — `AutoResumeThread` under `/thread/:id` asked, a listener in `Page`
answered — and a commit in which the route had moved but the session had not read as a
request for the thread the session was already being given.

_Asking._ The route's thread comes from `threadIdFromLocation(pathname, '')`, not
`useParams`, so `/share/:id` and `/element/:id` yield nothing. When it names a thread
that is neither `currentThreadId` (the server's answer) nor `idToResume` (the
descriptor's request), it issues `clear({ threadId: id })` — one write for "new
session, and it resumes this thread". Both guards are load-bearing: the descriptor one
is what makes it safe for the effect to re-run when the profile-keyed config refetches
after the resume names the thread's profile, and the `currentThreadId` one is what
keeps the steady state from reading as a fresh request. `openThreadTransitionState`
distinguishes a return (transcript kept) from a plain open out of the history (blank).
A transport `error` toasts, `clear()`s — releasing the thread, or picking it again
would find the guard satisfied and do nothing — and goes home, gated on
`id === idToResume` **and** `id !== currentThreadId`: before the answer it is a refusal,
after it a dead connection, and bouncing the user out of the chat they are reading for
one would be absurd.

_Answering._ `session.ready` names the thread and the address follows with
`navigate(..., { replace: true })` — `navigate`, because react-router's history
subscribes to `popstate` only and a bare `history.replaceState` leaves `useParams()`
stale. This gives a chat begun at `/` its `/thread/<id>` address, and carries a resume
the server would not grant onto the thread it chose instead (no error frame). Only
when the config is `threadResumable`: an app without resume hooks starts over on a
reload, and `Thread.tsx` renders `/thread/<id>` read-only for it.

`ChatProfileSwitchListener.tsx` and `ThreadReturnListener.tsx` subscribe via
`transport.onMessage`, so they outlive every socket the transport builds and never
re-register. The switch listener is now only that subscription and a ref: the switch
itself is `useSessionHandoff`, shared with the account dialog, because an `open_thread`
action outcome arrives at the same place over HTTP and the two must not drift. The ref
stays in the listener — the hook closure is rebuilt on every render, and re-subscribing
on each one would tear the listener off the transport mid-frame. What the hook does on
`session.handoff`: it validates the profile
name against the config, ignores a no-op (same profile, no kept transcript, no parked
transit message), then runs the whole teardown inside `flushSync`. **That `flushSync`
is still required** — more so now that `ThreadAddressSync` is mounted on every route: a
socket callback schedules Recoil writes at sync priority while the router update is
not in that lane, and the split commit would render still located on `/thread/<old>`
with the descriptor already asking for `<next>`, which `ThreadAddressSync` reads as a
request for `<old>` and answers by clearing the session the hand-off just created.
Inside it: `clear({ threadId: nextThreadId || undefined, chatProfile: name })` adopts
the thread the backend parked the hand-off record under — **descriptor first, then
navigation**, the invariant everywhere the two move together — followed by
`navigate('/thread/<next>')` (a push: a switch is a new conversation) and an
`openThreadTransitionState` entry, which is what keeps `Chat` mounted over a kept
transcript while the new address waits for its `session.ready` instead of showing
`Thread.tsx`'s loader. The address only moves for a `threadResumable` app, the same
rule the answering direction follows: in an app without resume hooks `/thread/<id>` is
`ReadOnlyThread`, whose fetch of a thread with no row yet 404s and sends the user home,
so a switch there would bounce out of the chat it had just made. Without a
`nextThreadId`, or without resume, it is an ordinary new chat at `/`. The return listener runs `thread.open` through
`useOpenThread`, tracks the parent thread from `thread.parent` (scoped to the session
id it takes off `session.ready`) and `thread.resume`, and retires an in-flight
transition via `shouldRetireTransition` (`frontend/src/lib/openThread.ts`) on success,
session error/supersede, or navigation away — which is also how a refused resume
retires it: the address has moved to the thread the server named instead.

`useOpenThread` probes `/project/thread/:id` with a raw `fetch` (the shared client
would send a 401 to the global login redirect), then does teardown, kept transcript
and `navigate('/thread/:id')` in one `flushSync`, after which `ThreadAddressSync` reads
the new address as the request and clears the session into it. The composer's
`OpenParentThreadButton` calls it directly; it used to park a request in an atom for
`ThreadReturnListener` to drain, because the composer also rendered in an embedder
with no router. The button is split in two so the hook (which reaches for the router
and the API client) is only mounted in a chat that actually has a parent. Whether it is
drawn at all is `ui.show_parent_thread_button`, default `false`, read once inside
`useParentThreadId` — both display sites (the button and the composer's empty-left-slot
test) go through that hook, so the flag has no second copy to disagree with. Only the
button is hidden: a server-sent `thread.open` still returns the user to the parent. `NewChat.tsx` resets kept transcripts, calls
`clear()` and navigates home. `LeftSidebar/ThreadHistory.tsx` pages threads and
navigates to `/thread/:id`; it refreshes on `firstInteraction` and reorders on a new
user message.

**The sidebar header names one thing.** `NewChatButton` takes a `wide` prop, and the
sidebar is the only site that passes it: a full-width outlined button carrying
`navigation.newChat.button` and no tooltip, because the label is the tooltip. In the
header the same component stays the icon it was — one of six, with no room to say so.
The trigger that folds the panel and the search that reaches into it stay icons beside
it: they act on the list, they are not what the panel is opened for. Below, each time
group's `SidebarGroupLabel` (`ThreadList.tsx`) is upper case, spaced and monospaced —
a date is not a destination, and set like the rows it heads it reads as one more thread
called "Today".

**Sidebar state.** The vendored shadcn provider has always written `sidebar:state` on
every toggle (`components/ui/sidebar.tsx`); the missing half was reading it back, which
`Page` now does through `lib/sidebarState.ts` —
`defaultOpen={resolveSidebarDefault(document.cookie, config.ui.default_sidebar_state)}`.
So the cookie is the user's last state and `default_sidebar_state` is only the default
for a browser that has never toggled; a value in that jar we did not write counts as
none. `defaultOpen` is a `useState` initialiser, so the read happens again on every
remount — which is what carries the state across `/` → `/thread/<id>`, where the flat
routes swap the whole page element. The lifetime is a year, one constant in
`ui/sidebar.tsx`: a "last state" that forgets itself after a quiet week is a surprise.
There is no `localStorage` key and no Recoil atom beside it — a second store for a value
the provider already persists would leave the cookie written and ignored. Two open tabs
may disagree until one of them toggles; accepted.

Mobile is deliberately outside all of that. `openMobile` is plain provider state, never
persisted: a modal sheet that reopened itself on load would be a defect, not a memory.
Instead one effect in `LeftSidebar` closes it on `useLocation().key` — every navigation
mints a fresh key, a push to the address already shown included, which is the case
`ThreadList`'s `<Link to="">` for the current thread produces. That one effect answers
for every way out of the sheet (a thread, a search hit, a delete that walks away), so
the call sites stay ignorant of it; only `NewChat` closes the sheet by hand, because a
new chat started from `/` does not navigate at all.

## 6. Sequences

- **First load.** The descriptor takes the URL's thread from the seed (or none) →
  config and auth load → default profile chosen → `attach` → `hello` with
  `pageLoad: true` → `session.ready` names the session id and the thread → buffer
  flushes, phase `ready`.
- **Reload of a live thread.** The address still names the thread, so `hello` asks for
  it and the server hands the **same live session** back: the transcript is replayed
  from memory and `on_chat_start`/`on_chat_resume` do not run again. A thread whose
  session the reaper has collected resumes from the database instead.
- **New chat.** `clear()` → `session.clear` sent, `detach()` (which forgets the
  descriptor), one descriptor write → the `App` effect fires → new socket. Two in a row
  are two sockets for exactly that reason, not because anything is nonced.
- **Open a thread from history.** Navigate `/thread/:id` → `ThreadAddressSync` reads a
  route naming neither the current nor the requested thread → `clear({ threadId: id })`
  → attach with `hello.threadId = id` → `thread.resume` rebuilds the transcript and
  `session.ready` sets `currentThreadId` → `Thread` swaps the loader for `Chat`.
- **Profile switch.** `chatProfile` alone is payload, so a manual selection goes through
  `clear()`, which drops the thread and therefore the identity.
- **Transport blip.** Socket drops → phase `reconnecting`, `error: false` → backoff
  reconnects → `hello` rebuilt from the _current_ payload with `pageLoad: false` →
  buffer flushes on `session.ready`. Nothing in the app reconnects by hand.
- **Second-tab takeover.** A second tab on `/thread/<same>` asks for the same thread,
  and the thread is the identity: the server hands the session to the newcomer and
  closes this one 4409 → phase `superseded` (sticky, not an error) → composer disabled,
  one toast. Only a different descriptor revives it. A duplicated tab or a
  `target=_blank` is the same thing, deliberately — it is one conversation, open in one
  place.
- **Server hand-off.** `session.handoff` → validated → `flushSync` teardown with the
  kept transcript and its boundary → `clear` with the server's `nextThreadId` →
  `navigate('/thread/<next>')` if the app can resume, else `/` → attach → the new
  session picks up the parked transit message. An account action answering `open_thread`
  enters the same sequence at "validated", through `useSessionHandoff`. `thread.open` → availability probe → excursion kept → navigate → the
  ordinary resume path.

## 7. Testing

`libs/react-client/tests/chatTransport.spec.ts` stubs `WebSocket` with a
test-driven `FakeWebSocket` via `vi.stubGlobal` and fake timers. Its tests guard, one
each: one socket per thread however often attached; opening without any HTTP call
first; a handshake naming the thread and nothing else; exactly one rebuild for a new
thread, old one closed; a second connection for a second `clear()` with no thread on
either side (`detach` forgets the descriptor); a `detach` cancelling a connection that
has not opened yet; a `detach` cancelling a _retry_ that has not fired yet (no socket
opens for a conversation nobody is in, and the generation fence would have hidden it);
queued work surviving a rebuild and flushing on `session.ready`;
`superseded` staying sticky through a re-attach; a 4403 being retried, not treated as
terminal; a `closed` transport reopening on a fresh attach; a blip healing without a new
attach; a new `chatProfile` reaching the next handshake without a reconnect; the device
riding along without becoming identity; the payload `threadId` beating the descriptor's;
sink-before-listeners ordering; listeners surviving a rebuild; and `onClose` reaching
the sink.

`frontend/tests/` runs under `frontend/vitest.config.ts` (jsdom,
`tests/setup-tests.ts`) and, because its `include` is `./**`, also covers
`chainlitSocket.spec.ts` — which imports `libs/react-client/src/socket.ts` by relative
path and guards hello-before-anything, buffer ordering, a reply kept across a
reconnect, a send from a `session.ready` listener staying behind the buffered ones,
the never-buffered `hb.ack`, backoff stopping on a terminal code, a refused upgrade
reported as never-opened, no reconnect after a deliberate close, both watchdog cases,
fan-out order, and `websocketUrl`. `unauthenticatedClose.spec.tsx` runs the whole chain
— a real `ChatTransport` over a stubbed `WebSocket`, driving the real `useChatSession`
in a `RecoilRoot` — and pins the link the fix is: a close 4401 leaves `userState` null,
while a 1006 leaves the signed-in user exactly where it was. Other specs cover
message-tree merging, ask-action
pruning, transcript freezing, wait messages, compact steps, icons, content rendering,
`actionVariants.spec.tsx` (each variant's classes — including the `primary` button that
must not inherit `text-muted-foreground` — the chips in their own line, and the commands
two to a line on a phone and a wrapping row above it), `safelist.spec.ts` (Tailwind
compiled in-process with no content set, so only the safelist can produce a class),
`NewChat` (including the named wide button the sidebar asks for, against the icon the
header keeps), `threadGroupLabel` (the time-group heading set apart from the rows it
heads), `openThread` and `threadAddressSync` (both directions of the
address↔session loop). The welcome screen has four: `deviceVisibility.spec.tsx` (the
`matchesDevice`/`pickDefaultProfile` rules and the device filter over starters),
`starterSections.spec.tsx` (every section drawn, in the server's order, with nothing
pressed; the description set beside the heading and the rule above it; the three
densities and the fallback — the tiles' grid, a highlighted tile that is neither filled
nor full width, the row's three columns in order; `<details>` folded on a phone and open
on a desktop with the visible count in its summary; and what a press does — message,
door, `href` and nothing else, a disabled starter doing none of the three),
`welcomeHint.spec.tsx` (the hint drawn, absent, and never borrowed from another profile),
`welcomeAvatar.spec.tsx` (`ui.welcome_avatar` over both the profile icon and the `<Logo>`
fallback, the description surviving either way and with no icon at all, the first tier
gone rather than standing empty, an absent key reading as on, and the `layout="pill"` the
screen asks the composer for)
and `chatProfilesListed.spec.tsx` (the selector gated on what is _offered_, while the open
list still names the door the user is in). The account has seven: `schemaFormResolve.spec.ts` drives
the pure `resolveForm` against schemas `msgspec.json.schema` really emits,
`schemaForm.spec.tsx` renders the controls it resolves, `schemaFormCards.spec.tsx` the
`cards` grid (0/1/20 elements, the image, the title, the badges, a switch and an `input`
string bound to `<field>.<index>.<name>`, and the card and section buttons reporting a
`path`),
`schemaFormSearch.spec.tsx` the `searchFields` walk and the matches it renders,
`schemaFormHidden.spec.tsx` the `hidden` kind (resolved, undrawn, sent back), `hasEditable`
and a page arriving under a draft, and
`accountDialog.spec.tsx`
stubs every piece of the provider to pin what the dialog alone owns — that it is shut,
and asks for nothing, on any other address; where the × and Esc lead on a direct open
and on one from inside the app; the four fetch states; the menu, its icons and `?tab=`
in both directions, and on the wire; the nothing-to-save bar; the search box, including the Enter it refuses; and that a save puts
the values back, re-renders from the response and raises exactly one toast either way.
`accountActions.spec.tsx` pins the action round trip: the POST carries `{path, item}`,
each of the four outcomes does its one thing (`open_thread` through the mocked handoff
hook, with the server's ids verbatim, `open_url` through a spied `location.assign`), and a
refusal toasts the `detail` without rejecting at the form.
`schemaFormCardStates.spec.tsx` pins a card in a state: `x-actions-field` filters and
keeps `x-actions` order, a label template fills and cleans up, variants weigh the
buttons, and the status chip takes its words and tone and vanishes when empty.
`useSessionHandoff.spec.tsx` drives the _listener_ — so it guards the subscription and
the lifted switch at once: only `session.handoff` is forwarded, an unknown profile and a
no-op are refused, a parked transit message makes a same-profile switch real, the kept
transcript's boundary replaces the stale one, and an app without resume stays at `/`.
`userNavAccount.spec.tsx` guards the reduced user
menu: the row appears only for a configured account page, prefers the configured title,
navigates to `/account`, and no longer grows rows for anything else.
`userNavBadge.spec.tsx` guards the badge: the dot and the count for a positive number,
nothing at all for `undefined` or `0`, and the count on the row in the phone overflow
menu, which has no avatar to mark. `displayModePrecedence.spec.ts`, whose three failures were the
standing known-red, is deleted along with the embedder whose display mode it resolved.

E2E is Cypress: 48 spec directories under `cypress/e2e/`, each with its own `main.py`
and `.chainlit/`. `cypress.config.ts` starts a real backend per spec
(`cypress/support/run.ts` spawns `uv run chainlit run … -h --ci` in its own process
group and waits for "Your app is available at"), kills whatever holds port 8000 before
and after, and never matches processes by name so a developer's own server is safe.
`cypress/e2e/ask_reconnect/spec.cy.ts` is the one spec driving
`window.__chainlitSocket`: it disables reconnection, closes the socket, asserts the
click landed in `sendBuffer`, reconnects, and separately uses `io.engine.close()` to
simulate a dead network. Its reload cases, and `set_chat_profile`'s, state the new F5
rule: a live thread comes back as the same session, transcript and all, so only
client-side state (a kept transcript, its dividers) is dropped. `cypress/support`'s
`onServerFrame(tag, cb)` replaces `setupWebSocketListener`, which still parsed
Engine.IO `42` framing; `custom_element_auth` takes the session id off
`session.ready` now that `POST /set-session-cookie` is gone. On a ru-RU machine three specs are known-red because the fork
ships `backend/chainlit/translations/ru.json` while specs assert English strings
(`custom_theme` is one); the fix pattern is stubbing `navigator.language` in
`cy.visit(..., { onBeforeLoad })`, as `cypress/e2e/oauth_auth/spec.cy.ts` does.

Gates before committing: `pnpm type-check`, `pnpm lint`, `pnpm format-check` (all take
paths; `format` and `lint:fix` write).

## 8. Traps

- **Never close a socket from inside a Recoil updater.** That is what putting the
  transport in an atom caused, and why `useChatTransport` reads it from a module
  registry (`libs/react-client/src/context.ts`).
- **Never make `chatProfile` part of the descriptor identity.** The server announces a
  profile on `session.ready` and `thread.resume`; as identity, every handshake would
  rebuild the socket to tell the server what it just told us — a reconnect storm with
  a replayed resume each time.
- **Do not read `protocolError` before the resume you are judging.** `ThreadAddressSync`
  gates every failure branch on `id === idToResume`; without it, an error left over
  from the session `clear()` is about to drop is read as this resume's answer. The
  second gate, `id !== currentThreadId`, is what stops a later dead connection being
  read as the same refusal.
- **`transport.send()` after `detach()` is dropped, not buffered** — `send` is
  `this.socket?.send(...)`, and the buffer only fills through a live socket. This is
  why `ask.reply` is a plain message and not an ack.
- **One sink, many listeners.** A second handler table would double every
  `step.stream.token`; components needing two or three tags use `transport.onMessage`.
- **A second tab on the same thread is a takeover, not a collision.** Nothing is
  stored per tab any more — there is no id for a duplicated tab to inherit and no
  reload branch to get right. The thread in the address bar is the whole identity, and
  a second window asking for it takes the session over (4409 to the first). That is the
  decision, not an accident to be defended against, and it is why an anonymous
  deployment's capability is now the URL rather than a per-tab secret.
- **Send and Stop are one round button, and `canSend` decides which.** They used to be
  settled by `loading` alone, because a running task locked the composer and there was nothing
  to send. A `cl.run_in_background` run is running _and_ accepting, so both are things the
  click might mean: an empty box is Stop (nothing else it could do), anything typed is Send
  (they typed it to send it, and Enter sends it, so a Stop there would disagree with the key
  beside it). `canSend` is `!disabled && (value.trim() || attachments.length)`, computed in
  `MessageComposer` and passed down — one prop, because it also answers whether Send is live.
  Stop stays one clear box away.
- **Build order.** A stale `libs/react-client/dist` silently ships old client code into
  `frontend/dist`, and from there into the wheel.
