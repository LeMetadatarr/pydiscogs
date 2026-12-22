"""Cut dumps, a refused API call and PYDISCOGS_ANON. All data is invented."""
import gzip
import json
import random
import socketserver
import threading
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler

import pytest
import requests

import pydiscogs
from pydiscogs import bulk, dataset, live, transport

KEY = "data/2000/discogs_20000101_labels.xml.gz"
_rng = random.Random(0)
XML = ("<labels>" + "".join(
    f"<label><id>{i}</id><name>Invented {_rng.getrandbits(64):x}</name></label>"
    for i in range(1, 2001)) + "</labels>").encode()
DUMP = gzip.compress(XML)


class _Body:
    def __init__(self, data):
        self.data = data

    def iter_content(self, size):
        for i in range(0, len(self.data), 512):
            yield self.data[i:i + 512]

    def close(self):
        pass


@pytest.fixture
def served(monkeypatch, tmp_path):
    monkeypatch.setenv("PYDISCOGS_CACHE", str(tmp_path / "cache"))

    def install(data):
        monkeypatch.setattr(transport, "open_stream", lambda key: _Body(data))
    return install


CUTS = {
    "half": DUMP[:len(DUMP) // 2],
    "trailer missing": DUMP[:-4],
    "nothing": b"",
    "header only": DUMP[:10],
}


@pytest.mark.parametrize("data", CUTS.values(), ids=CUTS.keys())
def test_cut_stream_raises(served, data):
    served(data)
    with pytest.raises(EOFError):
        list(pydiscogs.stream(KEY))


def test_whole_dump_of_two_members_with_padding(served):
    cut = XML.index(b"<label><id>1000<")
    served(gzip.compress(XML[:cut]) + gzip.compress(XML[cut:]) + b"\0" * 700)
    assert [r.id for r in pydiscogs.stream(KEY)] == list(range(1, 2001))


def test_limit_reached_before_the_cut_does_not_raise(served):
    served(DUMP[:len(DUMP) // 2])
    assert [r.id for r in pydiscogs.stream(KEY, limit=3)] == [1, 2, 3]


def test_whole_gzip_of_cut_xml_raises(served):
    served(gzip.compress(XML[:len(XML) // 2]))
    with pytest.raises(ET.ParseError):
        list(pydiscogs.stream(KEY))


@pytest.mark.parametrize("data", CUTS.values(), ids=CUTS.keys())
def test_cut_download_leaves_no_file(served, tmp_path, data):
    served(data)
    with pytest.raises(EOFError):
        pydiscogs.download(KEY)
    assert list((tmp_path / "cache").iterdir()) == []


def test_whole_download_is_the_bytes_of_the_server(served):
    served(DUMP)
    with open(pydiscogs.download(KEY), "rb") as fh:
        assert fh.read() == DUMP


def test_cut_export_keeps_the_earlier_file(served, tmp_path, monkeypatch):
    served(DUMP[:len(DUMP) // 2])
    monkeypatch.setattr(bulk, "resolve", lambda name: bulk.Dump(KEY, "labels", "20000101"))
    out = tmp_path / "labels.jsonl"
    out.write_text("earlier export\n")
    with pytest.raises(EOFError):
        dataset.export_jsonl("labels", str(out))
    assert out.read_text() == "earlier export\n"
    assert [p.name for p in tmp_path.iterdir() if p.suffix == ".part"] == []


def test_cut_local_export_leaves_no_file(tmp_path):
    cut = tmp_path / "cut.xml.gz"
    cut.write_bytes(DUMP[:len(DUMP) // 2])
    with pytest.raises(EOFError):
        dataset.export_jsonl("labels", str(tmp_path / "out.jsonl"), local=str(cut))
    assert [p.name for p in tmp_path.iterdir()] == ["cut.xml.gz"]


class _Answer:
    def __init__(self, status):
        self.status = status

    def get(self, url, **kwargs):
        resp = requests.Response()
        resp.status_code, resp.url, resp._content = self.status, url, b"{}"
        return resp


@pytest.fixture
def api_answers(monkeypatch):
    def install(status):
        monkeypatch.setattr(live, "_session", _Answer(status))
    monkeypatch.setattr(live, "_REQUEST_DELAY", 0.0)
    monkeypatch.delenv("DISCOGS_TOKEN", raising=False)
    return install


def test_401_says_how_to_get_a_token(api_answers):
    api_answers(401)
    with pytest.raises(pydiscogs.DiscogsAuthError) as err:
        pydiscogs.get_release(1, token="invented-secret")
    assert "DISCOGS_TOKEN" in str(err.value)
    assert "https://www.discogs.com/settings/developers" in str(err.value)
    assert "invented-secret" not in str(err.value)
    assert err.value.response.status_code == 401
    assert isinstance(err.value, requests.HTTPError)


def test_404_is_not_an_auth_error(api_answers):
    api_answers(404)
    with pytest.raises(requests.HTTPError) as err:
        pydiscogs.get_release(1)
    assert type(err.value) is requests.HTTPError


class _Proxy(BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        self.seen.append((self.path, self.headers.get("User-Agent")))
        body = json.dumps({"id": 7}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def local_proxy(monkeypatch):
    """A local HTTP proxy stands in for the list of public proxies."""
    from anon_requests import proxy as anon_proxy

    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Proxy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d" % server.server_address[1]

    class Provider:
        used_proxies = []

        def __init__(self, **kwargs):
            pass

        def validate(self):
            pass

        def remove_bad_proxies(self):
            pass

        def get(self, **kwargs):
            return {"urls": {"http": url, "https": url}}

    _Proxy.seen.clear()
    monkeypatch.setattr(anon_proxy, "ProxyLeech", Provider)
    monkeypatch.setenv("PYDISCOGS_ANON", "1")
    for var in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(var, raising=False)
    yield
    server.shutdown()
    server.server_close()


def test_anon_sends_live_calls_through_a_proxy(local_proxy, monkeypatch):
    monkeypatch.setattr(live, "API_BASE", "http://api.invalid")
    monkeypatch.setattr(live, "_session", None)
    monkeypatch.setattr(live, "_REQUEST_DELAY", 0.0)
    assert pydiscogs.get_artist(7).id == 7
    assert _Proxy.seen == [("http://api.invalid/artists/7", live._USER_AGENT)]


def test_anon_sends_dump_calls_through_a_proxy(local_proxy, monkeypatch):
    monkeypatch.setattr(transport, "BASE_URL", "http://dumps.invalid/")
    monkeypatch.setattr(transport, "_session", None)
    monkeypatch.setattr(transport, "_force_requests", False)
    transport.get()
    assert [path for path, _ in _Proxy.seen] == ["http://dumps.invalid/"]


def test_anon_without_the_extra_raises(monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "anon_requests", None)
    monkeypatch.setenv("PYDISCOGS_ANON", "1")
    monkeypatch.setattr(transport, "_session", None)
    with pytest.raises(ImportError, match="anon"):
        transport.get_session()
