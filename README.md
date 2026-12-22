# pydiscogs
<!-- agent-hint
covers: what pydiscogs is, how to install it and one first run
source: pydiscogs/__init__.py, pydiscogs/bulk.py, pydiscogs/live.py, pyproject.toml
generated: no
verify: python ../.github/scripts/check_examples.py
see: docs/index.md
-->

pydiscogs is a Python client for [Discogs](https://www.discogs.com). It reads the monthly [data dumps](https://data.discogs.com/) of artists, labels, masters and releases, one record at a time. It also calls the [Discogs API](https://www.discogs.com/developers/) for single records and search.

The dumps need no key. The API needs a personal access token.

pydiscogs has no call to write to Discogs, and none for the marketplace, collections or images. It keeps no search index: to find a record in a dump, you read the dump.

This client is not the `python3-discogs-client` package, and it does not have its interface. It is not affiliated with Discogs.

You are responsible for the [terms of Discogs](https://support.discogs.com/hc/en-us/articles/360009334333-Terms-of-Service). The data dumps are CC0.

## Install

You need Python 3.11 or later. pydiscogs is not on PyPI, so install from a clone.

```bash
git clone https://github.com/LeMetadatarr/pydiscogs
cd pydiscogs
uv venv
source .venv/bin/activate
uv pip install --prerelease=allow .
```

## Quickstart

This example makes a sample dump file with two labels, then reads it. It needs no network.

```python
import gzip

import pydiscogs

xml = "<labels><label><id>1</id><name>Sample One</name></label><label><id>2</id><name>Sample Two</name></label></labels>"
with gzip.open("labels.xml.gz", "wt", encoding="utf-8") as file:
    file.write(xml)

for label in pydiscogs.stream_local("labels.xml.gz", "labels"):
    print(label.id, label.name)
```

```text
1 Sample One
2 Sample Two
```

To read the first records of the latest real dump, use `stream` with a limit:

```bash
python -c 'import pydiscogs; [print(x.id, x.name) for x in pydiscogs.stream("labels", limit=3)]'
```

```console
1 Planet E
2 Earthtones Recordings
3 Seasons Recordings
```

## Documentation

| Page | What you get there |
| :--- | :--- |
| [Documentation index](docs/index.md) | The reading order |
| [Read the dumps](docs/dumps.md) | List, stream, download and export the dumps |
| [Call the API](docs/live-api.md) | Token, lookups, search, errors |
| [Records and IDs](docs/models.md) | The fields of each record, and the external ID dict |

## License

The code is Apache-2.0.
