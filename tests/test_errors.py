"""The contract classes, each also the error that a caller caught before."""
import gzip
import pickle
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
