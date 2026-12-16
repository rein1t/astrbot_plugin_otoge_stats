"""榜单共用的成绩字段与融合曲库索引。"""
from __future__ import annotations

from .parsers import normalize_title
from .rating import safe_num

DIFFICULTIES = {
    "maimai": ("Basic", "Advanced", "Expert", "Master", "Re:Master"),
    "chunithm": ("Basic", "Advanced", "Expert", "Master", "Ultima"),
    "ongeki": ("Basic", "Advanced", "Expert", "Master", "Lunatic"),
}


def first(data, *keys, default=None):
    return next((data[k] for k in keys if k in data and data[k] not in (None, "")), default)


def rows(value):
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def number_id(value):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return value if isinstance(value, str) and value else None


def chart_type(value, sid=None):
    if not value:
        return "dx" if isinstance(sid, int) and sid >= 10000 else "standard"
    return "dx" if str(value).lower() in ("dx", "deluxe") else "standard"


def _artists_compatible(rec_artist, song_artist):
    a = normalize_title(rec_artist)
    b = normalize_title(song_artist)
    if not a or not b:
        return True
    return a == b


class BoardCatalog:
    def __init__(self, catalog, game, *, prefer_game_ids=False):
        self.game = game
        self.prefer_game_ids = prefer_game_ids
        self.by_title = {}
        self.by_id = {}
        self.by_canonical_id = {}
        self.by_game_id = {}
        songs = catalog.get(game) if isinstance(catalog, dict) else catalog
        songs = [song for song in rows(songs) if song.get("game", game) == game]
        for song in songs:
            for title in (song.get("title"), song.get("norm_title")):
                if title:
                    self.by_title.setdefault(normalize_title(title), []).append(song)
            canonical_id = number_id(song.get("id"))
            if type(canonical_id) is int:
                self.by_canonical_id.setdefault(canonical_id, []).append(song)
            for sid in {number_id(s) for s in (song.get("id"), song.get("arcade_id")) if s is not None}:
                self.by_id.setdefault(sid, []).append(song)
        for song in songs:
            aliases = [number_id(song.get("in_game_id"))]
            for field in ("alt_ids", "in_game_ids"):
                value = song.get(field)
                if isinstance(value, list):
                    aliases.extend(number_id(raw) for raw in value)
            for sid in {raw for raw in aliases if type(raw) is int and raw > 0}:
                candidates = self.by_id.setdefault(sid, [])
                if not any(candidate is song for candidate in candidates):
                    candidates.append(song)
                if prefer_game_ids:
                    self.by_game_id.setdefault(sid, []).append(song)

    def _chart(self, song, diff, kind):
        return next((c for c in rows(song.get("charts")) if number_id(c.get("difficulty")) == diff
                     and (kind is None or chart_type(c.get("type"), number_id(song.get("id"))) == kind)), {})

    def _match(self, title, sid, diff, kind, artist="", canonical_sid=None):
        # 已标准化的 RinNET 记录用规范 ID，而不是重新解释原始 ID 的命名空间。
        if type(canonical_sid) is int:
            for song in self.by_canonical_id.get(canonical_sid, ()):
                if (not title or normalize_title(title) == normalize_title(song.get("title"))) and (
                    _artists_compatible(artist, song.get("artist"))
                ):
                    chart = self._chart(song, diff, kind)
                    if chart:
                        return song, chart
        ids = (sid, sid - 10000) if kind == "dx" and isinstance(sid, int) and sid >= 10000 else (sid,)
        # Title Server IDs can collide with LXNS IDs. Prefer the explicit SEGA IDs in direct mode.
        direct = self.by_game_id.get(sid, ()) if self.prefer_game_ids else ()
        by_id = list(direct) or [s for candidate in ids for s in self.by_id.get(candidate, ())]
        by_title = list(self.by_title.get(normalize_title(title), ())) if title else []
        if by_title and not by_id:
            # 数字 ID 未命中曲库时，若双方均有曲师则必须曲师兼容，避免同名异曲被折叠到同一规范 ID。
            by_title = [s for s in by_title if _artists_compatible(artist, s.get("artist"))]
            norm_artist = normalize_title(artist)
            if norm_artist:
                by_title.sort(key=lambda s: normalize_title(s.get("artist")) != norm_artist)
        # 跨服 ID 可能不同，曲名匹配优先；重名时尽量选择 ID 和谱面均匹配的项。
        candidates = sorted(by_title, key=lambda s: s not in by_id) if by_title else by_id
        for song in candidates:
            chart = self._chart(song, diff, kind)
            if chart:
                return song, chart
        return (candidates[0], {}) if candidates else ({}, {})

    def enrich(self, row, *, prefer_jp=True, prefer_source_const: bool = False):
        sid = number_id(first(row, "song_id", "id", "musicId", "mid"))
        title = first(row, "title", "song_name", "musicName", default="")
        level = row.get("level")
        diff = number_id(first(row, "difficulty", "level_index", "levelIndex", default=level))
        if self.game == "ongeki" and diff == 10:
            diff = 4
        names = DIFFICULTIES[self.game]
        if not isinstance(diff, int) or not 0 <= diff < len(names) or (sid is None and not title):
            return None
        kind = chart_type(first(row, "chart_type", "type"), sid) if self.game == "maimai" else None
        artist = first(row, "artist", "artistName", default="")
        song, chart = self._match(title, sid, diff, kind, artist, row.get("canonical_song_id"))
        title = song.get("title") or title
        canonical_sid = number_id(song.get("id")) if song else None
        if not isinstance(canonical_sid, int) or isinstance(canonical_sid, bool):
            canonical_sid = sid if isinstance(sid, int) and not isinstance(sid, bool) else None
        row_constants = [row.get(k) for k in ("chart_const", "level_value", "ds", "constant")]
        if prefer_jp and prefer_source_const:
            constants = [chart.get("jp_constant"), *row_constants, chart.get("level_value")]
        elif prefer_jp:
            constants = [chart.get("jp_constant"), chart.get("level_value"), *row_constants]
        else:
            constants = [chart.get("level_value"), *row_constants, chart.get("jp_constant")]
        const = next((v for raw in constants if (v := safe_num(raw)) > 0), 0.0)
        enriched = dict(row, song_id=sid, canonical_song_id=canonical_sid, title=title, song_name=title,
                        norm_title=song.get("norm_title") or normalize_title(title),
                        artist=song.get("artist") or first(row, "artist", "artistName", default=""),
                        difficulty=diff, level_index=diff, difficulty_name=names[diff],
                        level=chart.get("level") or (level if isinstance(level, str) and level != str(diff) else ""),
                        chart_const=const, level_value=const,
                        image_name=chart.get("image_name") or song.get("image_name") or row.get("image_name") or "")
        if kind is not None:
            enriched.update(chart_type=kind, type=kind)
            # 仅在来源未提供 is_new，或曲库明确标记为新曲（is_new=True）时采纳曲库划分；绝不用缺失/False 覆盖来源 B15。
            is_new = first(chart, "is_new", default=song.get("is_new"))
            if enriched.get("is_new") is None:
                if is_new is not None:
                    enriched["is_new"] = bool(is_new)
            elif is_new is True:
                enriched["is_new"] = True
        if self.game == "ongeki":
            enriched["version"] = song.get("version")
            enriched["max_plat_score"] = first(chart, "max_plat_score")
            enriched["notes_total"] = first(chart, "notes_total", "combo", default=(chart.get("notes") or {}).get("total"))
        if self.game == "chunithm":
            enriched["version"] = song.get("version") or row.get("version")
            chunirec = chart.get("chunirec")
            if isinstance(chunirec, dict):
                for key in ("sss_pct", "sss_plus_pct"):
                    raw_rate = chunirec.get(key)
                    if isinstance(raw_rate, bool) or raw_rate is None or raw_rate == "":
                        enriched[key] = None
                    else:
                        try:
                            val = float(raw_rate)
                            enriched[key] = val if val == val else None
                        except (TypeError, ValueError):
                            enriched[key] = None
            else:
                enriched.setdefault("sss_pct", None)
                enriched.setdefault("sss_plus_pct", None)
        return enriched


def record_key(row):
    return row["norm_title"] or ("id", row["song_id"])


def chuni_record_key(row):
    """CHUNITHM 去重键：优先使用规范数字 song_id，缺失时回退到曲名+曲师+难度。"""
    cid = row.get("canonical_song_id")
    if not isinstance(cid, int) or isinstance(cid, bool):
        cid = number_id(row.get("song_id"))
    if isinstance(cid, int) and not isinstance(cid, bool):
        return ("id", cid, row["difficulty"])
    norm_title = row.get("norm_title") or normalize_title(row.get("title", ""))
    norm_artist = normalize_title(row.get("artist", ""))
    return ("title_artist", norm_title, norm_artist, row["difficulty"])
