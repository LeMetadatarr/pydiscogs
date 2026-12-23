# Read the dumps
<!-- agent-hint
covers: how to list, stream, download and export the Discogs dumps, and what can go wrong
source: pydiscogs/bulk.py, pydiscogs/dataset.py, pydiscogs/transport.py
generated: no
verify: python ../.github/scripts/check_examples.py
see: live-api.md
-->

Discogs publishes its database as gzip XML files. pydiscogs reads them one record at a time and does not hold the file in memory.

## Example

This example makes a sample file, reads one record from it and writes both records to a JSONL file.

```python
import gzip

import pydiscogs

xml = "<labels>" + "".join(f"<label><id>{i}</id><name>Sample {i}</name></label>" for i in (1, 2)) + "</labels>"
with gzip.open("labels.xml.gz", "wt", encoding="utf-8") as file:
    file.write(xml)

print(next(pydiscogs.stream("labels", local="labels.xml.gz", limit=1)).name)
print(pydiscogs.export_jsonl("labels", "labels.jsonl", local="labels.xml.gz"))
```

```text
Sample 1
2
```

## The files

There are four dumps: `labels`, `artists`, `masters` and `releases`. Each dump has one file for each release date, with the name `discogs_<YYYYMMDD>_<entity>.xml.gz`. The files are large. The releases file is several gigabytes.

## Calls

| Call | What it does |
| :--- | :--- |
| `list_dumps(year=None, entity=None)` | Returns a list of `Dump`, sorted by date. The default year is the latest one |
| `latest_dump(entity, year=None)` | Returns the latest `Dump` of one entity |
| `stream(name, limit=None, local=None)` | Yields records. `name` is an entity name or a file key. `local` reads a file on disk |
| `stream_local(path, entity, limit=None)` | Yields records of a file on disk |
| `download(name, force=False)` | Saves a whole file in the cache and returns its path |
| `export_jsonl(config, path, limit=None, local=None)` | Writes one JSON object for each record and returns the count |
| `dataset.iter_records(config, limit=None)` | Yields each record as a `dict` |
| `checksums(year=None)` | Returns the names and keys of the checksum files. It does not read them or check a file |
| `dataset.streaming_configs()` | Returns the entity name, XML tag and ID field of each dump |

A `Dump` has `key`, `entity`, `date`, `filename` and `download_url`. `DATASET_CONFIGS` lists the four entity names.

With `limit`, `stream` stops the read after that number of records. It has no way to start in the middle of a file or to resume a read.

## Cache

`download` writes to `PYDISCOGS_CACHE`, or else to `$XDG_CACHE_HOME/pydiscogs`, or else to `~/.cache/pydiscogs`. It writes a `.part` file first, and renames it when the dump is whole. When a whole file of that name is saved, `download` returns it unless `force=True`. A cut file is downloaded again. The check reads the whole file once and keeps the result in `<file>.ok`. With an entity name, it still asks the index for the latest file, so a later dump gives a new download. It does not resume a part file. A killed process can leave one: the next `download` of that file removes part files older than one hour.

`export_jsonl` writes a part file in the same way. A failed export keeps the earlier file at `path`.

## Errors and limits

[Errors](errors.md) lists the classes. With `curl_cffi` installed, a request of the dump index that gets no reply can raise the class of `curl_cffi`, which is not in this list.

| Case | What you get |
| :--- | :--- |
| An HTTP error, such as 429 (too many requests) | `Unavailable`, also a `requests.HTTPError`. A 404 for a dump file is `NotFound`. The dump transport does not retry |
| A bot challenge page | `Unavailable`, also a `RuntimeError`. In place of a dump file, `UnreadableReply`, also a `zlib.error` |
| An unknown entity name | `KeyError` from `stream`, `ValueError` from `export_jsonl` |
| A connection that ends before the end of the file | `Unavailable`, also an `EOFError`, from `stream` and `download`. `download` leaves no file |
| A cut file on disk | `Unavailable`, also an `EOFError`, from `stream_local` |
| `PYDISCOGS_ANON` set and no proxy works | `Unavailable`, also a `requests.exceptions.ProxyError` |
| `PYDISCOGS_ANON` set without the extra `anon` | `ImportError` |
| A year page with no dump link | `list_dumps` returns `[]`, and `latest_dump` raises `UnreadableReply`, also a `RuntimeError` |

`[]` from `list_dumps` means that the year page linked no dump of the asked `entity`. A wrong `entity` name gives `[]` too. When the index page shows no year, `list_dumps()` raises `UnreadableReply`. A year page with a changed layout gives `[]`.

The tests read small sample files. They do not read a whole live dump.

## Transport

The dump requests use `unblock_requests.CloudflareSession` with a Firefox `User-Agent`. That class is a `requests.Session` that can also pass bot checks. With `curl_cffi` installed, it sends requests that look like a Chrome browser. Its environment variables (`UNBLOCK_REQUESTS_TRANSPORT` and others) select other routes, such as a solver service or the Wayback Machine. The download of a dump file is the exception: it uses `requests` alone, so that the file is not held in memory.

| Setting | Effect |
| :--- | :--- |
| `set_delay(seconds)` | Sets the minimum time between dump requests. Default 0.5 |
| `use_requests(True)` | Uses a plain `requests.Session` |
| `reset_session()` | Makes a new session at the next request |
| `HTTPS_PROXY` | The proxy, as for `requests` |
| `PYDISCOGS_ANON=1` | Sends each request through another proxy. It needs `anon_requests` (extra `anon`) |

The timeout of a file download is 120 seconds. There is no option for it. A listing request has no timeout, or 30 seconds with `curl_cffi`.

---
[Home](index.md) · [Next →](live-api.md)
