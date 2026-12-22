---
name: pydiscogs
description: Query Discogs releases, artists, masters and labels through the Discogs API or from the monthly data dumps, for users who cannot navigate discogs.com.
---
# pydiscogs skill

Use this skill when a user asks about music releases, artists, record labels or tracklists and cannot, or chooses not to, navigate discogs.com.

## Install

pydiscogs is not on PyPI. Install it from a clone, as the [README](README.md#install) shows.

## Before you call

- The API needs a personal access token in `DISCOGS_TOKEN`, or in the `token=` argument. Without it the API answers 401. See [Call the API](docs/live-api.md).
- The dumps need no token. They are large, so set `limit=` when you stream. See [Read the dumps](docs/dumps.md).
- Follow the [terms of Discogs](README.md#terms). Say "Data provided by Discogs" and give the link of the page with API data.

## Operations

| Question of the user | Call |
| :--- | :--- |
| Find a release, artist or label | `search(query, type=..., artist=...)`, or `search_iter(..., limit=...)` over all pages |
| One release, with its tracklist | `get_release(release_id)` |
| The recording behind its releases | `get_master(master_id)` |
| An artist or a label | `get_artist(artist_id)`, `get_label(label_id)` |
| Work on the whole catalogue | `stream("releases", limit=...)` |

The fields of each result are in [Records and IDs](docs/models.md).

## Speak the results

- Say the artist, title, year and format first.
- Give the genre, style and label when the user asks for more.
- Read tracklists in order, with position and title. Offer to continue or to stop.
- For "albums by X", use `search_iter(artist="X", type="release", limit=10)` and pause between results.
