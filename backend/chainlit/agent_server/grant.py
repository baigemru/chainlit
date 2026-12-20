"""The run grant: what lets a run act in one thread, for one person, for a while.

An agent on the server calls back into the application -- an operation that
charges, draws a card, writes a file. The service token on that call says
"this is our server"; it does not say "this run may act for Alice in thread
T". A stolen token would otherwise be a key to every thread of every user, so
the engine mints a grant when it starts a run, puts it in the run's
``context``, and the application's receiving route checks it against the
``thread_id`` and ``user_identifier`` the call claims.

The format is the engine's, because the engine mints and the application
verifies, and two copies of one HMAC formula is exactly the drift this fork
refuses (one source, here; the application imports ``verify_grant``)::

    v1.<expires_at>.<b64url(graph)>.<b64url(hmac_sha256(secret, tid|user|graph|exp))>

The graph name travels in the clear so a verifier that serves several graphs
learns which one called without a second field; it is covered by the MAC, so
naming another graph does not verify. ``user_identifier`` may be ``None`` --
an application without a login -- and is signed as the empty string.

What it refuses to do: carry anything secret (it is readable by the server
and by whoever reads its logs), or verify without an expiry check.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from typing import Optional, Union

import msgspec

__all__ = ["GRANT_VERSION", "GrantClaims", "mint_grant", "verify_grant"]

GRANT_VERSION = "v1"


class GrantClaims(msgspec.Struct, frozen=True):
    """What a valid grant says. ``user_identifier`` is ``None`` for an anonymous run."""

    thread_id: str
    user_identifier: Optional[str]
    graph: str
    expires_at: int


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _key(secret: Union[str, bytes]) -> bytes:
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    if not key:
        # An empty key signs everything with a value anybody can compute.
        raise ValueError("a run grant needs a non-empty secret")
    return key


def _signature(
    key: bytes, thread_id: str, user_identifier: Optional[str], graph: str, exp: int
) -> bytes:
    message = f"{thread_id}|{user_identifier or ''}|{graph}|{exp}".encode()
    return hmac.new(key, message, hashlib.sha256).digest()


def mint_grant(
    secret: Union[str, bytes],
    *,
    thread_id: str,
    user_identifier: Optional[str],
    graph: str,
    ttl: float,
    now: Optional[float] = None,
) -> str:
    """A grant for ``graph`` to act in ``thread_id`` for ``user_identifier``, for ``ttl`` seconds.

    Raises:
        ValueError: an empty secret, or a non-positive ``ttl``.
    """
    if ttl <= 0:
        raise ValueError("a run grant needs a positive ttl")
    exp = int((time.time() if now is None else now) + ttl)
    signature = _signature(_key(secret), thread_id, user_identifier, graph, exp)
    return ".".join(
        (GRANT_VERSION, str(exp), _b64(graph.encode("utf-8")), _b64(signature))
    )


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
    in the claims. Never raises on a malformed token -- a forged header is an
    answer ("no"), not an error -- but does raise on an empty ``secret``,
    which is a misconfigured verifier and must not read as "every grant is
    invalid" in a log nobody reads.
    """
    key = _key(secret)
    if not token:
        return None
    parts = token.split(".")
    if len(parts) != 4 or parts[0] != GRANT_VERSION:
        return None
    try:
        exp = int(parts[1])
        named = _unb64(parts[2]).decode("utf-8")
        given = _unb64(parts[3])
    except ValueError, UnicodeDecodeError:
        return None
    if graph is not None and named != graph:
        return None
    expected = _signature(key, thread_id, user_identifier, named, exp)
    if not hmac.compare_digest(expected, given):
        return None
    if exp <= (time.time() if now is None else now):
        return None
    return GrantClaims(
        thread_id=thread_id,
        user_identifier=user_identifier,
        graph=named,
        expires_at=exp,
    )
