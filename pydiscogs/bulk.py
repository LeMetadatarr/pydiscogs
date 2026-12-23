"""Memory-safe access to the Discogs monthly dumps.

The dumps are gzip-compressed XML, multi-GB each (releases is ~10 GB). Nothing
here ever loads a whole file into memory:

- :func:`list_dumps` parses the small HTML directory index at
  ``data.discogs.com``.
- :func:`stream` opens a streaming HTTP response, inflates it incrementally
  with ``zlib`` (gzip window), feeds the bytes to ``xml.etree.iterparse`` and
  ``elem.clear()`` s each record after yielding it. A ``limit`` stops the read
  early, so a smoke test reads only the first few KB off the socket without
  downloading the rest.
- :func:`download` is an opt-in, resumable on-disk cache for callers who really
  want the whole file; everything else streams.
"""
from __future__ import annotations

import gzip
import logging
import os
import re
import time
import uuid
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass
from html import unescape
from typing import Dict, Iterator, List, Optional

import requests

from pydiscogs import transport
from pydiscogs.entity import ENTITY_NAMES, get_spec
from pydiscogs.errors import Unavailable, UnreadableReply, also

LOG = logging.getLogger(__name__)

# gzip member: zlib raw deflate with a 16-bit gzip header offset.
_GZIP_WBITS = zlib.MAX_WBITS | 16

# Rows of the data.discogs.com index look like:
#   2026-01-15 16:42:07  418.0 MB  <a href="?download=data%2F2025%2Fdiscogs_20250101_artists.xml.gz">...</a>
_ROW_RE = re.compile(
    r"\?download=(?P<key>[^\"']+\.xml\.gz)",
)
_FILE_RE = re.compile(
    r"discogs_(?P<date>\d{8})_(?P<entity>artists|labels|masters|releases)\.xml\.gz$"
)


def _cache_dir() -> str:
    """On-disk cache directory (``PYDISCOGS_CACHE`` or ``~/.cache/pydiscogs``)."""
    root = os.environ.get("PYDISCOGS_CACHE")
    if not root:
        root = os.path.join(
            os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")),
            "pydiscogs",
        )
    os.makedirs(root, exist_ok=True)
    return root


@dataclass
class Dump:
    """One dump object listed in the Discogs index."""

    key: str          # full object key: data/2025/discogs_20250101_labels.xml.gz
    entity: str       # labels | artists | masters | releases
    date: str         # YYYYMMDD release date

    @property
    def filename(self) -> str:
        return self.key.rsplit("/", 1)[-1]

    @property
    def download_url(self) -> str:
        return f"{transport.BASE_URL}?download={self.key}"


def list_dumps(
    year: Optional[int] = None, entity: Optional[str] = None
) -> List[Dump]:
    """List available dump objects from the Discogs directory index.

    Args:
        year: Restrict to a single year (e.g. ``2025``). Defaults to the latest
            year present in the top-level index.
        entity: Restrict to one of ``artists`` / ``labels`` / ``masters`` /
            ``releases``.

    Returns:
        A list of :class:`Dump`, sorted by date then entity.
    """
    if year is None:
        year = _latest_year()
    resp = transport.get(params={"prefix": f"data/{year}/"})
    html = resp.text

    dumps: List[Dump] = []
    seen: set = set()
    for m in _ROW_RE.finditer(html):
        key = unescape(m.group("key")).replace("%2F", "/").replace("%2f", "/")
        if key in seen:
            continue
        seen.add(key)
        fm = _FILE_RE.search(key)
        if not fm:
            continue
        ent = fm.group("entity")
        if entity and ent != entity.strip().lower():
            continue
        dumps.append(Dump(key=key, entity=ent, date=fm.group("date")))
    dumps.sort(key=lambda d: (d.date, ENTITY_NAMES.index(d.entity)))
    return dumps


def _latest_year() -> int:
    resp = transport.get()
    years = [int(y) for y in re.findall(r"\?prefix=data%2F(\d{4})%2F", resp.text)]
    if not years:
        raise UnreadableReply("could not parse year list from Discogs index")
    return max(years)


def latest_dump(entity: str, year: Optional[int] = None) -> Dump:
    """Return the most recent dump for ``entity`` (optionally within ``year``)."""
    spec = get_spec(entity)
    dumps = list_dumps(year=year, entity=spec.name)
    if not dumps:
        raise UnreadableReply(f"no {spec.name} dump found")
    return dumps[-1]


def resolve(name_or_key: str) -> Dump:
    """Resolve an entity name (``"labels"``) or a full object key to a :class:`Dump`.

    Bare entity names resolve to that entity's latest dump.
    """
    if "/" in name_or_key or name_or_key.endswith(".xml.gz"):
        fm = _FILE_RE.search(name_or_key)
        if not fm:
            raise ValueError(f"not a recognised dump key: {name_or_key!r}")
        return Dump(key=name_or_key, entity=fm.group("entity"), date=fm.group("date"))
    return latest_dump(name_or_key)


def _stamp(path: str) -> str:
    info = os.stat(path)
    return f"{info.st_size} {info.st_mtime_ns}"


def _mark_complete(path: str) -> None:
    try:
        with open(path + ".ok", "w", encoding="ascii") as fh:
            fh.write(_stamp(path))
    except OSError:  # a read-only cache: the next call checks the file again
        pass


#: A live writer writes all the time, so a ``.part`` file this many seconds old
#: belongs to a process that was killed.
STALE_PART_SECONDS = 3600


def _remove_stale_parts(path: str) -> None:
    """Remove the ``.part`` files of ``path`` that a killed process left."""
    folder, name = os.path.split(path)
    ours = re.compile(re.escape(name) + r"\.[0-9a-f]{32}\.part")
    with os.scandir(folder or ".") as entries:
        for entry in entries:
            if not ours.fullmatch(entry.name):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
                if time.time() - info.st_mtime <= STALE_PART_SECONDS:
                    continue
                os.remove(entry.path)
            except FileNotFoundError:  # another process removed or renamed it
                continue
            except OSError as exc:
                LOG.warning("cannot remove the stale file %s: %s", entry.path, exc)
                continue
            LOG.info("removed the stale file %s (%d bytes)", entry.path, info.st_size)


def new_part(path: str) -> str:
    """A temporary name beside ``path`` that no other process uses.

    The stale ones of the same ``path`` are removed first.
    """
    _remove_stale_parts(path)
    return f"{path}.{uuid.uuid4().hex}.part"


def _is_complete(path: str) -> bool:
    """Whether the cached dump is whole. A passed check is remembered."""
    try:
        with open(path + ".ok", encoding="ascii") as fh:
            if fh.read() == _stamp(path):
                return True
    except FileNotFoundError:
        pass
    try:
        with open(path, "rb") as fh:
            _check_whole(iter(lambda: fh.read(1 << 20), b""))
    except (EOFError, zlib.error):
        return False
    _mark_complete(path)
    return True


def download(name: str, force: bool = False, chunk_size: int = 1 << 20) -> str:
    """Download a whole dump to the cache dir and return the local path.

    A cached file is used only if the dump in it is whole; a cut file is
    fetched again. The check reads the whole file once, and its result is kept
    in ``<file>.ok``. This pulls
    the entire multi-GB object — prefer :func:`stream` unless you genuinely need
    the file on disk.

    Args:
        name: Entity name or full object key (see :func:`resolve`).
        force: Re-download even if a cached copy exists.
        chunk_size: Streaming write chunk size in bytes.

    Raises:
        EOFError: the download ended early. No file is left.
    """
    dump = resolve(name)
    dest = os.path.join(_cache_dir(), dump.filename)
    if os.path.exists(dest) and not force and _is_complete(dest):
        return dest
    tmp = new_part(dest)
    resp = transport.open_stream(dump.key)
    try:
        with open(tmp, "wb") as fh:
            def saved() -> Iterator[bytes]:
                for chunk in _body(resp, chunk_size):
                    fh.write(chunk)
                    yield chunk

            _check_whole(saved())
        os.replace(tmp, dest)
        _mark_complete(dest)
    finally:
        resp.close()
        if os.path.exists(tmp):
            os.remove(tmp)
    return dest


def _cut(message: str) -> Exception:
    return also(Unavailable, EOFError)(message)


def _damaged(exc: Exception) -> Exception:
    return also(UnreadableReply, type(exc))(f"the dump cannot be read: {exc}")


def _parse_xml_chunks(
    xml_chunks: Iterator[bytes], record_tag: str, model, limit: Optional[int]
) -> Iterator[object]:
    """Yield parsed model records from a stream of *decompressed* XML bytes.

    Only *top-level* records (direct children of the dump root, at depth 1) are
    yielded — the same ``record_tag`` recurs nested inside records (e.g. a
    ``<label>`` sublabel inside a ``<label>``, an ``<artist>`` credit inside an
    ``<artist>``), and those must not be mistaken for records. Depth is tracked
    via start/end events.

    Each record's subtree is cleared right after it is yielded so memory stays
    flat no matter how large the dump is.
    """
    parser = ET.XMLPullParser(events=("start", "end"))

    def events():
        for data in xml_chunks:
            if data:
                try:
                    parser.feed(data)
                    yield from parser.read_events()
                except ET.ParseError as exc:
                    error = _damaged(exc)
                    error.code, error.position = exc.code, exc.position
                    raise error from exc
        try:
            parser.close()
        except ET.ParseError as exc:
            raise _cut("the dump ended before the end of its XML") from exc
        yield from parser.read_events()

    count = 0
    depth = 0
    root = None
    for event, elem in events():
        if event == "start":
            if root is None:
                root = elem  # the dump's <labels>/<releases>/... root
            depth += 1
            continue
        # event == "end"
        depth -= 1
        # A record element sits at depth 1 (root is depth 0 after its end,
        # so a top-level record's end event fires when depth drops to 1).
        if elem.tag != record_tag or depth != 1:
            continue
        try:
            record = model.from_element(elem)
        except (ValueError, OverflowError) as exc:  # a number that Python cannot hold
            raise _damaged(exc) from exc
        yield record
        count += 1
        elem.clear()
        # Detach already-processed records from the root so the parser's
        # retained tree does not grow across millions of records.
        if root is not None:
            root.clear()
        if limit is not None and count >= limit:
            return


def _body(resp, chunk_size: int) -> Iterator[bytes]:
    """Yield the body of ``resp``.

    Raises:
        EOFError: the connection ended before the body did.
    """
    try:
        yield from resp.iter_content(chunk_size)
    except (requests.exceptions.ChunkedEncodingError, requests.ConnectionError) as exc:
        raise _cut("the connection ended before the end of the dump") from exc
    except requests.exceptions.ContentDecodingError as exc:
        raise _damaged(exc) from exc


def _check_whole(compressed_chunks: Iterator[bytes]) -> None:
    """Read a gzip dump to its end.

    Raises:
        EOFError: the gzip stream is cut, or the root element is not closed. A
            cut between two gzip members shows only in the root element.
    """
    head = tail = b""
    for data in _inflate(compressed_chunks):
        if len(head) < 1024:
            head += data[:1024]
        tail = (tail + data[-256:])[-256:]
    root = re.search(rb"<([A-Za-z_][\w.-]*)", head)
    if root is None or not tail.rstrip().endswith(b"</" + root.group(1) + b">"):
        raise _cut("the dump ended before the end of its XML")


def _inflate(compressed_chunks: Iterator[bytes]) -> Iterator[bytes]:
    """Incrementally gunzip a stream of compressed chunks into XML bytes.

    Raises:
        EOFError: the chunks end before the gzip stream does.
    """
    decomp = zlib.decompressobj(_GZIP_WBITS)
    for compressed in compressed_chunks:
        while compressed:
            if decomp.eof:  # zero padding, or a further gzip member
                compressed = compressed.lstrip(b"\0")
                if not compressed:
                    break
                decomp = zlib.decompressobj(_GZIP_WBITS)
            try:
                data = decomp.decompress(compressed)
            except zlib.error as exc:
                raise _damaged(exc) from exc
            if data:
                yield data
            compressed = decomp.unused_data
    if not decomp.eof:
        raise _cut("the dump ended before the end of its gzip stream")


def stream(name: str, limit: Optional[int] = None, local: Optional[str] = None):
    """Stream-parse a dump and yield typed records one at a time.

    Memory stays flat regardless of file size: bytes are inflated and parsed
    incrementally and each record's XML subtree is cleared right after it is
    yielded.

    Args:
        name: Entity name (``"labels"``) or full object key.
        limit: Stop after this many records (the network read also stops, so a
            smoke test never pulls the whole file).
        local: Parse this local ``.xml.gz`` path instead of fetching over HTTP
            (used for offline fixtures and the cache).

    Yields:
        :class:`~pydiscogs.models.Artist` / ``Label`` / ``Master`` / ``Release``.

    Raises:
        EOFError: the dump ended early and ``limit`` was not reached.
    """
    if local:
        # Offline/cached path: the entity is taken from ``name`` (no network),
        # and gzip.open already yields decompressed XML bytes.
        yield from stream_local(local, name, limit=limit)
        return

    dump = resolve(name)
    spec = get_spec(dump.entity)
    resp = transport.open_stream(dump.key)
    try:
        yield from _parse_xml_chunks(
            _inflate(_body(resp, 1 << 16)), spec.record_tag, spec.model, limit
        )
    finally:
        resp.close()


def stream_local(path: str, entity: str, limit: Optional[int] = None):
    """Stream-parse a local ``.xml.gz`` file for a known ``entity``.

    Convenience wrapper around :func:`stream` for fixtures whose filename does
    not encode the entity.
    """
    spec = get_spec(entity)
    def chunks(fh) -> Iterator[bytes]:
        try:
            yield from iter(lambda: fh.read(1 << 16), b"")
        except EOFError as exc:
            raise _cut(f"{path} ended before the end of its gzip stream") from exc
        except (zlib.error, gzip.BadGzipFile) as exc:
            raise _damaged(exc) from exc

    with gzip.open(path, "rb") as fh:
        yield from _parse_xml_chunks(
            chunks(fh),
            spec.record_tag,
            spec.model,
            limit,
        )


def checksums(year: Optional[int] = None) -> Dict[str, str]:
    """Return ``{filename: object_key}`` for the CHECKSUM files of a year.

    The contents are not fetched — only the index keys are returned, so callers
    can verify a cached download out of band if they wish.
    """
    if year is None:
        year = _latest_year()
    resp = transport.get(params={"prefix": f"data/{year}/"})
    out: Dict[str, str] = {}
    for m in re.finditer(r"\?download=([^\"']+_CHECKSUM\.txt)", resp.text):
        key = unescape(m.group(1)).replace("%2F", "/").replace("%2f", "/")
        out[key.rsplit("/", 1)[-1]] = key
    return out
