# pydiscogs documentation
<!-- agent-hint
covers: the reading order of the docs and one line for each page
source: docs/
generated: no
verify: diff <(ls docs/*.md | grep -v index.md | xargs -n1 basename | sort) <(grep -o '([a-z0-9-]*\.md)' docs/index.md | tr -d '()' | sort -u)
see: ../README.md
-->

pydiscogs gives you Discogs records as Python objects, from a whole monthly dump or one API call at a time.

To install it and run a first example, see the [quickstart](../README.md#quickstart).

## Pages

| Page | What you get there |
| :--- | :--- |
| [Read the dumps](dumps.md) | List, stream, download and export the dumps |
| [Call the API](live-api.md) | Token, lookups, search, errors |
| [Errors](errors.md) | The error classes and which `except` catches each |
| [Records and IDs](models.md) | The fields of each record, and the external ID dict |
