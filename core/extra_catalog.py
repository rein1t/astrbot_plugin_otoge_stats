"""Song-info-only catalogs for SDVX, jubeat, Groove Coaster and Taiko."""
from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone

from .parsers import _arcade_regions, _norm_artist, _safe_float, normalize_title, sanitize_and_merge_aliases

EXTRA_GAMES = ("sdvx", "jubeat", "gc", "taiko")
SONG_INFO_EXTRA_GAMES = (*EXTRA_GAMES, "iidx")
COVER_GAMES = ("sdvx", "jubeat", "gc")
NO_COVER_GAMES = ("taiko", "iidx")
EXTRA_LABELS = {"sdvx": "Sound Voltex", "jubeat": "jubeat", "gc": "Groove Coaster", "taiko": "太鼓达人", "iidx": "beatmania IIDX"}
EXTRA_SOURCES = ("tachi_sdvx", "tachi_jubeat", "taiko_wiki", "taiko_ese_aliases")
DIFFICULTIES = {
    "sdvx": dict(zip(
        "novice advanced exhaust maximum infinite gravity heavenly vivid exceed ultimate nabla".split(),
        "NOV ADV EXH MXM INF GRV HVN VVD XCD ULT NBL".split(),
    )),
    "jubeat": {"basic": "BSC", "advanced": "ADV", "extreme": "EXT"},
    "gc": {"simple": "SIMPLE", "normal": "NORMAL", "hard": "HARD", "extra": "EXTRA"},
    "taiko": {"easy": "EASY", "normal": "NORMAL", "hard": "HARD", "oni": "ONI", "ura_oni": "URA ONI"},
}
_TACHI_VERSIONS = {
    "sdvx": {"booth": "BOOTH", "inf": "II · INFINITE INFECTION", "gw": "III · GRAVITY WARS",
             "heaven": "IV · HEAVENLY HAVEN", "vivid": "VIVID WAVE", "exceed": "EXCEED GEAR", "nabla": "∇"},
    "jubeat": {"qubell": "Qubell", "ave": "Ave.", "beyond": "beyond the Ave."},
}
_TAIKO_CATEGORY_MAP = {
    "pops": "ポップス", "anime": "アニメ", "vocaloid": "ボーカロイド™曲", "variety": "バラエティ",
    "classic": "クラシック", "game": "ゲームミュージック", "namco": "ナムコオリジナル", "kids": "キッズ",
}


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _titles(value):
    if isinstance(value, str):
        return [_text(value)] if _text(value) else []
    return [s for v in value if (s := _text(v))] if isinstance(value, list) else []


def _rows(payload):
    if isinstance(payload, dict):
        payload = payload.get("songs")
    return [row for row in payload if isinstance(row, dict) and _text(row.get("title"))] if isinstance(payload, list) else []


def _alias_map(payload, *, ese=False):
    out = defaultdict(list)
    if isinstance(payload, dict):
        for title, values in payload.items():
            if ese:
                values = values.get("alias") if isinstance(values, dict) else None
            if isinstance(values, list) and (norm := normalize_title(title)):
                out[norm].extend(sanitize_and_merge_aliases(title, _titles(values)))
    return {k: v for k, v in out.items() if v}


def valid_extra_source(key, payload):
    """Reject HTTP 200 error envelopes and unusable payloads before replacing disk data."""
    if isinstance(payload, dict) and (
        payload.get("error") or payload.get("success") is False
        or any(k in payload and payload[k] not in (0, 200, "0", "200") for k in ("code", "status_code"))
    ):
        return False
    if key == "taiko_ese_aliases":
        return bool(_alias_map(payload, ese=True))
    if key == "taiko_wiki":
        rows = _rows(payload)
        try:
            for row in rows:
                _wiki_timestamp(row.get("addedDate"))
                _validate_wiki_bpm(row.get("bpm"))
        except (TypeError, OverflowError, ValueError, OSError):
            return False
        return any(_wiki_charts(r) for r in rows)
    if key.startswith("tachi_"):
        return any(_tachi_version(r) or _titles(r.get("altTitles")) or _titles(r.get("searchTerms"))
                   for r in _rows(payload))
    game = key.removeprefix("arcade_")
    return isinstance(payload, dict) and any(_arcade_charts(game, r) for r in _rows(payload))


def _id(value):
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    s = _text(value)
    return int(s) if s.isascii() and s.isdecimal() and len(s) <= 20 else None


def _chart(game, diff, level, kind, **fields):
    names = DIFFICULTIES[game]
    if diff not in names or not level or level in ("-", "—"):
        return None
    if game == "taiko":
        level = "★" + level.lstrip("★☆ ")
    return dict(difficulty=list(names).index(diff), difficulty_name=names[diff], level=level, type=kind, **fields)


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        result = _safe_float(value)
    except OverflowError:
        return None
    return result if result is not None and result > 0 else None


def _arcade_charts(game, row):
    charts = {}
    song_regions = _arcade_regions(row.get("regions"))
    sheets = row.get("sheets")
    for sheet in sheets if isinstance(sheets, list) else ():
        if not isinstance(sheet, dict):
            continue
        diff = _text(sheet.get("difficulty")).lower()
        kind = _text(sheet.get("type")).lower() or "std"
        if game == "taiko":
            diff = "ura_oni" if diff == "ura" or (diff == "oni" and kind == "ura") else diff
            kind = "ura" if diff == "ura_oni" else "std"
        level = _text(sheet.get("level"))
        if not level and (value := _number(sheet.get("level") or sheet.get("levelValue"))) is not None:
            level = f"{value:g}"
        regions = {**song_regions, **_arcade_regions(sheet.get("regions"))}
        if chart := _chart(game, diff, level, kind, regions=regions):
            charts.setdefault((chart["difficulty"], kind), chart)
    return charts


def _wiki_charts(row):
    courses = row.get("courses")
    charts = {}
    for diff, course in courses.items() if isinstance(courses, dict) else ():
        if not isinstance(course, dict) or (level := _number(course.get("level"))) is None:
            continue
        diff = "ura_oni" if diff == "ura" else diff
        kind = "ura" if diff == "ura_oni" else "std"
        branch = course.get("isBranched")
        if chart := _chart("taiko", diff, f"{level:g}", kind):
            if (combo := _number(course.get("maxCombo"))) is not None:
                chart["max_combo"] = int(combo)
            if (density := _number(course.get("maxDensity"))) is not None:
                chart["max_density"] = density
            if branch in (0, 1, "0", "1"):
                chart["is_branched"] = branch in (1, "1")
            charts[(chart["difficulty"], kind)] = chart
    return charts


def _validate_wiki_bpm(bpm):
    if bpm is None:
        return
    if not isinstance(bpm, dict):
        raise ValueError("invalid wiki BPM range")
    for key in ("min", "max"):
        value = bpm.get(key)
        if value is None:
            continue
        number = float(value)
        if isinstance(value, bool) or not math.isfinite(number) or not 0 <= number <= 100_000:
            raise ValueError("wiki BPM outside valid range")


def _wiki_timestamp(value):
    """Validate numeric epoch milliseconds; allow text dates and missing fields."""
    if not isinstance(value, (int, float)) and not _text(value).lstrip("+-").isdigit():
        return None
    epoch = float(value)
    return datetime.fromtimestamp(epoch / 1000, tz=timezone.utc).date() if epoch else None


def _wiki_date(value):
    try:
        date = _wiki_timestamp(value)
        return date.isoformat() if date else _text(value)
    except (OverflowError, ValueError, OSError):
        return ""


def _wiki_aliases(row):
    return [s for k in ("titleZhCN", "titleEn", "aliasEn", "romaji") for s in _titles(row.get(k))]


def _wiki_song(row, charts):
    title = _text(row["title"])
    genres = _titles(row.get("genre"))
    bpm = row.get("bpm")
    if isinstance(bpm, dict):
        bpm = {key: _number(bpm.get(key)) for key in ("min", "max")}
        if not any(bpm.values()):
            bpm = None
    song_no = row.get("songNo")
    numeric_id = _id(song_no)
    return dict(
        game="taiko", id=numeric_id if numeric_id is not None else (_text(song_no) or None),
        arcade_id=title, title=title, norm_title=normalize_title(title),
        artist=" / ".join(_titles(row.get("artists"))), category=_TAIKO_CATEGORY_MAP.get(genres[0], genres[0]) if genres else "",
        bpm=bpm, version=" / ".join(_titles(row.get("version"))), release_date=_wiki_date(row.get("addedDate")),
        image_name="", charts=list(charts.values()), aliases=_wiki_aliases(row),
    )


def _arcade_song(game, row):
    title = _text(row["title"])
    external_id = row.get("songId")
    return dict(
        game=game, id=_id(external_id), arcade_id=external_id, title=title, norm_title=normalize_title(title),
        artist=_text(row.get("artist")), category=_text(row.get("category")).strip("|"), bpm=row.get("bpm"),
        version=_text(row.get("version")), release_date=_text(row.get("releaseDate")),
        image_name=_text(row.get("imageName")) if game in COVER_GAMES else "", charts=list(_arcade_charts(game, row).values()),
        aliases=[],
    )


def _by_title(rows):
    index = defaultdict(list)
    for row in rows:
        index[normalize_title(row["title"])].append(row)
    return index


_CREDIT_SPLIT = re.compile(r"\s*(?:[×＆&／/、]|\b(?:feat(?:uring)?|ft|vs)\.?(?=\s|[^\x00-\x7f]|$))\s*", re.I)


def _credit_parts(artist):
    text = unicodedata.normalize("NFKC", _text(artist))
    return frozenset(filter(None, map(normalize_title, _CREDIT_SPLIT.split(text))))


def _unique_match(song, candidates, *, ambiguous=False, allow_credit_variants=False):
    artist = _norm_artist(song.get("artist"))
    exact = [r for r in candidates if artist and artist == _norm_artist(r.get("artist"))]
    if exact:
        return exact[0] if len(exact) == 1 else None
    credit = _credit_parts(song.get("artist"))
    ranked = [(r, _credit_parts(r.get("artist"))) for r in candidates]
    equal = [r for r, parts in ranked if parts and parts == credit]
    if equal:
        return equal[0] if len(equal) == 1 else None
    if allow_credit_variants and not ambiguous and len(ranked) == 1 and credit & ranked[0][1]:
        return ranked[0][0]
    if not ambiguous and len(candidates) == 1 and (not artist or not _norm_artist(candidates[0].get("artist"))):
        return candidates[0]
    return None


def _tachi_version(row):
    data = row.get("data")
    return _text(data.get("displayVersion")) if isinstance(data, dict) else ""


def build_extra_catalog(game, arcade_data, supplement=None, *, curated=None, ese=None):
    """Keep arcade IDs and covers; enrich fields without mutating the source snapshots."""
    songs = [_arcade_song(game, r) for r in _rows(arcade_data)]
    primary = _by_title(songs)
    curated_map = _alias_map(curated)
    if game == "taiko":
        wiki = _by_title(_wiki_song(r, charts) for r in _rows(supplement) if (charts := _wiki_charts(r)))
        matched = set()
        for song in songs:
            key = song["norm_title"]
            match = _unique_match(song, wiki.get(key, []), ambiguous=len(primary[key]) > 1, allow_credit_variants=True)
            if match is None or id(match) in matched:
                continue
            matched.add(id(match))
            for field in ("artist", "category", "version", "release_date", "bpm", "id"):
                if song[field] in (None, "") and match[field] not in (None, ""):
                    song[field] = match[field]
            charts = {(c["difficulty"], c["type"]): c for c in song["charts"]}
            for chart in match["charts"]:
                charts.setdefault((chart["difficulty"], chart["type"]), {}).update(chart)
            song["charts"] = list(charts.values())
            song["aliases"] = [match["title"], *match["aliases"]]
        for group in wiki.values():
            songs.extend(r for r in group if id(r) not in matched)
    elif game in _TACHI_VERSIONS:
        rows = _rows(supplement)
        tachi = _by_title(rows)
        term_songs = defaultdict(set)
        for row in rows:
            title_key = normalize_title(row["title"])
            for term in _titles(row.get("searchTerms")):
                term_songs[normalize_title(term)].add(title_key)
        for song in songs:
            key = song["norm_title"]
            match = _unique_match(song, tachi.get(key, []), ambiguous=len(primary[key]) > 1)
            if match is None:
                continue
            version = _tachi_version(match)
            song["version"] = song["version"] or _TACHI_VERSIONS[game].get(version.casefold(), version)
            credit = _credit_parts(match.get("artist"))
            artist = normalize_title(match.get("artist") or song["artist"])
            song["aliases"] = _titles(match.get("altTitles")) + [
                term for term in _titles(match.get("searchTerms"))
                if (key := normalize_title(term)) and key != artist and key not in credit
                and len(term_songs.get(key, ())) < 2
            ]

    ese_groups = defaultdict(list)
    if game == "taiko" and isinstance(ese, dict):
        owners = defaultdict(set)
        for i, song in enumerate(songs):
            for name in (song["title"], *sanitize_and_merge_aliases(song["title"], song["aliases"])):
                owners[normalize_title(name)].add(i)
        for title, row in ese.items():
            names = sanitize_and_merge_aliases(title, _titles(row.get("alias"))) if isinstance(row, dict) else []
            if names:
                # ESE may key the official Japanese title by its romanization.
                # Prefer its key; only use the reverse lookup if unambiguous.
                matches = owners.get(normalize_title(title)) or set().union(
                    *(owners.get(normalize_title(name), set()) for name in names)
                )
                if len(matches) == 1:
                    ese_groups[next(iter(matches))].extend([title, *names])
    for i, song in enumerate(songs):
        song["aliases"] = sanitize_and_merge_aliases(
            song["title"], curated_map.get(song["norm_title"]), song["aliases"], ese_groups.get(i),
        )
    return songs
