# Call the API
<!-- agent-hint
covers: how to get one record or search with the Discogs API, and how errors and rate limits work
source: pydiscogs/live.py
generated: no
verify: python ../.github/scripts/check_examples.py
see: models.md
-->

Four calls get one record by its ID, and two calls search. They ask `api.discogs.com`.

## Token

The API answers 401 to a request without a token, and the call raises `DiscogsAuthError`, a `requests.HTTPError`. Make a personal access token in the [developer settings](https://www.discogs.com/settings/developers) of your Discogs account. Then set it:

```bash
export DISCOGS_TOKEN=your_token_here
```

Each call also accepts `token=`.

## Example

```python
import pydiscogs

release = pydiscogs.get_release(1)
print(release.title, release.year, release.country)
print([track.title for track in release.tracklist][:2])

found = pydiscogs.search("Stockholm", type="release", per_page=1)
print(found["results"][0]["id"], found["results"][0]["title"])
```

```text
Stockholm 1999 Sweden
['Östermalm', 'Vasastaden']
1 The Persuader - Stockholm
```

Data provided by Discogs: [release 1](https://www.discogs.com/release/1).

## Calls

| Call | Returns |
| :--- | :--- |
| `get_artist(artist_id)` | `Artist` |
| `get_release(release_id)` | `Release` |
| `get_master(master_id)` | `Master` |
| `get_label(label_id)` | `Label` |
| `search(query="", ..., per_page=50, page=1)` | The response of the API as a `dict`, with `results` and `pagination` |
| `search_iter(query="", ..., limit=None)` | One result `dict` at a time, over all pages |

The search filters are `type`, `title`, `artist`, `label`, `genre`, `style`, `country`, `year` and `format`. `type` is `release`, `master`, `artist` or `label`.

## Errors and rate limit

An HTTP error raises `requests.HTTPError`, for example 404 or 500, and `DiscogsAuthError` for 401. A bot challenge page raises `RuntimeError`. A reply without the fields that Discogs always sends raises `UnreadableReply`: an `id` for an artist, release, master or label, `pagination` and `results` for a search. The message gives the URL. On 429 the client waits 5 seconds and tries one more time.

A search with no match returns an empty `results` list. A failed search raises. A `get_` call never returns `None`: an unknown ID raises. `search_iter` can raise after it gave some results, when a later page fails.

The client waits 1.1 seconds between API calls. There is no option for this delay. Discogs allows 60 requests per minute with a token. The `X-Discogs-Ratelimit` response header states your limit.

The timeout is 30 seconds. `HTTPS_PROXY` sets a proxy. `set_delay`, `use_requests` and `reset_session` change only the dump requests, not these calls.

With `PYDISCOGS_ANON=1` and the extra `anon`, each request goes through another proxy, with your token. Set it before the first call. Without the extra, the call raises `ImportError`. When no proxy works, the call raises `requests.exceptions.ProxyError`.

The client keeps no cache of responses.

---
[← Read the dumps](dumps.md) · [Home](index.md) · [Next →](models.md)
