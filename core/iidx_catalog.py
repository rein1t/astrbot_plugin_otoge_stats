"""IIDX song-info inputs: Tachi primary sheets and optional textage BPM."""
from __future__ import annotations

import html
import math
import re
import unicodedata
from collections import defaultdict

from .extra_catalog import _credit_parts, _id, _text, _titles
from .parsers import normalize_title, sanitize_and_merge_aliases

IIDX_TACHI_FILES = {
    "tachi_iidx": "songs-iidx.json",
    "tachi_iidx_sp": "charts-iidx-sp.json",
    "tachi_iidx_dp": "charts-iidx-dp.json",
}
IIDX_BPM_SOURCE = "iidx_bpm"
IIDX_SOURCES = (*IIDX_TACHI_FILES, IIDX_BPM_SOURCE)
IIDX_DIFFICULTIES = ("BEGINNER", "NORMAL", "HYPER", "ANOTHER", "LEGGENDARIA")

# Separate tag, subtitle and accent so the card need not infer anything from display text.
_VERSIONS = dict(enumerate((
    ("1st style", 0x81C8FF), ("2nd style", 0xFFB77B), ("3rd style", 0x89D9CB),
    ("4th style", 0xBBADFF), ("5th style", 0xFF9CBC), ("6th style", 0xD4E99D),
    ("7th style", 0xFFA47C), ("8th style", 0x9CE4F5), ("9th style", 0x79A8FA),
    ("10th style", 0xFEC585), ("IIDX RED", 0xFF737C), ("HAPPY SKY", 0x58DDFF),
    ("DistorteD", 0xC198FF), ("GOLD", 0xFFCE54), ("DJ TROOPERS", 0xC3D887),
    ("EMPRESS", 0xFF89DD), ("SIRIUS", 0x8CCAFF), ("Resort Anthem", 0x67F4D0),
    ("Lincle", 0xFFDB8B), ("tricoro", 0xFF9C99), ("SPADA", 0xEF9294),
    ("PENDUAL", 0xCFBCFF), ("copula", 0xFFD975), ("SINOBUZ", 0xFF9E89),
    ("CANNON BALLERS", 0xFFB55C), ("Rootage", 0x9CDEB6), ("HEROIC VERSE", 0xC6E993),
    ("BISTROVER", 0xF5BC91), ("CastHour", 0x90C3FC), ("RESIDENT", 0xA5FBAC),
    ("EPOLIS", 0x70E7F2), ("Pinky Crush", 0xF976BB), ("Sparkle Shower", 0xF3E67D),
    ("ZINRAI", 0xFFA05B),
), 1))
_SPECIAL_VERSIONS = {
    "sub": ("SUBSTREAM", "substream", 0x9CEFD4),
    "inf": ("HOME STYLE", "INFINITAS", 0xA1C5FF),
    "inf2020": ("HOME STYLE / 2020", "INFINITAS (2020)", 0x8FDFFF),
}


def iidx_generation(version):
    code = _text(version).casefold()
    number = _id(code)
    if number in _VERSIONS:
        name, rgb = _VERSIONS[number]
        suffix = "th" if 11 <= number % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
        tag, label = f"{number}{suffix} STYLE", f"{number} {name}"
    else:
        tag, name, rgb = _SPECIAL_VERSIONS.get("sub" if code == "substream" else code,
                                              ("ARCADE STYLE", code.upper() or "ARCADE", 0xA9B7F7))
        label = name
    return tag, name, label, (rgb >> 16, rgb >> 8 & 255, rgb & 255)


def _song_id(value):
    """Tachi uses opaque S… IDs; also accept older numeric seed IDs."""
    if (number := _positive_id(value)) is not None:
        return str(number)
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", value) else None


def _positive_id(value):
    number = _id(value)
    return number if number is not None and 0 < number < 10**20 else None


def _game_ids(value):
    values = value if isinstance(value, list) else [value]
    return list(dict.fromkeys(n for v in values if (n := _positive_id(v)) is not None))


def validate_iidx_songs(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("IIDX 曲库为空或格式无效")
    ids = set()
    for row in rows:
        if not isinstance(row, dict) or not _text(row.get("title")) or not isinstance(row.get("data"), dict):
            raise ValueError("IIDX 曲库条目格式无效")
        sid = _song_id(row.get("id"))
        if not sid or sid in ids:
            raise ValueError("IIDX 曲库 ID 无效或重复")
        ids.add(sid)
    return rows


def compact_iidx_charts(rows, *, known_song_ids=None):
    """Discard variants and the original payload; return a JSON-safe song -> sheets map."""
    if not isinstance(rows, list):
        raise ValueError("IIDX 谱面表格式无效")
    by_song = defaultdict(dict)
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("isPrimary"), bool):
            raise ValueError("IIDX 谱面标记无效")
        if row["isPrimary"] is not True:
            continue
        difficulty = row.get("difficulty")
        sid = _song_id(row.get("songID"))
        level = _positive_id(row.get("level")) or _positive_id(row.get("levelNum"))
        data = row.get("data")
        if not sid or not _text(difficulty) or not isinstance(data, dict):
            raise ValueError("IIDX 正式谱面字段无效")
        chart = {"difficulty": difficulty, "level": level}
        if (notes := data.get("notecount")) is not None:
            if type(notes) is not int or notes < 0:
                raise ValueError("IIDX 谱面 notecount 无效")
            chart["notecount"] = notes
        if (raw_ids := data.get("inGameID")) is not None:
            values = raw_ids if isinstance(raw_ids, list) else [raw_ids]
            if not values or any(type(n) is not int or _positive_id(n) is None for n in values):
                raise ValueError("IIDX 谱面 inGameID 无效")
            ids = list(dict.fromkeys(values))
            chart["inGameID"] = ids[0] if len(ids) == 1 else ids
        for key in ("ncTier", "hcTier", "dpTier"):
            if (tier := data.get(key)) is not None:
                text = _text(tier.get("text")) if isinstance(tier, dict) else ""
                # Validate display text, not a fixed tier vocabulary (e.g. Tachi has 11差).
                if not text or not text.isprintable():
                    raise ValueError(f"IIDX 谱面 {key}.text 无效")
                chart[key] = text
        if difficulty in IIDX_DIFFICULTIES:
            if level is None or level > 12:
                raise ValueError("IIDX 正式谱面等级无效")
            by_song[sid].setdefault(difficulty, chart)
    if not by_song:
        raise ValueError("IIDX 谱面表无可用正式谱面")
    if known_song_ids and known_song_ids.isdisjoint(by_song):
        raise ValueError("IIDX 谱面表没有可关联的 songID")
    return {sid: list(charts.values()) for sid, charts in by_song.items()}


# These tables are JS, not JSON. Recognize only literal fields, comments and
# textage's decorative .fontcolor("…") suffix; never execute source code.
_JS_STRING = r'''(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')'''
_JS_ROW = re.compile(rf"^\s*(?P<key>{_JS_STRING})\s*:\s*\[(?P<fields>.*)\]\s*,?\s*(?://.*)?$")
_JS_FIELD = re.compile(rf"\s*(?P<value>{_JS_STRING}|-?[0-9]+|null|undefined|SS)?"
                       rf"(?:\.fontcolor\(\s*{_JS_STRING}\s*\))?\s*(?:/\*.*?\*/\s*)*(?P<sep>,|$)")
_JS_ESCAPE = re.compile(r"\\(?:u([\da-fA-F]{4})|x([\da-fA-F]{2})|(.))")
_HTML = re.compile(r"<[^>]*>")
_BPM = re.compile(r"([0-9]+(?:\.[0-9]+)?)(?:\s*[-~–—−]\s*([0-9]+(?:\.[0-9]+)?))?")


def _js_value(text):
    if not text or text in ("null", "undefined", "SS"):
        return None
    if text[0] in "\"'":
        return _JS_ESCAPE.sub(lambda m: chr(int(m[1] or m[2], 16)) if m[1] or m[2] else
                              {"n": "\n", "r": "\r", "t": "\t"}.get(m[3], m[3]), text[1:-1])
    return int(text)


def _textage_rows(payload, table, min_fields):
    text = payload.decode("cp932")  # Windows Shift-JIS, including Japanese display punctuation.
    match = re.search(rf"\b{table}\s*=\s*\{{(.*?)^\s*\}}\s*;", text, re.M | re.S)
    if match is None:
        raise ValueError(f"textage {table} 数据表缺失或截断")
    for line in match[1].splitlines():
        if not line.strip() or line.lstrip().startswith("//"):
            continue
        row = _JS_ROW.fullmatch(line)
        if not row:
            raise ValueError(f"textage {table} 行格式无效")
        fields = row["fields"]
        values = []
        pos = 0
        while field := _JS_FIELD.match(fields, pos):
            values.append(_js_value(field["value"]))
            pos = field.end()
            if not field["sep"]:
                break
        if pos != len(fields) or len(values) < min_fields:
            raise ValueError(f"textage {table} 字段格式无效")
        yield _js_value(row["key"]), values


def _plain(text):
    return _HTML.sub("", html.unescape(_text(text))).strip()


def _bpm(text):
    if not (match := _BPM.fullmatch(unicodedata.normalize("NFKC", _plain(text)))):
        return None
    lo, hi = float(match[1]), float(match[2] or match[1])
    return (lo, hi) if math.isfinite(hi) and 0 < lo <= hi <= 100_000 else None


def parse_textage_bpm(titles, data):
    bpms = {}
    for key, row in _textage_rows(data, "datatbl", 12):
        value = row[11]
        if value is None or (isinstance(value, str)
                             and unicodedata.normalize("NFKC", _plain(value)) in ("", "-", "—", "–", "?")):
            continue
        if (bpm := _bpm(value)) is None:
            raise ValueError(f"textage datatbl BPM 无效（{key}）")
        bpms[key] = bpm
    by_id, by_title, id_titles = defaultdict(set), defaultdict(set), defaultdict(set)
    for key, row in _textage_rows(titles, "titletbl", 6):
        if key not in bpms:
            continue
        bpm = bpms[key]
        # textage sometimes splits a long title into title and subtitle fields.
        title, subtitle = _plain(row[5]), _plain(row[6]) if len(row) > 6 else ""
        norm = normalize_title(title + " " + subtitle)
        if (sid := _positive_id(row[1])) is not None:
            by_id[str(sid)].add(bpm)
            if norm:
                id_titles[str(sid)].add(norm)
        if norm:
            by_title[norm].add(bpm)
    result = {key: {k: list(next(iter(v))) for k, v in values.items() if len(v) == 1}
              for key, values in (("by_id", by_id), ("by_title", by_title))}
    if not any(result.values()):
        raise ValueError("textage BPM 表无可用数据")
    return {**result, "id_titles": {k: sorted(v) for k, v in id_titles.items()}}


def textage_ids_compatible(songs, id_titles):
    """Detect upstream renumbering (e.g. FLOWER is Tachi 20053, textage 2008).

    Require a substantial sample; a few alternate spellings on their own
    must not defeat exact numerical lookup in otherwise compatible feeds.
    """
    shared, agreeing = set(), set()
    for song in songs:
        for sid in map(str, song["in_game_ids"]):
            if sid in id_titles:
                shared.add(sid)
                if song["norm_title"] in id_titles[sid]:
                    agreeing.add(sid)
    return len(shared) < 20 or 2 * len(agreeing) >= len(shared)


def _community_aliases(rows):
    groups, owners, artists = {}, defaultdict(set), set()
    for row in rows:
        title = normalize_title(row["title"])
        # Include names only present in altTitles, and don't treat multiple rows
        # of the same normalized song title as separate owners.
        terms = _titles(row.get("altTitles")) + _titles(row.get("searchTerms"))
        groups[_song_id(row["id"])] = terms
        owners[title].add(title)
        for term in terms:
            owners[normalize_title(term)].add(title)
        artists.update(_credit_parts(row.get("artist")))
        artists.add(normalize_title(row.get("artist")))
    return {sid: [term for term in terms if (key := normalize_title(term)) and key not in artists
                  and len(owners[key]) == 1] for sid, terms in groups.items()}


def build_iidx_catalog(songs, sp, dp, bpm, curated=None):
    rows = songs if isinstance(songs, list) else []
    community = _community_aliases(rows)
    bpm = bpm or {}
    curated = curated or {}
    output = []
    for row in rows:
        title = row["title"]
        norm = normalize_title(title)
        sid = _song_id(row["id"])
        version = _text(row["data"].get("displayVersion"))
        charts = []
        for kind, by_song in (("sp", sp), ("dp", dp)):
            for chart in (by_song or {}).get(sid, ()):
                diff = chart["difficulty"]
                charts.append({**chart, "type": kind, "difficulty_name": diff,
                               "difficulty": IIDX_DIFFICULTIES.index(diff), "level": str(chart["level"])})
        ids = list(dict.fromkeys(n for chart in charts for n in _game_ids(chart.get("inGameID"))))
        output.append(dict(
            game="iidx", id=sid, arcade_id=min(ids, default=None), in_game_ids=ids,
            title=title, norm_title=norm, artist=_text(row.get("artist")),
            category=_text(row["data"].get("genre")), display_version=version, version=iidx_generation(version)[2],
            bpm=None, image_name="", charts=charts,
            aliases=sanitize_and_merge_aliases(title, _titles(curated.get(title)), community[sid]),
        ))
    id_titles = bpm.get("id_titles", {})
    same_id_space = textage_ids_compatible(output, id_titles)
    by_id, by_title = bpm.get("by_id", {}), bpm.get("by_title", {})
    for song in output:
        ids = song["in_game_ids"]
        if ids and same_id_space:
            # All chart IDs (including INFINITAS IDs) can be used. If this
            # release omits a known ID, don't guess from a same-name song.
            matches = {tuple(by_id[gid]) for gid in map(str, ids)
                       if gid in by_id and song["norm_title"] in id_titles.get(gid, ())}
            pair = next(iter(matches)) if len(matches) == 1 else None
        else:
            pair = by_title.get(song["norm_title"])
        if pair:
            song["bpm"] = dict(zip(("min", "max"), pair))
    return output
