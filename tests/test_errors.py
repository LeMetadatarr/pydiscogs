"""The contract classes, each also the error that a caller caught before."""
import copy
import gzip
import pickle
import traceback
import xml.etree.ElementTree as ET
import zlib

import pytest
import requests

import pydiscogs
from pydiscogs import bulk, errors, live, transport

KEY = "data/2025/discogs_20250101_labels.xml.gz"
XML = b"<labels><label><id>1</id><name>a</name></label></labels>"


def reply(status=200, body=b'{"id": 1}', headers=None):
    resp = requests.Response()
    resp.status_code = status
    resp.headers.update(headers or {})
    resp._content, resp._content_consumed = body, True
    return resp


class Session:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.timeouts = []

    def get(self, url, **kwargs):
        self.timeouts.append(kwargs.get("timeout"))
        answer = self.answers[min(len(self.timeouts), len(self.answers)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def waits(monkeypatch):
    slept = []
    monkeypatch.setattr("time.sleep", slept.append)
    monkeypatch.setattr(live, "_REQUEST_DELAY", 0.0)
    return slept


@pytest.fixture
def site(monkeypatch, waits):
    def install(*answers):
        session = Session(*answers)
        monkeypatch.setattr(live, "_session", session)
        monkeypatch.setattr(transport, "_session", session)
        return session
    return install


CALLS = {
    "get": lambda: pydiscogs.get_release(1, token="x"),
    "search": lambda: pydiscogs.search("x", token="x"),
    "index": lambda: pydiscogs.list_dumps(year=2025),
    "stream": lambda: list(pydiscogs.stream(KEY)),
}


def raised(call):
    with pytest.raises(pydiscogs.DiscogsError) as err:
        CALLS[call]()
    return err.value


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("status", [500, 502, 429])
def test_an_outage_is_unavailable(site, call, status):
    answer = reply(status, headers={"Retry-After": "120"})
    site(answer)
    error = raised(call)
    assert isinstance(error, errors.Unavailable) and isinstance(error, requests.HTTPError)
    assert not isinstance(error, errors.NotFound)
    assert error.response is answer
    assert (error.status, error.retry_after) == (status, 120.0 if status == 429 else None)


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("status", [403, 404])
def test_a_block_page_is_unavailable(site, call, status):
    site(reply(status, b"<html>", {"Content-Type": "text/html"}))
    error = raised(call)
    assert isinstance(error, errors.Unavailable) and error.status == status
    assert not isinstance(error, (errors.NotFound, errors.AccessDenied))


@pytest.mark.parametrize("call, kind", [
    ("get", "NotFound"), ("stream", "NotFound"),
    ("search", "Unavailable"), ("index", "Unavailable"),
])
def test_only_a_missing_item_is_not_found(site, call, kind):
    site(reply(404))
    error = raised(call)
    assert isinstance(error, getattr(errors, kind)) and isinstance(error, requests.HTTPError)
    assert isinstance(error, errors.NotFound) == (kind == "NotFound")


@pytest.mark.parametrize("status, kind", [(401, "DiscogsAuthError"), (403, "AccessDenied")])
def test_a_refusal(site, status, kind):
    site(reply(status))
    error = raised("get")
    assert isinstance(error, getattr(errors, kind))
    assert isinstance(error, errors.AccessDenied) and isinstance(error, requests.HTTPError)


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("cause", [
    requests.ConnectionError, requests.ConnectTimeout, requests.ReadTimeout,
    requests.exceptions.ProxyError, RuntimeError,
])
def test_no_reply_is_still_that_error(site, call, cause):
    first = cause("bot challenge served")
    site(first)
    error = raised(call)
    assert isinstance(error, errors.Unavailable) and isinstance(error, cause)
    assert error.__cause__ is first and error.status is None
    assert "bot challenge served" in str(error)
    assert type(pickle.loads(pickle.dumps(error))) is type(error)


@pytest.mark.parametrize("body, cause", [
    (gzip.compress(XML)[:-4], EOFError),
    (gzip.compress(XML[:-9]), EOFError),
    (b"\x1f\x8b\x08\x00" + b"\xff" * 20, zlib.error),
    (gzip.compress(b"<labels><label></id></labels>"), ET.ParseError),
])
def test_a_bad_dump(site, tmp_path, body, cause):
    kind = errors.Unavailable if cause is EOFError else errors.UnreadableReply
    answer = reply()
    answer._content = body
    site(answer)
    assert isinstance(raised("stream"), (kind,))
    assert isinstance(raised("stream"), cause)
    (tmp_path / "x.xml.gz").write_bytes(body)
    with pytest.raises(cause) as err:
        list(bulk.stream_local(str(tmp_path / "x.xml.gz"), "labels"))
    assert isinstance(err.value, kind)


@pytest.mark.parametrize("call", ["get", "search"])
def test_a_reply_that_is_not_json(site, call):
    site(reply(body=b"<html>"))
    error = raised(call)
    assert isinstance(error, errors.UnreadableReply)
    assert isinstance(error, requests.JSONDecodeError)


@pytest.mark.parametrize("call", [lambda: pydiscogs.latest_dump("labels", 2025),
                                  lambda: pydiscogs.list_dumps()])
def test_an_index_without_the_dumps(site, call):
    site(reply(body=b"<html></html>"))
    with pytest.raises(errors.UnreadableReply) as err:
        call()
    assert isinstance(err.value, RuntimeError)


@pytest.mark.parametrize("header, asked", [("7", [7.0]), (None, [5.0]), ("60", [60.0])])
def test_a_429_waits_for_retry_after(site, waits, header, asked):
    site(reply(429, headers={"Retry-After": header} if header else {}), reply())
    assert pydiscogs.get_release(1, token="x").id == 1
    assert waits == asked


def test_a_long_retry_after_is_not_waited_for(site, waits):
    session = site(reply(429, headers={"Retry-After": "61"}))
    assert raised("get").retry_after == 61.0
    assert (len(session.timeouts), waits) == (1, [])


@pytest.mark.parametrize("call", [
    lambda **k: pydiscogs.get_artist(1, **k), lambda **k: pydiscogs.get_release(1, **k),
    lambda **k: pydiscogs.get_master(1, **k), lambda **k: pydiscogs.get_label(1, **k),
    lambda **k: pydiscogs.search("x", **k), lambda **k: list(pydiscogs.search_iter("x", **k)),
])
def test_the_caller_sets_the_time_limit(site, call):
    body = b'{"id": 1, "results": [], "pagination": {}}'
    for given, sent in (({}, 30), ({"timeout": 3}, 3)):
        session = site(reply(body=body))
        call(token="x", **given)
        assert session.timeouts == [sent]


@pytest.mark.parametrize("kind, old, text", [
    ("ParseError", ET.ParseError, "mismatched tag: line 1"),
    ("zlib.error", zlib.error, "incorrect header check"),
    ("BadGzipFile", gzip.BadGzipFile, "Not a gzipped file")])
def test_a_damaged_dump_error_keeps_its_text_through_copy_and_pickle(tmp_path, kind, old, text):
    with pytest.raises(errors.UnreadableReply) as err:
        if kind == "ParseError":
            list(bulk.stream_local(_gz(tmp_path, b"<labels><label></x></labels>"), "labels"))
        elif kind == "zlib.error":
            list(bulk._inflate(iter([b"not gzip at all"])))
        else:
            (tmp_path / "bad.gz").write_bytes(b"not gzip at all")
            list(bulk.stream_local(str(tmp_path / "bad.gz"), "labels"))
    error = err.value
    assert isinstance(error, old) and text in str(error)
    for other in (pickle.loads(pickle.dumps(error)), copy.copy(error), copy.deepcopy(error)):
        assert type(other) is type(error) and str(other) == str(error)


def _gz(tmp_path, xml):
    path = tmp_path / "dump.xml.gz"
    path.write_bytes(gzip.compress(xml))
    return str(path)


KINDS = [
    (errors.Unavailable, requests.ConnectionError), (errors.Unavailable, requests.Timeout),
    (errors.Unavailable, requests.HTTPError), (errors.Unavailable, requests.exceptions.ProxyError),
    (errors.Unavailable, requests.exceptions.ChunkedEncodingError),
    (errors.DiscogsError, requests.exceptions.InvalidHeader), (errors.Unavailable, RuntimeError),
    (errors.Unavailable, EOFError), (errors.UnreadableReply, zlib.error),
    (errors.UnreadableReply, gzip.BadGzipFile), (errors.UnreadableReply, ET.ParseError),
    (errors.UnreadableReply, requests.exceptions.ContentDecodingError), (errors.UnreadableReply, OverflowError),
    (errors.UnreadableReply, RecursionError), (errors.UnreadableReply, requests.JSONDecodeError),
]


@pytest.mark.parametrize("make", [
    *(pytest.param(errors.also(kind, old), id=f"{kind.__name__}-{old.__name__}") for kind, old in KINDS),
    errors.NotFound, errors.Unavailable, errors.AccessDenied, errors.DiscogsAuthError, errors.UnreadableReply,
])
def test_every_error_keeps_its_text_through_copy_and_pickle(make):
    args = ("the message", "doc", 0) if issubclass(make, requests.JSONDecodeError) else ("the message",)
    error = make(*args)
    assert "the message" in str(error) and error.args
    for other in (pickle.loads(pickle.dumps(error)), copy.copy(error), copy.deepcopy(error)):
        assert (type(other), str(other), other.args) == (make, str(error), error.args)


class AnySession:
    """A transport that quotes the headers in its own error, as ``curl_cffi`` does."""

    def get(self, url, **kwargs):
        raise ValueError(f"bad header: {kwargs['headers']}")


@pytest.mark.parametrize("session", [requests.Session, AnySession])
@pytest.mark.parametrize("token", ["s3cretvalue\n", " s3cret\nvalue", "s3cret'value\n"])
def test_a_token_that_no_header_can_hold_is_masked(monkeypatch, waits, token, session):
    monkeypatch.setattr(live, "_session", session())
    with pytest.raises(errors.DiscogsError) as err:
        pydiscogs.get_release(1, token=token)
    assert isinstance(err.value, requests.exceptions.InvalidHeader)
    assert not isinstance(err.value, errors.Unavailable)
    shown = "".join(traceback.format_exception(type(err.value), err.value, err.value.__traceback__))
    assert "s3cret" not in shown and "token=***" in shown


@pytest.mark.parametrize("body", [b'{"id": ' + b"9" * 5000 + b"}", b"[" * 100000 + b"]" * 100000],
                         ids=["digits", "nesting"])
def test_a_reply_that_python_cannot_hold_is_unreadable(site, body):
    site(reply(body=body))
    error = raised("get")
    assert isinstance(error, errors.UnreadableReply) and isinstance(error, ValueError)


def test_a_number_of_a_dump_that_python_cannot_hold_is_unreadable(tmp_path):
    xml = b"<labels><label><id>" + b"9" * 5000 + b"</id></label></labels>"
    with pytest.raises(errors.UnreadableReply) as err:
        list(bulk.stream_local(_gz(tmp_path, xml), "labels"))
    assert isinstance(err.value, OverflowError)


@pytest.mark.parametrize("call", ["stream", "download"])
def test_a_body_that_cannot_be_decoded_is_unreadable(site, monkeypatch, tmp_path, call):
    monkeypatch.setenv("PYDISCOGS_CACHE", str(tmp_path))

    def body(*a, **kw):
        yield gzip.compress(b"<labels>")[:12]
        raise requests.exceptions.ContentDecodingError("bad encoding")

    answer = reply()
    answer.iter_content = body
    site(answer)
    with pytest.raises(errors.UnreadableReply) as err:
        list(pydiscogs.stream(KEY)) if call == "stream" else pydiscogs.download(KEY)
    assert isinstance(err.value, requests.exceptions.ContentDecodingError)
    assert not list(tmp_path.iterdir())


def test_a_reply_nested_too_deeply_is_still_a_recursion_error(site):
    def too_deep():  # the depth that raises differs between Python versions
        raise RecursionError("maximum recursion depth exceeded")

    answer = reply()
    answer.json = too_deep
    site(answer)
    assert isinstance(raised("get"), RecursionError)


def hooked(status, headers=None):
    """The error that a ``raise_for_status`` hook of a session raises, with its reply."""
    return requests.HTTPError(f"{status} from the hook", response=reply(status, headers=headers))


@pytest.mark.parametrize("call", ["get", "index"])
def test_an_error_with_a_reply_keeps_its_status(site, call):
    answer = hooked(429, {"Retry-After": "7"})
    site(answer)
    exc = raised(call)
    assert (exc.status, exc.retry_after, exc.response) == (429, 7.0, answer.response)


def curl(name, *bases):
    """An error class as ``curl_cffi`` has it: not an error of ``requests``."""
    return type(name, bases or (Exception,), {"__module__": "curl_cffi.requests.exceptions"})


@pytest.mark.parametrize("name", ["ConnectionError", "Timeout"])
def test_an_error_of_curl_cffi_is_unavailable(site, name):
    kind = curl(name)
    site(kind("down"))
    exc = raised("get")
    assert isinstance(exc, errors.Unavailable) and isinstance(exc, kind) and exc.status is None


@pytest.mark.parametrize("kind", [requests.exceptions.InvalidURL, requests.exceptions.InvalidSchema,
                                  curl("InvalidURL")])
def test_a_malformed_address_is_no_outage(site, kind):
    site(kind("bad"))
    exc = raised("get")
    assert isinstance(exc, kind) and not isinstance(exc, errors.Unavailable)


def test_a_retry_after_that_is_no_number(site):
    site(reply(503, headers={"Retry-After": "\u00b2"}))
    assert raised("get").retry_after is None


class NeedsTwo(requests.RequestException):
    def __init__(self, host, port):
        super().__init__(f"{host}:{port}")
        self.host, self.port = host, port


def test_an_error_class_that_needs_more_than_a_message_is_carried(site):
    site(NeedsTwo("h", 1))
    exc = raised("get")
    for other in (exc, pickle.loads(pickle.dumps(exc)), copy.deepcopy(exc)):
        assert isinstance(other, errors.Unavailable) and (other.host, other.port) == ("h", 1)


def test_a_function_without_a_time_limit_still_works(monkeypatch):
    """A patch or a wrapper written without the argument."""
    pages = [[{"id": 1}], []]

    def search(query="", page=1, per_page=50, type=None, title=None, artist=None, label=None, genre=None,
               style=None, country=None, year=None, format=None, token=None):
        return {"results": pages[page - 1], "pagination": {"pages": 2}}

    def api_get(path, params=None, token=None, fields=None):
        raise LookupError(path)

    monkeypatch.setattr(live, "search", search)
    assert list(live.search_iter("x")) == [{"id": 1}]
    monkeypatch.setattr(live, "_api_get", api_get)
    for get in (live.get_artist, live.get_release, live.get_master, live.get_label):
        with pytest.raises(LookupError):
            get(1)


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("status, kind", [(401, errors.DiscogsAuthError), (403, errors.AccessDenied)])
def test_a_refusal_of_a_hook_is_no_outage(site, call, status, kind):
    answer = hooked(status)
    site(answer)
    error = raised(call)
    assert isinstance(error, kind) and isinstance(error, requests.HTTPError)
    assert isinstance(error, errors.Unavailable)  # a hook error was caught as this
    assert error.response is answer.response and error.status == status
    assert type(copy.deepcopy(error)) is type(error)
    assert type(pickle.loads(pickle.dumps(error))) is type(error)


@pytest.mark.parametrize("call, kind", [("get", errors.NotFound), ("stream", errors.NotFound),
                                        ("search", errors.Unavailable), ("index", errors.Unavailable)])
def test_a_404_of_a_hook_is_not_found_for_one_item(site, call, kind):
    site(hooked(404))
    error = raised(call)
    assert type(error).__name__ == kind.__name__ and isinstance(error, errors.Unavailable)


@pytest.mark.parametrize("status", [403, 404])
def test_a_block_page_of_a_hook_is_unavailable(site, status):
    site(hooked(status, {"Content-Type": "text/html"}))
    assert isinstance(raised("get"), errors.Unavailable)


@pytest.mark.parametrize("call", ["get", "index"])
def test_a_redirect_that_does_not_end_keeps_its_status(site, call):
    site(requests.TooManyRedirects("30 redirects", response=reply(302)))
    error = raised(call)
    assert isinstance(error, errors.Unavailable) and error.status == 302
