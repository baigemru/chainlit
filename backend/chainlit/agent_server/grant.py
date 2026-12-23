"""The run grant: what lets a run act in one thread, for one person, for a while, on one tab.

An agent on the server calls back into the application -- an operation that
charges, draws a card, writes a file. The service token on that call says
"this is our server"; it does not say "this run may act for Alice in thread
T, and who pays". A stolen token would otherwise be a key to every thread of
every user, so the engine mints a grant when it starts a run, puts it in the
run's ``context``, and the application's receiving route checks it against
the ``thread_id`` and ``user_identifier`` the call claims.

The format is the engine's, because the engine mints and the application
verifies, and two copies of one HMAC formula is exactly the drift this fork
refuses (one source, here; the application imports ``verify_grant``)::

    v2.<b64url(claims)>.<b64url(hmac_sha256(secret, "v2.<b64url(claims)>." + binding))>

    claims  = canonical JSON {"exp": int, "graph": str, "pay": str, "ref": str|null,
                              "turn": str|null}
    binding = canonical JSON [thread_id, user_identifier or ""]

- ``graph``, ``pay`` and ``ref`` travel in the clear and are under the MAC:
  a verifier learns which graph called, **who pays** and for what without a
  second field, and changing any of them does not verify.
- ``pay`` is the billing mode the *caller* chose, by declaration
  (``AgentGraph(pay=...)``): ``per_op`` -- each operation charges itself;
  ``run`` -- the run was paid for when it started, operations do not charge;
  ``free`` -- nothing charges. The receiving side reads it from the grant
  and never infers it from the graph's name.
- ``ref`` is optional and opaque: what the run is about, for the receiving
  side to tie its charges to (``@graph.context`` returns it as
  ``grant_ref``).
- ``turn`` is the step id of the conversation turn the run answers -- the
  ``on_message`` run open when the engine started it, ``None`` for a run a
  click or a job started. The receiving side hands it to
  ``cl.host.in_thread(turn=...)``, so what an operation draws stands in that
  turn while it is open. Under the MAC like the rest: a forged turn could
  move lines into somebody else's answer.
- ``thread_id`` and ``user_identifier`` are not carried: the verifier knows
  them from the call and they are bound by the MAC. ``user_identifier`` may
  be ``None`` -- an application without a login -- and binds as ``""``.
- Canonical JSON (sorted keys, no spaces) rather than ``a|b|c``: a value
  holding the separator can not make two claim sets sign alike.

``v1`` grants (no ``pay``) are refused, not read with a default: a grant
that does not say who pays must not be taken as "each operation charges".

What it refuses to do: carry anything secret (it is readable by the server
and by whoever reads its logs), or verify without an expiry check.
Standard library only, so the graph's side may vendor this file.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Literal, Optional, Union, get_args

__all__ = [
    "GRANT_VERSION",
    "PAY_MODES",
    "GrantClaims",
    "PayMode",
    "mint_grant",
    "verify_grant",
]

GRANT_VERSION = "v2"

#: Who pays for what the run's operations do. See the module docstring.
PayMode = Literal["per_op", "run", "free"]
PAY_MODES: tuple[str, ...] = get_args(PayMode)


@dataclass(frozen=True)
class GrantClaims:
    """What a valid grant says. ``user_identifier`` is ``None`` for an anonymous run."""

    thread_id: str
    user_identifier: Optional[str]
    graph: str
    pay: PayMode
    ref: Optional[str]
    expires_at: int
    turn: Optional[str] = None


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _key(secret: Union[str, bytes]) -> bytes:
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    if not key:
        # An empty key signs everything with a value anybody can compute.
        raise ValueError("a run grant needs a non-empty secret")
    return key


def _signature(
    key: bytes, body: str, thread_id: str, user_identifier: Optional[str]
) -> bytes:
    binding = _canonical([thread_id, user_identifier or ""])
    message = f"{GRANT_VERSION}.{body}.".encode("ascii") + binding
    return hmac.new(key, message, hashlib.sha256).digest()


def mint_grant(
    secret: Union[str, bytes],
    *,
    thread_id: str,
    user_identifier: Optional[str],
    graph: str,
    pay: PayMode = "per_op",
    ref: Optional[str] = None,
    turn: Optional[str] = None,
    ttl: float,
    now: Optional[float] = None,
) -> str:
    """A grant for ``graph`` to act in ``thread_id`` for ``user_identifier``, for ``ttl`` seconds.

    Raises:
        ValueError: an empty secret, a non-positive ``ttl``, an unknown ``pay``.
    """
    if ttl <= 0:
        raise ValueError("a run grant needs a positive ttl")
    if pay not in PAY_MODES:
        raise ValueError(f"unknown pay mode {pay!r}; expected one of {PAY_MODES}")
    exp = int((time.time() if now is None else now) + ttl)
    body = _b64(
        _canonical({"exp": exp, "graph": graph, "pay": pay, "ref": ref, "turn": turn})
    )
    signature = _signature(_key(secret), body, thread_id, user_identifier)
    return ".".join((GRANT_VERSION, body, _b64(signature)))


def verify_grant(
    token: Optional[str],
    *,
    secret: Union[str, bytes],
    thread_id: str,
    user_identifier: Optional[str],
    graph: Optional[str] = None,
    now: Optional[float] = None,
) -> Optional[GrantClaims]:
    """The claims of ``token`` if it was minted for this thread and user and is unexpired.

    ``graph`` narrows it to one graph; ``None`` accepts any and reports which
    in the claims, with ``pay`` and ``ref``. Never raises on a malformed
    token -- a forged header is an answer ("no"), not an error -- but does
    raise on an empty ``secret``, which is a misconfigured verifier and must
    not read as "every grant is invalid" in a log nobody reads.
    """
    key = _key(secret)
    if not token:
        return None
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != GRANT_VERSION:
        return None
    _, body, given = parts
    try:
        signature = _unb64(given)
    except binascii.Error, ValueError:
        return None
    # The MAC first: nothing from an unauthenticated body is even parsed.
    expected = _signature(key, body, thread_id, user_identifier)
    if not hmac.compare_digest(expected, signature):
        return None
    try:
        claims = json.loads(_unb64(body))
        exp = claims["exp"]
        named = claims["graph"]
        pay = claims["pay"]
        ref = claims.get("ref")
        turn = claims.get("turn")
    except binascii.Error, ValueError, KeyError, TypeError, AttributeError:
        return None
    if (
        not isinstance(exp, int)
        or not isinstance(named, str)
        or pay not in PAY_MODES
        or not (ref is None or isinstance(ref, str))
        or not (turn is None or isinstance(turn, str))
    ):
        return None
    if graph is not None and named != graph:
        return None
    if exp <= (time.time() if now is None else now):
        return None
    return GrantClaims(
        thread_id=thread_id,
        user_identifier=user_identifier,
        graph=named,
        pay=pay,
        ref=ref,
        expires_at=exp,
        turn=turn,
    )
