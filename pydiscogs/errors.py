"""The errors of this package. A message names the operation and holds no token.

Each class is also the error of ``requests`` or of the parser that describes the
failure, so an ``except`` for that error still catches it.
"""
from __future__ import annotations

import time
from email.utils import parsedate_to_datetime
from functools import lru_cache
from typing import Any, Callable, Optional

import requests


class DiscogsError(Exception):
    """Base class of every error that this package raises."""


class NotFound(DiscogsError, requests.HTTPError):
    """Discogs answered that the item does not exist."""


class Unavailable(DiscogsError, requests.RequestException):
    """No usable answer: time limit, connection, 429, 5xx, a block page or a
    cut dump."""

    def __init__(self, message: str, *, status: Optional[int] = None,
                 retry_after: Optional[float] = None, **kwargs) -> None:
        super().__init__(message, **kwargs)
        self.status = status
        self.retry_after = retry_after


class AccessDenied(DiscogsError, requests.HTTPError):
    """HTTP 401 or 403 without a block page."""


class DiscogsAuthError(AccessDenied):
    """The API answered 401: the token is missing or not valid."""


class UnreadableReply(DiscogsError, ValueError, RuntimeError):
    """The reply does not hold what Discogs always sends."""


# The errors of a ``raise_for_status`` hook: ``except Unavailable`` caught such
# an error before, so each is also an :class:`Unavailable`.
class _HookNotFound(NotFound, Unavailable):
    pass


class _HookAccessDenied(AccessDenied, Unavailable):
    pass


class _HookAuthError(DiscogsAuthError, Unavailable):
    pass


_HOOK_KINDS = {NotFound: _HookNotFound, AccessDenied: _HookAccessDenied, DiscogsAuthError: _HookAuthError}
for _public, _hook in _HOOK_KINDS.items():
    _hook.__name__ = _public.__name__


def _restore(kind: type, error: type, args: tuple) -> BaseException:
    """An unpickled or copied error of the class that :func:`also` makes."""
    cls = also(kind, error)
    # the class that fixes the memory layout: the OSError one of Unavailable, else the parser's
    exc = (cls if issubclass(kind, Unavailable) else error).__new__(cls, *args)
    # the parser error's own constructor sets what str() reads; a JSON error
    # needs the document for it and has its text in args
    if issubclass(kind, UnreadableReply) and not issubclass(error, ValueError):
        error.__init__(exc, *args)
    exc.args = args
    return exc


@lru_cache(maxsize=None)
def also(kind: type, error: type) -> type:
    """*kind* as a subclass of *error* too, so ``except error`` catches it."""
    def reduce(self):
        return _restore, (kind, error, self.args), self.__dict__

    body = {"__reduce__": reduce}
    if issubclass(kind, UnreadableReply):  # not ValueError's, which leaves str() empty
        body["__init__"] = error.__init__
    return type(kind.__name__, (kind, error), body)


def retry_after_seconds(response: Any) -> Optional[float]:
    """The seconds that ``Retry-After`` asks for, given as a number or a date."""
    header = response.headers.get("Retry-After", "")
    if header.isdecimal():
        return float(header)
    try:
        when = parsedate_to_datetime(header)
    except ValueError:
        return None
    return max(0.0, when.timestamp() - time.time())


#: names, in ``requests`` and in ``curl_cffi``, of a fault of the caller
_CALLER_ERRORS = {"InvalidURL", "InvalidProxyURL", "InvalidSchema", "MissingSchema", "InvalidHeader", "URLRequired"}


def _kind_of(response: Any, *, item: bool) -> type:
    """The class that the status of a reply gives; ``item``: the address of one item."""
    status = getattr(response, "status_code", None)
    if status in (403, 404) and "html" not in response.headers.get("Content-Type", ""):
        if status == 403:
            return AccessDenied
        if item:
            return NotFound
    return Unavailable


def send(what: str, request: Callable[[], Any], *, item: bool = False) -> Any:
    """The reply of *request*, or :class:`Unavailable` when there is none. A
    malformed address or header raises a :class:`DiscogsError` that is not."""
    try:
        return request()
    except Exception as exc:
        names = {c.__name__ for c in type(exc).__mro__}
        curl = any(c.__module__.startswith("curl_cffi") for c in type(exc).__mro__)
        if not (curl or isinstance(exc, (requests.RequestException, RuntimeError))):
            raise
        raise _carried(what, exc, item=item, caller=bool(names & _CALLER_ERRORS)) from exc


def _carried(what: str, exc: BaseException, *, item: bool, caller: bool) -> DiscogsError:
    """*exc* as a class of this package, with its attributes. A reply that it
    carries, from a hook of the session, gives the status."""
    response = getattr(exc, "response", None)
    if caller:
        kind = DiscogsError
    elif getattr(response, "status_code", None) == 401:
        kind = DiscogsAuthError
    else:
        kind = _kind_of(response, item=item)
    cls = also(_HOOK_KINDS.get(kind, kind), type(exc))
    # no constructor runs: the one of the class of *exc* can need more than a message
    error = (OSError if issubclass(cls, OSError) else cls).__new__(cls)
    # the text of a header error quotes the header, token included
    error.args = (f"{what}: {type(exc).__name__ if 'Header' in type(exc).__name__ else exc}",)
    error.__dict__.update({**exc.__dict__, "response": response, "request": getattr(exc, "request", None)})
    if not caller:
        code = getattr(response, "status_code", None)
        error.status = code if code and code >= 300 else None  # below 300 the transfer failed
        error.retry_after = retry_after_seconds(response) if error.status in (429, 503) else None
    return error


def refused(what: str, response: Any, *, item: bool) -> DiscogsError:
    """The error for a reply with an HTTP error status.

    A 404 is :class:`NotFound` only for the address of one *item*.
    """
    status = response.status_code
    message = f"{what}: HTTP {status}"
    kind = _kind_of(response, item=item)
    if kind is not Unavailable:
        return kind(message, response=response)
    return also(Unavailable, requests.HTTPError)(
        message, status=status, response=response,
        retry_after=retry_after_seconds(response) if status in (429, 503) else None)
