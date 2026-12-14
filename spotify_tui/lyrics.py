"""Synced lyrics lookup via the public LRCLIB API."""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field

import requests

LRCLIB_BASE = "https://lrclib.net/api"
_USER_AGENT = "spotify-tui/0.1.0"
_TIMEOUT = 8

_TIMESTAMP = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_OFFSET = re.compile(r"\[offset:\s*([+-]?\d+)\]", re.IGNORECASE)
_OTHER_TAG = re.compile(r"\[[A-Za-z#]+:[^\]]*\]")
_ANGLE_TAG = re.compile(r"<[^>]*>")

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": _USER_AGENT, "Accept": "application/json"})


@dataclass(frozen=True)
class LyricLine:
    time_ms: int
    text: str


@dataclass
class Lyrics:
    synced: list[LyricLine] = field(default_factory=list)
    plain: list[str] = field(default_factory=list)
    instrumental: bool = False

    @property
    def is_synced(self) -> bool:
        return bool(self.synced)

    @property
    def is_empty(self) -> bool:
        return not self.synced and not self.plain and not self.instrumental

    def index_at(self, progress_ms: float) -> int | None:
        if not self.synced:
            return None
        times = [line.time_ms for line in self.synced]
        index = bisect.bisect_right(times, progress_ms) - 1
        return index if index >= 0 else None


def _parse_synced(raw: str) -> list[LyricLine]:
    if not raw:
        return []

    offset = 0
    offset_match = _OFFSET.search(raw)
    if offset_match:
        try:
            offset = int(offset_match.group(1))
        except ValueError:
            offset = 0

    lines: list[LyricLine] = []
    for raw_line in raw.splitlines():
        stamps = list(_TIMESTAMP.finditer(raw_line))
        if not stamps:
            continue
        text = _TIMESTAMP.sub("", raw_line)
        text = _OTHER_TAG.sub("", text)
        text = _ANGLE_TAG.sub("", text).strip()
        if not text:
            continue
        for stamp in stamps:
            minutes = int(stamp.group(1))
            seconds = int(stamp.group(2))
            fraction = stamp.group(3) or "0"
            milliseconds = int(fraction.ljust(3, "0")[:3])
            time_ms = minutes * 60_000 + seconds * 1_000 + milliseconds + offset
            lines.append(LyricLine(max(0, time_ms), text))

    lines.sort(key=lambda line: line.time_ms)
    deduped: list[LyricLine] = []
    for line in lines:
        if deduped and deduped[-1].time_ms == line.time_ms and deduped[-1].text == line.text:
            continue
        deduped.append(line)
    return deduped


def _from_record(record: dict) -> Lyrics | None:
    synced = _parse_synced(record.get("syncedLyrics") or "")
    plain = [
        line.strip()
        for line in (record.get("plainLyrics") or "").splitlines()
        if line.strip()
    ]
    instrumental = bool(record.get("instrumental"))
    if not synced and not plain and not instrumental:
        return None
    return Lyrics(synced=synced, plain=plain, instrumental=instrumental)


def _title_variants(title: str) -> list[str]:
    variants = [title.strip()]
    cleaned = re.sub(r"\s*[\(\[].*?[\)\]]", "", title)
    cleaned = re.sub(r"\s+-\s+(?:remaster(?:ed)?|live|radio edit|mono|stereo).*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.strip()
    if cleaned and cleaned.lower() not in {value.lower() for value in variants}:
        variants.append(cleaned)
    return [value for value in variants if value]


def _get_exact(title: str, artist: str, album: str, duration_s: int | None) -> Lyrics | None:
    params: dict[str, object] = {"artist_name": artist, "track_name": title}
    if album:
        params["album_name"] = album
    if duration_s:
        params["duration"] = duration_s
    try:
        response = _SESSION.get(f"{LRCLIB_BASE}/get", params=params, timeout=_TIMEOUT)
    except requests.RequestException:
        return None
    if response.status_code != 200:
        return None
    try:
        return _from_record(response.json())
    except ValueError:
        return None


def _search(title: str, artist: str, duration_s: int | None) -> Lyrics | None:
    params: dict[str, object] = {"track_name": title}
    if artist:
        params["artist_name"] = artist
    try:
        response = _SESSION.get(f"{LRCLIB_BASE}/search", params=params, timeout=_TIMEOUT)
    except requests.RequestException:
        return None
    if response.status_code != 200:
        return None
    try:
        records = response.json()
    except ValueError:
        return None
    if not isinstance(records, list):
        return None

    candidates: list[tuple[int, int, dict]] = []
    for record in records:
        if not isinstance(record, dict):
            continue
        if not (
            record.get("syncedLyrics")
            or record.get("plainLyrics")
            or record.get("instrumental")
        ):
            continue
        record_duration = record.get("duration")
        if duration_s and record_duration:
            diff = abs(int(record_duration) - duration_s)
        else:
            diff = 999
        candidates.append((0 if record.get("syncedLyrics") else 1, diff, record))

    if not candidates:
        return None
    close = [candidate for candidate in candidates if candidate[1] <= 5]
    pool = close or candidates
    pool.sort(key=lambda candidate: (candidate[0], candidate[1]))
    return _from_record(pool[0][2])


def fetch_lyrics(
    title: str,
    artist: str,
    album: str = "",
    duration_ms: int = 0,
) -> Lyrics | None:
    title = (title or "").strip()
    if not title:
        return None
    artist = (artist or "").split(",")[0].strip()
    duration_s = round(duration_ms / 1000) if duration_ms else None

    for variant in _title_variants(title):
        lyrics = _get_exact(variant, artist, album, duration_s)
        if lyrics:
            return lyrics
        lyrics = _search(variant, artist, duration_s)
        if lyrics:
            return lyrics
    return None
