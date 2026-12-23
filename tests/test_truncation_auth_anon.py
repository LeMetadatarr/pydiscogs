"""Cut dumps, a refused API call and PYDISCOGS_ANON. All data is invented."""
import gzip
import json
import multiprocessing
import os
import random
import socketserver
import threading
import time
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
    with pytest.raises(EOFError):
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


def _leave_parts(target):
    """Files beside ``target``, each with its age in seconds: the name -> stays."""
    old, fresh = 2 * 3600, 60
    stays = {}
    for name, age, keep in [
        (f"{target.name}.{'a' * 32}.part", old, False),
        (f"{target.name}.{'b' * 32}.part", fresh, True),
        (f"other-{target.name}.{'c' * 32}.part", old, True),
        (f"{target.name}.mine.part", old, True),
    ]:
        file = target.with_name(name)
        file.write_bytes(b"cut")
        os.utime(file, (time.time() - age,) * 2)
        stays[name] = keep
    return stays


def test_download_removes_the_part_of_a_killed_download(served, tmp_path, caplog):
    served(DUMP)
    cache = tmp_path / "cache"
    cache.mkdir(exist_ok=True)
    stays = _leave_parts(cache / KEY.rsplit("/", 1)[-1])
    with caplog.at_level("INFO", logger="pydiscogs"):
        pydiscogs.download(KEY)
    left = {p.name for p in cache.iterdir()}
    assert {name: name in left for name in stays} == stays
    assert [r.getMessage().count("a" * 32) for r in caplog.records] == [1]


def test_export_removes_the_part_of_a_killed_export(tmp_path, caplog):
    dump = tmp_path / "whole.xml.gz"
    dump.write_bytes(DUMP)
    out = tmp_path / "labels.jsonl"
    stays = _leave_parts(out)
    with caplog.at_level("INFO", logger="pydiscogs"):
        assert dataset.export_jsonl("labels", str(out), local=str(dump), limit=3) == 3
    left = {p.name for p in tmp_path.iterdir()}
    assert {name: name in left for name in stays} == stays
    assert [r.getMessage().count("a" * 32) for r in caplog.records] == [1]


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
    assert not isinstance(err.value, pydiscogs.DiscogsAuthError)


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


class _Fetches:
    def __init__(self, data):
        self.data, self.count = data, 0

    def __call__(self, key):
        self.count += 1
        return _Body(self.data)


@pytest.fixture
def cached(monkeypatch, tmp_path):
    monkeypatch.setenv("PYDISCOGS_CACHE", str(tmp_path))
    fetches = _Fetches(DUMP)
    monkeypatch.setattr(transport, "open_stream", fetches)
    return tmp_path / KEY.rsplit("/", 1)[-1], fetches


@pytest.mark.parametrize("bad", [DUMP[:len(DUMP) // 2], b"", b"not a gzip file"],
                         ids=["cut", "empty", "garbage"])
def test_bad_cached_dump_is_fetched_again(cached, bad):
    path, fetches = cached
    path.write_bytes(bad)
    pydiscogs.download(KEY)
    assert (path.read_bytes(), fetches.count) == (DUMP, 1)


def test_cached_dump_is_checked_once(cached, monkeypatch):
    path, fetches = cached
    path.write_bytes(DUMP)
    checks = []
    inflate = bulk._inflate
    monkeypatch.setattr(bulk, "_inflate",
                        lambda chunks: checks.append(1) or inflate(chunks))
    pydiscogs.download(KEY)
    pydiscogs.download(KEY)
    assert (len(checks), fetches.count) == (1, 0)


def test_dump_cut_after_its_check_is_fetched_again(cached):
    path, fetches = cached
    pydiscogs.download(KEY)
    path.write_bytes(DUMP[:100])
    pydiscogs.download(KEY)
    assert (path.read_bytes(), fetches.count) == (DUMP, 2)


@pytest.fixture
def guard():
    """Fail instead of hanging if a request does not end."""
    import signal

    def ring(signum, frame):
        raise BaseException("the request did not end")

    old = signal.signal(signal.SIGALRM, ring)
    signal.alarm(20)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, old)


def _proxies(monkeypatch, url):
    """Make ``url`` the only public proxy; ``None`` means that there is none."""
    from anon_requests import NoMoreProxies, proxy as anon_proxy

    asked = []

    class Provider:
        used_proxies = []

        def __init__(self, **kwargs):
            pass

        def validate(self):
            pass

        def remove_bad_proxies(self):
            pass

        def get(self, **kwargs):
            asked.append(1)
            if url is None:
                raise NoMoreProxies
            return {"urls": {"http": url, "https": url}}

    monkeypatch.setattr(anon_proxy, "ProxyLeech", Provider)
    monkeypatch.setenv("PYDISCOGS_ANON", "1")
    monkeypatch.setattr(live, "_session", None)
    monkeypatch.setattr(live, "_REQUEST_DELAY", 0.0)
    monkeypatch.setattr(live, "API_BASE", "http://api.invalid")
    for var in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(var, raising=False)
    return asked


def test_dead_proxy_gives_up_after_the_limit(monkeypatch, guard):
    import socket

    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))  # bound and not listening: refused
    _proxies(monkeypatch, "http://127.0.0.1:%d" % closed.getsockname()[1])
    sent = []
    send = requests.adapters.HTTPAdapter.send

    def counted(adapter, request, **kwargs):
        sent.append(request.url)
        return send(adapter, request, **kwargs)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", counted)
    try:
        with pytest.raises(requests.exceptions.ProxyError,
                           match="no proxy worked in 10 tries"):
            pydiscogs.get_artist(7)
    finally:
        closed.close()
    assert len(sent) == 10


def test_no_proxy_at_all_raises(monkeypatch, guard):
    _proxies(monkeypatch, None)
    with pytest.raises(requests.exceptions.ProxyError, match="no proxy worked"):
        pydiscogs.get_artist(7)


def test_dump_is_streamed_not_loaded(monkeypatch, guard):
    """The server holds the second half until the first records are read."""
    from unblock_requests import CloudflareSession

    release = threading.Event()
    # The client reads in blocks of 64 KiB, so each half must be larger.
    big = gzip.compress(("<labels>" + "".join(
        f"<label><id>{i}</id><name>{_rng.getrandbits(128):x}</name></label>"
        for i in range(1, 16001)) + "</labels>").encode())
    assert len(big) > 3 * (1 << 16)

    class Halves(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(big)))
            self.end_headers()
            self.wfile.write(big[:len(big) // 2])
            self.wfile.flush()
            release.wait(5)

        def log_message(self, *args):
            pass

    def buffering_curl(self, method, url, **kwargs):
        """As the curl_cffi path does: the whole body is read first."""
        kwargs.pop("stream", None)
        return requests.Session.request(self, method, url, timeout=2)

    monkeypatch.setattr(CloudflareSession, "_via_curl", buffering_curl)
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Halves)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(transport, "BASE_URL",
                        "http://127.0.0.1:%d/" % server.server_address[1])
    monkeypatch.setattr(transport, "_session", None)
    monkeypatch.setattr(transport, "_force_requests", False)
    try:
        assert [r.id for r in pydiscogs.stream(KEY, limit=3)] == [1, 2, 3]
        assert not release.is_set()
    finally:
        release.set()
        server.shutdown()
        server.server_close()


def test_whole_cached_dump_in_a_read_only_cache_is_used(cached):
    path, fetches = cached
    path.write_bytes(DUMP)
    path.parent.chmod(0o500)
    try:
        assert [pydiscogs.download(KEY) for _ in range(2)] == [str(path)] * 2
    finally:
        path.parent.chmod(0o700)
    assert fetches.count == 0


class _Meeting(_Body):
    """Two downloads wait for each other in the middle of the body."""

    def __init__(self, data, barrier):
        super().__init__(data)
        self.barrier = barrier

    def iter_content(self, size):
        for i, chunk in enumerate(super().iter_content(size)):
            if i == 3:
                self.barrier.wait(20)
            yield chunk


def _download_whole(barrier, results):
    transport.open_stream = lambda key: _Meeting(DUMP, barrier)
    try:
        with open(pydiscogs.download(KEY, force=True), "rb") as fh:
            results.put("whole" if fh.read() == DUMP else "cut")
    except Exception as exc:
        results.put(repr(exc))


def test_two_processes_download_the_same_dump(monkeypatch, tmp_path):
    monkeypatch.setenv("PYDISCOGS_CACHE", str(tmp_path))
    fork = multiprocessing.get_context("fork")
    barrier, results = fork.Barrier(2), fork.Queue()
    workers = [fork.Process(target=_download_whole, args=(barrier, results), daemon=True) for _ in range(2)]
    for worker in workers:
        worker.start()
    assert [results.get(timeout=30) for _ in workers] == ["whole", "whole"]
    for worker in workers:
        worker.join()
    name = KEY.rsplit("/", 1)[-1]
    assert sorted(p.name for p in tmp_path.iterdir()) == [name, name + ".ok"]


MEMBER_CUT = XML.index(b"<label><id>1000<")


def test_dump_cut_between_two_gzip_members(served, tmp_path):
    served(gzip.compress(XML[:MEMBER_CUT]))
    with pytest.raises(EOFError):
        pydiscogs.download(KEY)
    assert list((tmp_path / "cache").iterdir()) == []
    with pytest.raises(EOFError):
        list(pydiscogs.stream(KEY))


def test_cached_dump_cut_between_two_gzip_members_is_fetched_again(cached):
    path, fetches = cached
    path.write_bytes(gzip.compress(XML[:MEMBER_CUT]))
    pydiscogs.download(KEY)
    assert (path.read_bytes(), fetches.count) == (DUMP, 1)


def test_whole_dump_with_a_prolog_and_a_last_newline_downloads(served):
    dump = gzip.compress(b'<?xml version="1.0"?>\n<!-- c -->\n' + XML[:MEMBER_CUT]) + gzip.compress(XML[MEMBER_CUT:] + b"\n")
    served(dump)
    with open(pydiscogs.download(KEY), "rb") as fh:
        assert fh.read() == dump


@pytest.fixture(params=["Content-Length", "chunked", "no size"])
def cut_by_server(request, monkeypatch, tmp_path):
    """A server that closes the connection after half of the dump."""
    half = DUMP[:len(DUMP) // 2]

    class Half(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            self.send_response(200)
            if request.param == "Content-Length":
                self.send_header("Content-Length", str(len(DUMP)))
            elif request.param == "chunked":
                self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"%x\r\n%s\r\n" % (len(half), half) if request.param == "chunked" else half)

        def log_message(self, *args):
            pass

    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Half)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("PYDISCOGS_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(transport, "BASE_URL", "http://127.0.0.1:%d/" % server.server_address[1])
    monkeypatch.setattr(transport, "_session", None)
    monkeypatch.setattr(transport, "_force_requests", True)
    yield tmp_path / "cache"
    server.shutdown()
    server.server_close()


def test_each_cut_by_the_server_is_an_eof_error(cut_by_server):
    with pytest.raises(EOFError):
        list(pydiscogs.stream(KEY))
    with pytest.raises(EOFError):
        pydiscogs.download(KEY)
    assert list(cut_by_server.iterdir()) == []
