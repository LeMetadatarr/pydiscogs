"""The client contract, checked with harvestkit.testkit."""
import gzip
import sys
from types import SimpleNamespace

import pytest
from harvestkit.testkit import (FakeSite, check_empty, check_failures, check_no_secret,
                                check_search_stops)

import pydiscogs
from pydiscogs import bulk, live, transport

# By name: the kit ignores a class that the errors module does not have.
errors = SimpleNamespace(
    NotFound=pydiscogs.NotFound, Unavailable=pydiscogs.Unavailable,
    AccessDenied=pydiscogs.AccessDenied, UnreadableReply=pydiscogs.UnreadableReply)
TOKEN = "dummy-token-5f3a9c"
DUMP = "data/2025/discogs_20250101_labels.xml.gz"
OPTIONS = {"token": TOKEN, "timeout": 0.2}
BLOCKS = ["block 200", "block 403"]
LAYOUTS = ["half body", "other layout", "json list", "json object", "json null"]
API = {
    "get_artist": lambda: live.get_artist(1, **OPTIONS),
    "get_label": lambda: live.get_label(1, **OPTIONS),
    "get_master": lambda: live.get_master(1, **OPTIONS),
    "get_release": lambda: live.get_release(1, **OPTIONS),
    "search": lambda: live.search("x", **OPTIONS),
    "search_iter": lambda: live.search_iter("x", **OPTIONS),
}
DUMPS = {
    "stream": lambda: bulk.stream(DUMP),
    "download": lambda: bulk.download(DUMP, force=True),
    "list_dumps": lambda: bulk.list_dumps(2025),
}


@pytest.fixture
def site(monkeypatch, tmp_path):
    monkeypatch.setenv("PYDISCOGS_CACHE", str(tmp_path))
    monkeypatch.setattr(live, "_REQUEST_DELAY", 0)
    monkeypatch.setattr(live, "_session", None)
    # The fake site cannot catch libcurl: with curl_cffi the requests go to Discogs.
    monkeypatch.setitem(sys.modules, "curl_cffi", None)
    transport.reset_session()
    with FakeSite() as fake, fake.everywhere():
        labels = "".join(f"<label><id>{n}</id><name>n{n}</name></label>" for n in range(50))
        fake.reply("/", gzip.compress(f"<labels>{labels}</labels>".encode()))
        fake.reply("/?prefix=data%2F2025%2F", f'<a href="?download={DUMP}">labels</a>')
        for kind in ("artists", "labels", "masters", "releases"):
            fake.reply(f"/{kind}/1", {"id": 1})
        for page in (1, 2):
            fake.reply(rf"/database/search\?.*[?&]?page={page}&.*",
                       {"results": [{"id": page}], "pagination": {"pages": 2}})
        yield fake
    transport.reset_session()


@pytest.mark.parametrize("name", API)
def test_a_failure_of_the_api_raises_the_contract_error(site, name):
    # Discogs has no item in a search, so a 404 there is no "not found".
    missing = ("404",) if name.startswith("search") else ()
    check_failures(API[name], errors, site, skip=(*missing, *BLOCKS))


@pytest.mark.parametrize("name", API)
def test_a_block_page_of_the_api_is_unavailable(site, name):
    # E4: unblock_requests raises for a challenge and gives no reply, so the status is None.
    check_failures(API[name], errors, site, cases=BLOCKS, skip=("E4",))


def test_a_search_does_not_stop_at_a_failed_page(site):
    check_search_stops(API["search_iter"], errors, site, skip=tuple(BLOCKS))
    check_search_stops(API["search_iter"], errors, site, cases=BLOCKS, skip=("E4",))


def test_a_search_without_hits_is_empty(site):
    site.reply("/database/search", {"results": [], "pagination": {"pages": 1}})
    check_empty(API["search_iter"], site)


@pytest.mark.parametrize("name", API)
def test_the_token_does_not_leak(site, name):
    check_no_secret(API[name], TOKEN, site)


@pytest.mark.parametrize("name", DUMPS)
def test_a_failure_of_a_dump_raises_the_contract_error(site, name):
    # The index is a list, so a 404 there is no "not found". The other skips have their own test.
    of_the_index = ("404", *LAYOUTS, *BLOCKS) if name == "list_dumps" else BLOCKS
    check_failures(DUMPS[name], errors, site, skip=("time limit", "401", *of_the_index))


def test_a_block_page_of_the_dump_index_is_unavailable(site):
    check_failures(DUMPS["list_dumps"], errors, site, cases=BLOCKS, skip=("E4",))


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="#27: no time limit, and the wrong class")
@pytest.mark.parametrize("name, case", [
    *((name, case) for name in DUMPS for case in ("time limit", "401")),
    *((name, case) for name in ("stream", "download") for case in BLOCKS)])
def test_a_dump_call_follows_the_contract(site, name, case):
    check_failures(DUMPS[name], errors, site, cases=[case])


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="#26: a changed index page gives no dumps")
@pytest.mark.parametrize("case", LAYOUTS)
def test_the_dump_index_refuses_another_layout(site, case):
    check_failures(DUMPS["list_dumps"], errors, site, cases=[case])
