# pydiscogs
<!-- agent-hint
covers: what pydiscogs is, the terms of Discogs, how to install it and one first run
source: pydiscogs/__init__.py, pydiscogs/bulk.py, pydiscogs/live.py, pyproject.toml
generated: no
verify: python ../.github/scripts/check_examples.py
see: docs/index.md
-->

pydiscogs is a Python client for [Discogs](https://www.discogs.com). It reads the monthly [data dumps](https://data.discogs.com/) of artists, labels, masters and releases, one record at a time. It also calls the [Discogs API](https://www.discogs.com/developers/) for single records and search.

The dumps need no key. The API needs a personal access token.

pydiscogs has no call to write to Discogs, and none for the marketplace, collections or images. It keeps no search index: to find a record in a dump, you read the dump.

This client is not the `python3-discogs-client` package, and it does not have its interface. This application uses Discogs' API but is not affiliated with, sponsored or endorsed by Discogs. "Discogs" is a trademark of Zink Media, LLC.

## Terms

**Dumps.** The [data page](https://data.discogs.com/) says: "This data is made available under the CC0 No Rights Reserved license".

The text of the next two documents was read from copies in the Wayback Machine (API Terms of Use: copy of 4 December 2026; Terms of Service: copy of 2 December 2026), because the site refused a direct request. Read the current text on the site.

**API.** The [API Terms of Use](https://support.discogs.com/hc/en-us/articles/360009334593-API-Terms-of-Use) say:

- Some API data is CC0, and some is "Restricted Data": user data, marketplace data and images. You may not "Transfer Restricted Data to any third party" or "Use Restricted Data for any commercial purposes".
- "You may not display in any format or to any audience the Content if it is more than six (6) hours older than the information on Our online properties or applications and applications."
- "You may not cache or store the Content longer than is necessary to provide a service to Your application’s users."
- You will not "Attempt to or actually circumvent Our rate limits".
- You will not use automated systems to access, analyze or scrape Discogs "in a way that is inconsistent with these TOU, unless expressly authorized in writing by Us".
- You may not sell or give the API or its content to a third party.
- Show "Data provided by Discogs." next to the data, with a link to the Discogs page of the data.
- Show this notice in your application: "This application uses Discogs’ API but is not affiliated with, sponsored or endorsed by Discogs. ‘Discogs’ is a trademark of Zink Media, LLC."

**Website.** The [Terms of Service](https://support.discogs.com/hc/en-us/articles/360009334333-Terms-of-Service) say:

- The licence to use the service does not include "any use of data mining, robots, scraping, harvesting, or similar data gathering and extraction tools".
- You may not reproduce, copy, sell or otherwise use the service or its content for a commercial purpose without the written consent of Discogs.
- "We strictly prohibit (1) the development of any software program, including, but not limited to, training a machine learning or artificial intelligence (AI) system using the Service content and (2) providing archived or cached data sets containing any Service content to another person or entity."

The same page says that the dumps have the licence that the data page states.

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
