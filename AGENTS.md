# pydiscogs

Python client for the Discogs monthly data dumps and the Discogs API.

## Map

| Path | Holds |
| :--- | :--- |
| `pydiscogs/bulk.py` | List, stream and download the dumps |
| `pydiscogs/live.py` | API calls |
| `pydiscogs/models.py` | The record dataclasses |
| `pydiscogs/entity.py` | Entity name, XML tag, model |
| `pydiscogs/transport.py` | Session of the dump requests |
| `pydiscogs/dataset.py` | Records as `dict` and JSONL |
| `pydiscogs/ids.py` | External ID dict and URL parser |
| `tests/` | Tests and recorded fixtures |
| `docs/fixtures/` | Responses for the examples of the docs |

## Commands

```bash
uv venv
source .venv/bin/activate
uv pip install --prerelease=allow -e ".[test]"
pytest -m "not live"
git clone https://github.com/LeMetadatarr/.github ../.github  # once
python ../.github/scripts/check_examples.py
```

The examples of the README and `docs/` are checked by the shared checker in [LeMetadatarr/.github](https://github.com/LeMetadatarr/.github). CI calls it in `.github/workflows/docs.yml`.

## Rules

- Never hold a whole dump in memory. `bulk` clears each XML record after it yields it.
- Tests marked `live` use the network. All other tests and the docs checks do not.
- A model change changes `docs/models.md`, in both mapping paths (`models.py` and `live.py`).
- Read the terms in the README before you add a call or a fixture.
- Never edit `pydiscogs/version.py` or `CHANGELOG.md`. The release workflows write them.
