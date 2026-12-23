# Errors
<!-- agent-hint
covers: the error classes of the live API and the dumps, and which except catches each
source: pydiscogs/errors.py
generated: no
verify: python -m pytest tests/test_errors.py
see: live-api.md, dumps.md
-->

A failed call raises one of these classes. All of them are subclasses of `DiscogsError`. You can import them from `pydiscogs.errors`, and from `pydiscogs`.

| Class | When | Attributes | Also caught as |
| :--- | :--- | :--- | :--- |
| `NotFound` | 404 for one item: `get_artist`, `get_release`, `get_master`, `get_label` or a dump file | `response` | `requests.HTTPError` |
| `Unavailable` | No usable answer: time limit, connection, 429, 5xx, a block page, a bot challenge, a cut dump, or 404 for a search or the dump index | `status` (HTTP status or `None`), `retry_after` (seconds or `None`), `response` | `requests.RequestException`, and the class in the next table |
| `AccessDenied` | 403 that is not a block page | `response` | `requests.HTTPError` |
| `DiscogsAuthError` | 401 of the API, or of a `raise_for_status` hook. The dump index and a dump file give `Unavailable` for a 401 without a hook. A subclass of `AccessDenied` | `response` | `requests.HTTPError` |
| `UnreadableReply` | The reply or the dump has another layout, or is damaged | | `ValueError`, `RuntimeError`, and the error of the parser |

An `Unavailable` is also the error that describes the failure:

| Failure | Also a |
| :--- | :--- |
| HTTP error status | `requests.HTTPError` |
| No connection, or no proxy | `requests.ConnectionError`, or its subclass such as `ProxyError` |
| Time limit | `requests.Timeout`, as `ConnectTimeout` or `ReadTimeout` |
| Bot challenge | `RuntimeError` |
| Cut dump | `EOFError` |

With `curl_cffi` installed, a refused, reset or cut connection, a DNS failure or a redirect loop raises an `Unavailable` that is also the class of `curl_cffi`, not a `requests` error.

A malformed address or header is a fault of the caller, not an outage: the call raises the class of `requests` or of `curl_cffi`, which is also a `DiscogsError`. An error that a `raise_for_status` hook raises with its reply has the class of the table above: `DiscogsAuthError` for 401, `AccessDenied` for 403, `NotFound` for the 404 of one item. Such a hook error is also an `Unavailable`. An error with a 3xx reply, such as `TooManyRedirects`, keeps its status.

For an `UnreadableReply` the parser error is `requests.JSONDecodeError`, `zlib.error`, `gzip.BadGzipFile`, `xml.etree.ElementTree.ParseError` or `requests.exceptions.ContentDecodingError`. A number that Python cannot hold is an `OverflowError` in a dump and a `ValueError` in an API reply. A reply that is nested too deeply is also a `RecursionError`.

```python
from pydiscogs import DiscogsError, NotFound, Unavailable, get_release

try:
    release = get_release(1, timeout=5)
except NotFound:
    print("no such release")
except Unavailable as exc:
    print("no answer:", exc.status, exc.retry_after)
except DiscogsError as exc:
    print("failed:", exc)
```

A wrong argument raises `ValueError` or `KeyError`. A missing extra raises `ImportError`.

## Time limit and HTTP 429

`get_artist`, `get_release`, `get_master`, `get_label`, `search` and `search_iter` take `timeout`, the time limit of one request in seconds, 30 by default.

After a 429 the client waits for `Retry-After`, or 5 seconds without it, and sends the request one more time. When `Retry-After` is more than 60 seconds, the call raises `Unavailable` at once.

---
[Home](../README.md) · [Index](index.md)
