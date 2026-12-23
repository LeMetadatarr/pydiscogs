"""The client contract, checked with harvestkit.testkit."""
import gzip
from types import SimpleNamespace

import pytest
import requests
from harvestkit.testkit import (CASES, FakeSite, check_failures, check_no_secret,
                                check_search_stops)

from pydiscogs import bulk, live, transport

TOKEN = "dummy-token-5f3a9c"
DUMP = "data/2025/discogs_20250101_labels.xml.gz"
# The classes that the client has today: those of requests, and EOFError.
errors = SimpleNamespace(
    Unavailable=(requests.ConnectionError, requests.Timeout, requests.HTTPError,
                 requests.exceptions.ChunkedEncodingError, EOFError),
    AccessDenied=getattr(live, "DiscogsAuthError", ()), NotFound=requests.HTTPError,
    UnreadableReply=requests.JSONDecodeError)
LAYOUT = ["other layout", "json list", "json object", "json null"]
FAILURES = [c for c in CASES if c not in [*LAYOUT, "401", "404"]]
CALLS = {
    "get_release": lambda: live.get_release(1, token=TOKEN),
    "search_iter": lambda: live.search_iter("x", token=TOKEN),
    "stream": lambda: bulk.stream(DUMP),
    "download": lambda: bulk.download(DUMP, force=True),
}


@pytest.fixture
def site(monkeypatch, tmp_path):
    monkeypatch.setenv("PYDISCOGS_CACHE", str(tmp_path))
    monkeypatch.setattr(live, "_REQUEST_DELAY", 0)
    monkeypatch.setattr(live, "_session", None)
    transport.set_delay(0)
    transport.reset_session()
    with FakeSite() as fake, fake.everywhere():
        labels = "".join(f"<label><id>{n}</id><name>n{n}</name></label>" for n in range(50))
        fake.reply("/", gzip.compress(f"<labels>{labels}</labels>".encode()))
        fake.reply("/releases/1", {"id": 1, "title": "Stockholm"})
        for page in (1, 2):
            fake.reply(rf"/database/search\?.*[?&]?page={page}&.*",
                       {"results": [{"id": page}], "pagination": {"pages": 2}})
        yield fake


@pytest.mark.parametrize("name", CALLS)
def test_a_failure_raises(site, name):
    check_failures(CALLS[name], errors, site, cases=FAILURES,
                   skip=("E1", "E4", "Q1"))


def test_a_refused_token_has_its_own_class(site):
    check_failures(CALLS["get_release"], errors, site, cases=["401"])


def test_a_search_does_not_stop_at_a_failed_page(site):
    check_search_stops(CALLS["search_iter"], errors, site, cases=FAILURES,
                       skip=("E1", "E4", "Q1"))


def test_the_token_does_not_leak(site):
    check_no_secret(CALLS["get_release"], TOKEN, site)


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="#20: a reply of another layout gives no error")
@pytest.mark.parametrize("name", ["get_release", "search_iter"])
def test_another_layout_raises(site, name):
    check_failures(CALLS[name], errors, site, cases=LAYOUT, skip=("E1",))


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="#21: no error classes, raw errors")
@pytest.mark.parametrize("name", ["get_release", "stream"])
def test_errors_are_those_of_the_contract(site, name):
    check_failures(CALLS[name], errors, site, skip=("404", "R1", "Q1"))


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="#22: fixed time limit and 429 wait")
def test_the_caller_sets_the_time_limit(site):
    check_failures(CALLS["get_release"], errors, site, cases=["time limit", "429"],
                   skip=("E1", "E4"))
