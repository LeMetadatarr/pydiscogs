"""A reply without the fields of Discogs raises."""
import pytest
import requests

import pydiscogs
from pydiscogs import live

TOKEN = "dummy-token-5f3a9c"


@pytest.fixture
def net(monkeypatch):
    """Every API call gets ``net.body``."""
    class Net:
        body = b""

        def get(self, url, params=None, headers=None, timeout=None):
            response = requests.Response()
            response.status_code, response._content, response.url = 200, self.body, url
            return response

    fake = Net()
    monkeypatch.setattr(live, "_session", fake)
    monkeypatch.setattr(live, "_REQUEST_DELAY", 0.0)
    return fake


@pytest.mark.parametrize("body", [b"{}", b"[]", b"null", b'{"message": "x"}'])
@pytest.mark.parametrize("call", [
    lambda: pydiscogs.get_artist(1, token=TOKEN),
    lambda: pydiscogs.get_release(1, token=TOKEN),
    lambda: pydiscogs.get_master(1, token=TOKEN),
    lambda: pydiscogs.get_label(1, token=TOKEN),
    lambda: live.search("x", token=TOKEN),
    lambda: list(live.search_iter("x", token=TOKEN)),
], ids=["artist", "release", "master", "label", "search", "search_iter"])
def test_a_reply_without_the_fields_raises(net, call, body):
    net.body = body
    with pytest.raises(pydiscogs.UnreadableReply, match=live.API_BASE) as error:
        call()
    assert TOKEN not in str(error.value)


def test_a_search_with_no_match_is_empty(net):
    net.body = b'{"pagination": {"pages": 0}, "results": []}'
    assert list(live.search_iter("x", token=TOKEN)) == []
