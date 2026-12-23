# Records and IDs
<!-- agent-hint
covers: the fields of each record type and the external ID dict
source: pydiscogs/models.py, pydiscogs/ids.py
generated: no
verify: python ../.github/scripts/check_examples.py
see: dumps.md
-->

The dumps and the API give the same four dataclasses. Each has `as_dict`, a `dict` that you can write as JSON.

## Example

```python
import pydiscogs

release = pydiscogs.Release(id=1, master_id=5427, title="Stockholm", year=1999)
for key, value in pydiscogs.release_to_extra(release).items():
    print(key, value)

print(pydiscogs.id_from_url("https://www.discogs.com/release/1-Stockholm"))
```

```text
discogs_release_id 1
discogs_release_url https://www.discogs.com/release/1
discogs_master_id 5427
discogs_title Stockholm
discogs_year 1999
('release', 1)
```

## Records

| Record | Fields |
| :--- | :--- |
| `Artist` | `id`, `name`, `real_name`, `profile`, `data_quality`, `name_variations`, `aliases`, `members`, `groups`, `urls` |
| `Label` | `id`, `name`, `contact_info`, `profile`, `data_quality`, `parent_label`, `sublabels`, `urls` |
| `Master` | `id`, `main_release`, `title`, `year`, `data_quality`, `artists`, `genres`, `styles` |
| `Release` | `id`, `master_id`, `title`, `status`, `country`, `released`, `year`, `data_quality`, `artists`, `extra_artists`, `labels`, `catalog_numbers`, `genres`, `styles`, `formats`, `tracklist` |

A master groups the releases of one recording. An absent number is `None`, and an absent text is `""`.

| Part | Fields |
| :--- | :--- |
| `ArtistCredit` (in `artists`, `extra_artists`) | `id`, `name`, `role`, `join`, `anv` (the name as credited) |
| `Track` (in `tracklist`) | `position`, `title`, `duration` |
| `ReleaseFormat` (in `formats`) | `name`, `qty`, `text`, `descriptions` |

The lists `genres`, `styles`, `labels` and `catalog_numbers` hold each value one time, in the order of the source.

## External ID dict

`to_extra(record)` returns a flat `dict` of strings, to join records with other sources. `artist_to_extra`, `label_to_extra`, `master_to_extra` and `release_to_extra` do it for one type. A key is absent when the record has no value.

| Record | Keys |
| :--- | :--- |
| `Artist` | `discogs_artist_id`, `discogs_artist_url`, `discogs_artist_name`, `discogs_artist_realname` |
| `Label` | `discogs_label_id`, `discogs_label_url`, `discogs_label_name` |
| `Master` | `discogs_master_id`, `discogs_master_url`, `discogs_release_id` (the main release), `discogs_title`, `discogs_year`, `discogs_artist`, `discogs_artist_id` |
| `Release` | `discogs_release_id`, `discogs_release_url`, `discogs_master_id`, `discogs_title`, `discogs_year`, `discogs_label`, `discogs_artist`, `discogs_artist_id` |

`id_from_url(url)` returns `(type, id)` for an artist, label, master or release URL of `discogs.com`, or `None`.

---
[← Call the API](live-api.md) · [Home](index.md)
