"""The errors of this package. A message names the operation and holds no token.

Each class is also the error of ``requests`` or of the parser that describes the
failure, so an ``except`` for that error still catches it.
"""
from __future__ import annotations

import re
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


def _restore(kind: type, error: type, args: tuple) -> BaseException:
    """An unpickled or copied error of the class that :func:`also` makes."""
    cls = also(kind, error)
    # the class that fixes the memory layout: the OSError one of Unavailable, else the parser's
    exc = (cls if issubclass(kind, Unavailable) else error).__new__(cls, *args)
    # the parser error's own constructor sets what str() reads; a JSON error
    # needs the document for it and has its text in args
    if issubclass(kind, UnreadableReply) and not issubclass(error, ValueError):
        error.__init__(exc, *args)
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
    if header.isdigit():
        return float(header)
    try:
        when = parsedate_to_datetime(header)
    except ValueError:
        return None
    return max(0.0, when.timestamp() - time.time())


def send(what: str, request: Callable[[], Any]) -> Any:
    """The reply of *request*, or :class:`Unavailable` when there is none."""
    try:
        return request()
    except requests.exceptions.InvalidHeader as exc:  # its text quotes the header
        exc.args = (re.sub(r"(Discogs token=).*", r"\1***", str(exc), flags=re.S),)
        raise also(Unavailable, type(exc))(f"{what}: {exc}") from exc
    except requests.RequestException as exc:
        raise also(Unavailable, type(exc))(
            f"{what}: {exc}", request=exc.request, response=exc.response) from exc
    except RuntimeError as exc:  # a bot challenge
        raise also(Unavailable, type(exc))(f"{what}: {exc}") from exc


def refused(what: str, response: Any, *, item: bool) -> DiscogsError:
    """The error for a reply with an HTTP error status.

    A 404 is :class:`NotFound` only for the address of one *item*.
    """
    status = response.status_code
    message = f"{what}: HTTP {status}"
    block_page = "html" in response.headers.get("Content-Type", "")
    if status == 404 and item and not block_page:
        return NotFound(message, response=response)
    if status == 403 and not block_page:
        return AccessDenied(message, response=response)
    return also(Unavailable, requests.HTTPError)(
        message, status=status, response=response,
        retry_after=retry_after_seconds(response) if status in (429, 503) else None)
