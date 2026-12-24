# `chainlit.agent_server` — the LangGraph Agent Server as an engine capability

An application declares a graph that lives on a LangGraph Agent Server (0.20) and the few
moments that are its own business. Starting runs, drawing their streams, recovering them and
finishing them — exactly once — is the engine's.

Install with the extra: `chainlit-litestar[agent-server]` (the official `langgraph-sdk` 0.4).
Without it `import chainlit` still works; the first call to the server raises and names the
extra. `client.py` is the only module that imports the SDK (`tests/agent_server/test_units.py`
checks it).

## Declaring

```python
import chainlit as cl

agent = cl.AgentGraph(
    "thread",  # graph id in langgraph.json (or assistant=…)
    recursion_limit=200,
    thread=cl.AgentThread.same(),  # .derived("scenario") | .stateless()
    multitask="interrupt",  # "reject" (default) | "interrupt" (= steer) | "enqueue"
    background=None,  # None: background unless multitask="reject"
    auto_retries=1,
    max_retries=2,
)


@agent.context
async def _(
    ref: cl.ThreadRef,
) -> dict:  # thread_id, user_identifier, server_thread, graph
    return {"profile": "..."}  # the engine's keys are added over these


@agent.on_interrupt
async def _(interrupts: list[cl.AgentInterrupt]):  # id, value
    return answer  # None: leave the thread waiting


@agent.on_custom("progress")  # any custom frame key but "chainlit"
async def _(value): ...


@agent.on_end
async def _(run: cl.AgentRun, scope: cl.host.ThreadScope): ...  # once per run


@agent.on_retry
async def _(run: cl.AgentRun):  # False or a reason string vetoes
    return True


@cl.on_message
async def on_message(msg: cl.Message):
    await agent.run({"messages": [{"type": "human", "content": msg.content}]})
```

Calls, all in a session's context: `run(input, *, command=None, metadata=None, steer=None)`,
`resume(value)`, `cancel()`, `retry(run_id=None)`, `join()`, `state(thread_id=None)`. A
foreground graph's `run` returns after `@on_end`; a background one returns once the run exists
(`status="running"`) and the reading goes on as the session's background work, with the composer
open. `AgentBusyError` — a run is going and `multitask="reject"`; `AgentRetryRefused(reason)` —
`no_run`, `ceiling`, `vetoed`, `nothing_to_resume`.

Not called: `@on_end` for a run displaced by a steer, a resume or a retry (its successor reports
the turn), and for a run that ended on a graph interrupt (`status="waiting"` until answered). A
question left unanswered is closed when the graph's next run starts (`cancel_reason="abandoned"`):
the new message starts over, and the old run never reports a turn.

`AgentThread.stateless()`: no server thread of the conversation's; the server makes one per run
and deletes it with the run. The record keeps that thread per run, so Stop reaches a stateless
run; once it has ended there is nothing to rejoin, resume or retry.

## What the run is sent

- `context = {**app_context, "thread_id", "user_identifier", "grant"}` — the engine's keys win.
  **The graph's `context_schema` must declare all three**: the server drops undeclared keys
  without a word (in debug the engine compares with `/assistants/{id}/schemas` and warns).
- `grant` — `v2.<b64url(claims)>.<b64url(HMAC-SHA256(secret, "v2.<b64url(claims)>." + binding))>`
  with `claims` = canonical JSON `{"exp", "graph", "pay", "ref"}` (sorted keys, no spaces) and
  `binding` = canonical JSON `[thread_id, user_identifier or ""]`. Secret from
  `[agent_server].grant_secret_env`, `ttl = grant_ttl`.
  - `pay` — who pays for the run's operations: `per_op` (each operation charges, the default),
    `run` (paid when the run started) or `free`. Declared: `AgentGraph(..., pay=...)`; the
    receiving side reads it from the grant and never infers it from the graph's name.
  - `ref` — optional, opaque: `@graph.context` returns it as `grant_ref` (`GRANT_REF_KEY`); the
    engine takes it out of the context and signs it in.
  - One minting module (`grant.py`); the receiver only verifies:
    `verify_grant(token, *, secret, thread_id, user_identifier, graph=None, now=None) ->
GrantClaims | None` (`thread_id, user_identifier, graph, pay, ref, expires_at`). Never
    raises on a bad token; raises `ValueError` on an empty secret. `v1` grants are refused.
    Standard library only — vendorable.
- `metadata`: the app's, plus `chainlit_thread_id`, `chainlit_graph`, `chainlit_user`,
  `chainlit_origin`, `chainlit_retry`. The webhook routes by them.
- `config = {"recursion_limit"}`, `stream_mode = ["updates", "custom"]`, `stream_subgraphs`,
  `stream_resumable=True` (the in-memory server only keeps event ids for resumable runs),
  `on_disconnect="continue"`, `webhook = [agent_server].webhook_url` if set.

## The feed journal — what the person saw goes into the next run

A graph's history holds what went through it: run inputs, its replies, its tools' answers. The
conversation shows more — lines the application draws by itself (a search a button started, a
result, a refusal), the person's messages that started no run, and clicks. A graph declared with
`feed=FeedLabels(...)` (off by default: the graph must read the two names below for what they are)
gets all of that, since its previous run, **in front of** the `messages` of the next run's input
(`feed.py`, `engine.feed_input`):

- an application line → `{"type": "ai", "name": "app", "content": text + "[buttons: «…»]", "id": "feed:<step id>@<version>"}`;
- a message of the person's that started no run → `{"type": "human", "content": "[photo] text", "id": "feed:<step id>@<version>"}`;
- a click → `{"type": "human", "name": "click", "content": "[clicked: «label»] ×N", "id": "click:<first press>[+<told>]"}` —
  done already, not a request; what came of it is in the lines after it.

Left out as already seen: the message a run started with (`RunEntry.said`, the parent of the open
turn), every line drawn in a run's turn between `started_at` and `ended_at`, every line drawn for
the graph anywhere (`AGENT_MARK` in step metadata: its replies, and what an operation of its run
draws through `cl.host.in_thread(..., graph=name)` — tool output, in its history already, whatever
turn it lands in), steps that are not conversation lines, artifact cards (the graph reads artifacts
itself), lines marked `FEED_SKIP` (a placeholder removed later, a line a held click already says),
and lines with nothing to read. The renderer never draws a journal line re-emitted by a node.

The version in a line's id is its text's: a line redrawn with new text (`TranscriptEntry.changed_at`;
`Message.update` writes the time into the row's metadata as `FEED_CHANGED`, so a cold resume keeps
it) is a new line, told where it now stands — not lost in the cursor's window, not swapped into its old
place by `add_messages` — while telling the same text twice is telling it once. At most
`FeedLabels.max_lines` (60) go to one run, the newest, after one line counting the rest; text is cut
at `limit` (600). A faded button (`Action.disabled`) is not listed under its line.

Clicks are recorded by `runner.call_action` before the callback (`engine.record_click`), only for
a graph that answers in the conversation (`@graph.feed_here`, or one that has run there), label
cut at 80, and held in `GraphRuns.clicks` (at most 50). Presses of one button — name, label,
message and the plain values of its payload (`click_key`: the card a per-card button is for, not a
set re-sent with every toggle) — are one click with a count, under the first press's id and place.
A run told `n` presses of it subtracts `n` (`AgentRunsState.told_clicks`): a press that came after
its input was made is told to the next run, as `+<told>`, placed at the latest press. The cursor
(`GraphRuns.feed`: newest stamp + the keys of the `LAG` window) moves on the run's first `updates`
or its successful end — its input is checkpointed — not on its creation: a run that dies before
that keeps nothing and the next run is told it all again, under the same ids. What a run told and
has not applied is kept on its `RunEntry` (`feed`, `feedClicks`) and goes with its retry or resume,
which applies it on an `updates` of its own (a retry that continues nothing has a bare end, and
applies nothing); a rejoined or settled run applies it as its own. A thread that ran the graph before it had a cursor is not caught up. `@graph.feed_entry`
may reword or drop a line (`None`). A command, a retry and an input without `messages` tell
nothing; the journal waits for the next run that can carry it.

## What the stream becomes

| frame                                                    | drawn as                                                                                    |
| -------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| `updates`, root namespace, AI message without tool calls | `cl.Message`, id `uuid5(ns(thread), "agent:message:<msg id>")`                              |
| `updates`, AI tool calls / tool message                  | a `tool` `cl.Step` opened / closed, id per tool call id; text beside the calls is not drawn |
| `updates` with `__interrupt__` (any ns)                  | collected; at `end` → `@on_interrupt` → `Command(resume={id: value})`                       |
| `custom` `{"chainlit": {...}}`                           | engine frames, below                                                                        |
| `custom`, other keys                                     | `@on_custom(key)`, else `@on_custom()`                                                      |
| `error` / `end`                                          | the run's error / status → retry, waiting, or `@on_end`                                     |
| `gap`                                                    | the thread's state is read and the turn's messages reconciled                               |

**Text beside tool calls is a working note, not a reply.** An AI message that carries tool calls
(parsed, or rejected by the parser — `invalid_tool_calls`) is a step the model has not finished: the calls have no result yet, and the model may still be
refused, change its mind or call again. Its text is not drawn — live or on a reconcile — and so
it is never in the feed journal either. What the person must read goes where the person reads
it: a reply **without** calls after the results, the tool's own output (a frame, an artifact, a
message the application draws), or both. A graph that ends a turn on a tool call (the
application drew the answer) must put everything the person should read into that tool's
arguments, not beside the call. Drawing the note instead would show every preamble and every
refused attempt as a message, unchecked by whatever the graph does to its replies, and a
reconcile would draw it after what the tool already put on screen.

Ids are per **chainlit thread**, not per run: a retry from a checkpoint replays the same message
ids, and the same id is the same row. Anything already drawn (this reader, or the session's
transcript) is not drawn again — that is what makes a rejoin, the webhook and a resume safe to
overlap.

Engine frames (`frames.py`; schema `frames.schema.json`, regenerated by
`backend/scripts/gen_agent_frames.py`, `--check` in CI), camelCase, tag `t`:
`artifact.upsert` (`id, topic, kind, title, parent, status, summary, slot, badge, card, select,
topicTitle`), `artifact.progress` (`id, progress, progressText, status`), `step` (`id, name, type,
status: running|done|failed, input, output`), `message` (`id, content, author`). A malformed or
refused frame is logged; the run goes on.

## Recovery — three readers, one finisher

`__agent_runs` (thread metadata, engine key, `ws/agent_runs.py`) records per graph the server
thread and per run: `status`, `cursor` (last SSE event id), `origin`, `retries`, `finalized`,
`superseded`, `cancel_reason`. One writer per thread — the thread's session, live or detached —
patched on status moves and with the session's state at its end.

- **The stream** (`engine.drive`). A quiet stream (`stream_silence`) or a dropped one is judged
  by `liveness.assess` from three clocks (last frame, last checkpoint, run `updated_at`): alive or
  slow → keep reading; stream lost → `join_stream(last_event_id=cursor)`; silent → retry from the
  checkpoint (`input=None`, same `origin`, `retries+1`, the silent run cancelled as `taken`);
  ended unseen → state reconciled, then as if `end` had come; `pending` with fresh clocks (a 0.20
  drain) → wait, never retry; `pending` past `pending_stuck` → stop watching, the webhook finishes
  it. `error`/`timeout` → retried up to `auto_retries`.
- **The webhook** (`POST [agent_server].webhook_path`, `webhook.py`). Guard first:
  `hmac.compare_digest` of `webhook_token_header` with the env `webhook_token_env`; an empty
  configured token answers 401 to everyone. Then `cl.host.in_thread(chainlit_thread_id)`, the run
  claimed (`claim_final`, synchronous — the dedup), its `values` reconciled, `@on_end(run, scope)`.
  A success that left the thread interrupted becomes `waiting`. Answers `finalized`,
  `duplicate`, `waiting`, `superseded` or `ignored` (200); a raising `@on_end` gives the claim
  back and answers 500 — the server retries a 5xx (`langgraph_api/http.py`, `retry_http`: three
  attempts with jittered backoff), and a run still unfinished after that is the next resume's.
  The body is the whole root state, so the route takes up to 64 MiB (`WEBHOOK_MAX_BODY`).
- **A cold resume** (`engine.on_resume`, before `on_chat_resume`). Each unfinished run is looked
  up (`resume_timeout`): ended → reconciled and finished here; waiting → asked again; still going
  → rejoined from the cursor. The last two run after `on_chat_resume`, as foreground or background
  work by the graph's `background`.

**Stop** cancels on the server (`action=interrupt`) and finishes each run as stopped. Cancelling
the reading task alone never cancels a run: teardown cancels it too, and a closed tab must not
kill a run. **Steer** (`multitask="interrupt"`) cancels with `reason=taken` and starts the next
run with `multitask_strategy="enqueue"`.

## Configuration — `[agent_server]`

`url`, `api_key_env`, `connect_timeout`, `read_timeout`, `webhook_url`, `webhook_path` (empty:
no route), `webhook_token_env`, `webhook_token_header` (default `X-Chainlit-Webhook-Token`),
`grant_secret_env`, `grant_ttl`, `slow_after`, `stream_silence`, `silent_after`,
`pending_stuck`, `runs_kept`, `resume_timeout`. Secrets are named by environment variable,
never written in `config.toml`.

Server side, for the webhook in development: `langgraph.json` `"webhooks": {"url":
{"require_https": false, "disable_loopback": false}, "headers": {"<header>": "${{ env.X }}"}}`.

## Tests

`backend/tests/agent_server/`: `test_units.py` (grant, record, verdicts, frames, imports),
`test_render.py`, `test_engine.py` (the app + socket + database against `fake_server.py`, a
scripted server shaped after `langgraph dev`), `test_live.py` (the transport against
`langgraph dev` 0.20.4 from `live/`, its own uv project, started as a subprocess). `cl.host.in_thread`:
`backend/tests/test_in_thread.py`.
