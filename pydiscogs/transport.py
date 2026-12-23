"""HTTP transport for the Discogs monthly data dumps.

Discogs publishes its monthly Release / Artist / Label / Master dumps behind a
Cloudflare-fronted directory index at ``https://data.discogs.com/``.  The index
is browsed with ``?prefix=data/<YYYY>/`` and individual objects are downloaded
with ``?download=data/<YYYY>/<file>``.  No API key is required; the data is
released under CC0.

Because the index sits behind Cloudflare, this module routes traffic through
``unblock_requests.CloudflareSession`` (the org standard HTTP transport) for
consistent TLS/browser-header behaviour, with a plain ``requests`` fallback for
offline / test environments.

The dump objects are multi-GB gzip files.  This transport never buffers a whole
object: :func:`open_stream` returns a streaming ``Response`` whose body is read
in chunks by the bulk parser, so a caller can stop after the first N records
without pulling the entire file.
"""
from __future__ import annotations

import os
import time
from typing import Any, Callable, Dict, Optional

import requests

from pydiscogs.errors import refused, send

# Cloudflare-fronted directory index + download front for the dumps bucket.
BASE_URL = "https://data.discogs.com/"

# The underlying public S3 bucket (object GETs only; anonymous listing is
# disabled, which is why the index above is used instead).
BUCKET_URL = "https://discogs-data-dumps.s3.us-west-2.amazonaws.com/"

# The gated Discogs REST API (token required) — see ids.py / docs for the
# optional supplement path. Not used by the dump pipeline.
API_URL = "https://api.discogs.com"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"
    ),
    "Accept": "*/*",
}

#: Proxies tried for one request with ``PYDISCOGS_ANON``.
PROXY_TRIES = 10

_session: Optional[Any] = None
_last_request: float = 0.0
_min_delay: float = 0.5
_force_requests: bool = False


def set_delay(seconds: float) -> None:
    """Set the minimum delay between HTTP requests (default: 0.5 s)."""
    global _min_delay
    _min_delay = max(0.0, seconds)


def use_requests(enabled: bool = True) -> None:
    """Force the plain ``requests`` backend instead of ``CloudflareSession``.

    Useful for offline tests, where no Cloudflare bypass is needed and the
    network is mocked. Resets any existing session.
    """
    global _force_requests
    _force_requests = enabled
    reset_session()


class _ProxiedSession:
    """``RotatingProxySession`` with a limit: its own ``get`` retries for ever."""

    def __init__(self, build: Callable[[], Any]) -> None:
        from anon_requests import ProxyType, RotatingProxySession

        try:
            self.rotator = RotatingProxySession(
                proxy_type=ProxyType.SOCKS5, validate=True, session_factory=build)
        except Exception as exc:
            raise requests.exceptions.ProxyError("no proxy worked: none found") from exc

    def get(self, url: str, **kwargs: Any) -> Any:
        kwargs.setdefault("timeout", 30)
        error: Optional[Exception] = None
        for _ in range(PROXY_TRIES):
            try:
                self.rotator.rotate()
                return self.rotator.session.get(url, **kwargs)
            except Exception as exc:  # any failure of one proxy
                error = exc
        raise requests.exceptions.ProxyError(
            f"no proxy worked in {PROXY_TRIES} tries: {error!r}") from error


def new_session(headers: Dict[str, str], plain: bool = False) -> Any:
    """Build a session with ``headers``.

    With ``PYDISCOGS_ANON`` set, each request goes through another proxy.

    Args:
        headers: Headers of every request.
        plain: Use ``requests`` instead of ``CloudflareSession``.

    Raises:
        ImportError: ``PYDISCOGS_ANON`` is set and the ``anon`` extra is missing.
        requests.exceptions.ProxyError: no proxy worked (also from ``get``).
    """
    factory = requests.Session
    if not plain:
        try:
            from unblock_requests import CloudflareSession
        except ImportError:
            pass
        else:
            class factory(CloudflareSession):
                def request(self, method: str, url: str, **kwargs: Any) -> Any:
                    # CloudflareSession reads the whole body before it returns;
                    # a dump is gigabytes.
                    if kwargs.get("stream"):
                        return requests.Session.request(self, method, url, **kwargs)
                    return super().request(method, url, **kwargs)

    def build() -> Any:
        session = factory()
        session.headers.update(headers)
        return session

    if not os.environ.get("PYDISCOGS_ANON"):
        return build()
    try:
        return _ProxiedSession(build)
    except ImportError as exc:
        raise ImportError(
            "PYDISCOGS_ANON needs the 'anon' extra: anon_requests>=1.0.0a5") from exc


def get_session() -> Any:
    global _session
    if _session is None:
        _session = new_session(_HEADERS, plain=_force_requests)
    return _session


def reset_session() -> None:
    """Force a new HTTP session on the next request."""
    global _session
    _session = None


def _throttle() -> None:
    global _last_request
    elapsed = time.time() - _last_request
    if elapsed < _min_delay:
        time.sleep(_min_delay - elapsed)
    _last_request = time.time()


def get(path: str = "", params: Optional[Dict[str, Any]] = None, **kwargs) -> Any:
    """GET ``BASE_URL`` (optionally a sub-path) and return the ``Response``.

    Args:
        path: Path appended to :data:`BASE_URL` (usually empty — the index is
            driven entirely by query params).
        params: Query parameters, e.g. ``{"prefix": "data/2025/"}``.
        **kwargs: Passed through to ``Session.get`` (``stream``, ``headers`` ...).
    """
    _throttle()
    url = BASE_URL + path.lstrip("/")
    what = f"GET {url}"
    resp = send(what, lambda: get_session().get(url, params=params, **kwargs))
    if not resp.ok:
        raise refused(what, resp, item=False)
    return resp


def open_stream(download_key: str, timeout: int = 120) -> Any:
    """Open a streaming GET on a dump object and return the raw ``Response``.

    The caller is responsible for closing the response. The body is *not*
    consumed here — use ``Response.iter_content`` to read it incrementally.

    Args:
        download_key: The object key, e.g.
            ``"data/2025/discogs_20250101_labels.xml.gz"``.
        timeout: Connect/read timeout in seconds.
    """
    _throttle()
    what = f"GET the dump {download_key}"
    resp = send(what, lambda: get_session().get(
        BASE_URL, params={"download": download_key}, stream=True, timeout=timeout), item=True)
    if not resp.ok:
        raise refused(what, resp, item=True)
    return resp
