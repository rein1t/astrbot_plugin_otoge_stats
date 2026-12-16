# -*- coding: utf-8 -*-
"""纯函数数据解析与多源曲库融合模块（无 AstrBot 运行时依赖）。"""

from __future__ import annotations

import math
import re
import statistics
import unicodedata
from html.parser import HTMLParser
from typing import Any, Iterable

MAI_DIFF_NAMES = {
    0: "BASIC",
    1: "ADVANCED",
    2: "EXPERT",
    3: "MASTER",
    4: "Re:MASTER",
}

CHU_DIFF_NAMES = {
    0: "BASIC",
    1: "ADVANCED",
    2: "EXPERT",
    3: "MASTER",
    4: "ULTIMA",
}

_MAI_STD_PREFIXES = (
    ("lev_bas", 0),
    ("lev_adv", 1),
    ("lev_exp", 2),
    ("lev_mas", 3),
    ("lev_remas", 4),
)

_MAI_DX_PREFIXES = (
    ("dx_lev_bas", 0),
    ("dx_lev_adv", 1),
    ("dx_lev_exp", 2),
    ("dx_lev_mas", 3),
    ("dx_lev_remas", 4),
)

_CHU_PREFIXES = (
    ("lev_bas", 0),
    ("lev_adv", 1),
    ("lev_exp", 2),
    ("lev_mas", 3),
    ("lev_ult", 4),
)

_CHUNIREC_DIFF_MAP = {
    "exp": 2,
    "expert": 2,
    "mas": 3,
    "master": 3,
    "ult": 4,
    "ultima": 4,
}

_NON_ALNUM_RE = re.compile(r"[^\w\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]+", re.UNICODE)


def normalize_title(title: Any) -> str:
    """将曲名归一化为用于跨源精确/模糊匹配的键。"""
    if not isinstance(title, str):
        return ""
    nfkc = unicodedata.normalize("NFKC", title).strip().lower()
    if not nfkc:
        return ""
    compact = _NON_ALNUM_RE.sub("", nfkc)
    return compact if compact else re.sub(r"\s+", "", nfkc)


def _safe_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _safe_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        if isinstance(val, str):
            val = val.replace(",", "").strip()
            if not val:
                return None
        num = float(val)
        if not math.isfinite(num):
            return None
        return int(num)
    except (TypeError, ValueError, OverflowError):
        return None


def _format_jp_diff(cn_const: float | None, jp_const: float | None) -> tuple[float | None, str]:
    if jp_const is None:
        return None, ""
    if cn_const is None:
        return None, f"日服定数 {jp_const:.1f}"
    diff = round(jp_const - cn_const, 1)
    if diff > 0:
        return diff, f"日服升 +{diff:.1f} -> {jp_const:.1f}"
    if diff < 0:
        return diff, f"日服降 {diff:.1f} -> {jp_const:.1f}"
    return 0.0, f"与国服一致 ({jp_const:.1f})"


class _ChunirecTableParser(HTMLParser):
    """使用标准库 html.parser 解析 chunirec.net/stat/records/{exp,mas,ult} 表格。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[dict[str, Any]]] = []
        self._in_tr = False
        self._has_th = False
        self._in_td = False
        self._in_a = False
        self._current_row: list[dict[str, Any]] = []
        self._current_cell_texts: list[str] = []
        self._current_a_texts: list[str] = []
        self._current_data_val: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        if tag_l == "tr":
            self._in_tr = True
            self._has_th = False
            self._current_row = []
        elif tag_l == "th" and self._in_tr:
            self._has_th = True
        elif tag_l == "td" and self._in_tr:
            self._in_td = True
            self._current_cell_texts = []
            self._current_a_texts = []
            self._current_data_val = None
            for k, v in attrs:
                if k.lower() == "data-val":
                    self._current_data_val = v
                    break
        elif tag_l == "a" and self._in_td:
            self._in_a = True

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l == "a" and self._in_a:
            self._in_a = False
        elif tag_l == "td" and self._in_td:
            self._in_td = False
            text = "".join(self._current_cell_texts).strip()
            a_text = "".join(self._current_a_texts).strip()
            self._current_row.append(
                {
                    "text": text,
                    "a_text": a_text,
                    "data_val": self._current_data_val,
                }
            )
        elif tag_l == "tr" and self._in_tr:
            self._in_tr = False
            if not self._has_th and self._current_row:
                self.rows.append(self._current_row)

    def handle_data(self, data: str) -> None:
        if not self._in_td:
            return
        self._current_cell_texts.append(data)
        if self._in_a:
            self._current_a_texts.append(data)


def parse_chunirec_html(html: str, diff_name: str) -> list[dict[str, Any]]:
    """解析 chunirec 统计页面 HTML，返回每首谱面的达成率记录。"""
    if not html:
        return []
    parser = _ChunirecTableParser()
    parser.feed(html)
    parser.close()

    diff_norm = str(diff_name or "").strip().lower()
    records: list[dict[str, Any]] = []
    stat_keys = (
        "max_pct",
        "sss_plus_pct",
        "sss_pct",
        "ss_plus_pct",
        "ss_pct",
        "s_pct",
        "aj_pct",
        "fc_pct",
    )

    for row in parser.rows:
        if len(row) < 13:
            continue
        title = row[0]["a_text"] or row[0]["text"]
        if not title:
            continue
        constant = _safe_float(row[3]["text"])
        players = _safe_int(row[4]["text"])
        if constant is None or players is None or players <= 0:
            continue

        rec: dict[str, Any] = {
            "title": title,
            "norm_title": normalize_title(title),
            "difficulty": diff_norm or row[1]["text"].strip().lower(),
            "level": row[2]["text"].strip(),
            "constant": round(constant, 1),
            "players": players,
        }
        for idx, key in enumerate(stat_keys, start=5):
            raw_val = row[idx]["data_val"]
            count = _safe_int(raw_val)
            if count is None:
                count = _safe_int(row[idx]["text"])
            rec[key] = round((count / players) * 100.0, 2) if count is not None else 0.0
        records.append(rec)
    return records


def compute_chunirec_verdicts(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按同定数（精确到 0.1）分组计算中位数 鸟率（SSS 率），并给出诈称/雅迪判定。"""
    buckets: dict[float, list[float]] = {}
    for rec in records:
        players = _safe_int(rec.get("players")) or 0
        const = _safe_float(rec.get("constant"))
        sss = _safe_float(rec.get("sss_pct"))
        if players >= 200 and const is not None and sss is not None:
            key = round(const, 1)
            buckets.setdefault(key, []).append(sss)

    medians = {
        key: round(statistics.median(vals), 2)
        for key, vals in buckets.items()
        if vals
    }

    result: list[dict[str, Any]] = []
    for rec in records:
        item = dict(rec)
        players = _safe_int(item.get("players")) or 0
        const = _safe_float(item.get("constant"))
        sss = _safe_float(item.get("sss_pct"))
        key = round(const, 1) if const is not None else None
        median = medians.get(key) if key is not None else None

        if players < 200 or median is None or sss is None:
            item["median_sss"] = median
            item["sss_diff"] = None
            item["verdict"] = "样本不足"
        else:
            diff = round(sss - median, 2)
            item["median_sss"] = median
            item["sss_diff"] = diff
            if diff <= -8.0 or (median > 0 and sss <= median * 0.6 and diff <= -3.0):
                item["verdict"] = "偏难/疑似诈称"
            elif diff >= 8.0 or (median > 0 and sss >= median * 1.4 and diff >= 3.0):
                item["verdict"] = "偏易/分奴雅迪"
            else:
                item["verdict"] = "符合定数"
        result.append(item)
    return result


def _extract_song_list(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, dict):
        songs = raw.get("songs")
        if isinstance(songs, list):
            return [x for x in songs if isinstance(x, dict)]
    return []


def _extract_alias_map(raw: Any) -> dict[int, list[str]]:
    alias_map: dict[int, list[str]] = {}
    if isinstance(raw, dict):
        if "aliases" in raw and isinstance(raw["aliases"], list):
            items = raw["aliases"]
        else:
            for k, v in raw.items():
                sid = _safe_int(k)
                if sid is not None and isinstance(v, list):
                    alias_map[sid] = [str(a) for a in v if a]
            return alias_map
    elif isinstance(raw, list):
        items = raw
    else:
        return alias_map

    for item in items:
        if not isinstance(item, dict):
            continue
        sid = _safe_int(item.get("song_id") if "song_id" in item else item.get("id"))
        vals = item.get("aliases")
        if sid is not None and isinstance(vals, list):
            alias_map[sid] = [str(a) for a in vals if a]
    return alias_map


_NOISE_ALIASES = frozenset({
    "雅迪",
    "大粪",
    "傻逼",
    "煞笔",
    "屎",
    "粪便",
    "儿歌",
    "老婆",
    "老公",
    "妈妈",
    "出生",
    "答辩",
    "大便",
})


def _safe_alias_id(val: Any) -> int | None:
    if isinstance(val, bool) or val is None or isinstance(val, float):
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        s = val.strip()
        if not s or not s.isascii():
            return None
        if s[0] in "+-":
            return int(s) if len(s) > 1 and s[1:].isdigit() else None
        return int(s) if s.isdigit() else None
    return None


def _clean_alias_items(raw_list: Any) -> list[str]:
    if not isinstance(raw_list, list):
        return []
    out: list[str] = []
    for item in raw_list:
        if not isinstance(item, str):
            continue
        s = item.strip()
        if s:
            out.append(s)
    return out


def parse_yuzu_aliases(raw: Any) -> tuple[dict[int, list[str]], dict[str, list[str]]]:
    """解析柚子舞萌别名接口数据，返回 (by_id, by_title)。"""
    by_id: dict[int, list[str]] = {}
    by_title: dict[str, list[str]] = {}
    if isinstance(raw, dict):
        items = raw.get("content")
        if not isinstance(items, list):
            items = raw.get("songs")
    elif isinstance(raw, list):
        items = raw
    else:
        return by_id, by_title

    if not isinstance(items, list):
        return by_id, by_title

    for item in items:
        if not isinstance(item, dict):
            continue
        vals = _clean_alias_items(item.get("Alias") if "Alias" in item else item.get("aliases"))
        if not vals:
            continue
        sid = _safe_alias_id(
            item.get("SongID")
            if "SongID" in item
            else (item.get("song_id") if "song_id" in item else item.get("id"))
        )
        if sid is not None:
            by_id.setdefault(sid, []).extend(vals)
        name = str(item.get("Name") or item.get("name") or item.get("title") or "").strip()
        if name:
            norm = normalize_title(name)
            if norm:
                by_title.setdefault(norm, []).extend(vals)
    return by_id, by_title


def parse_community_chu_aliases(raw: Any) -> dict[int, list[str]]:
    """解析 AmethystTim/chunithm-alias 社区中二别名库，按整数 cid 索引。"""
    alias_map: dict[int, list[str]] = {}
    if isinstance(raw, dict):
        items = raw.get("songs")
        if not isinstance(items, list):
            items = raw.get("aliases")
    elif isinstance(raw, list):
        items = raw
    else:
        return alias_map

    if not isinstance(items, list):
        return alias_map

    for item in items:
        if not isinstance(item, dict):
            continue
        cid = _safe_alias_id(
            item.get("cid")
            if "cid" in item
            else (item.get("song_id") if "song_id" in item else item.get("id"))
        )
        vals = _clean_alias_items(item.get("aliases") if "aliases" in item else item.get("Alias"))
        if cid is not None and vals:
            alias_map.setdefault(cid, []).extend(vals)
    return alias_map


def parse_gcm_tsv_aliases(tsv_text: str) -> dict[str, list[str]]:
    """解析 GCM-bot TSV 别名表（标准曲名\\t别名1\\t别名2...），按 normalize_title 归集。"""
    if not isinstance(tsv_text, str):
        return {}
    cleaned = tsv_text.lstrip("\ufeff")
    if not cleaned.strip():
        return {}
    alias_map: dict[str, list[str]] = {}
    for line in cleaned.splitlines():
        if not line or not line.strip():
            continue
        cols = line.split("\t")
        norm = normalize_title(cols[0])
        if not norm:
            continue
        vals = [c.strip() for c in cols[1:] if c.strip()]
        if vals:
            alias_map.setdefault(norm, []).extend(vals)
    return alias_map


def _merge_gcm_maps(*maps: dict[str, list[str]] | None) -> dict[str, list[str]]:
    merged: dict[str, list[str]] = {}
    for m in maps:
        if not isinstance(m, dict):
            continue
        for k, vals in m.items():
            if not k or not isinstance(vals, list):
                continue
            merged.setdefault(k, []).extend(vals)
    return merged


def sanitize_and_merge_aliases(
    title: str,
    *groups: Iterable[str] | tuple[Iterable[str] | None, bool] | None,
    filter_noise: bool = True,
) -> list[str]:
    """清洗并按组优先级保序去重合并别名；支持 (aliases, apply_noise_filter) 覆写。"""
    title_cf = unicodedata.normalize("NFKC", str(title or "")).strip().casefold()
    seen: set[str] = set()
    result: list[str] = []

    for group in groups:
        if group is None:
            continue
        group_filter = filter_noise
        items: Iterable[str] | None
        if isinstance(group, tuple) and len(group) == 2 and isinstance(group[1], bool):
            items, group_filter = group
        else:
            items = group  # type: ignore[assignment]
        if items is None:
            continue

        for raw in items:
            if raw is None or isinstance(raw, bool):
                continue
            s = str(raw).strip()
            if not s or len(s) > 32:
                continue
            nfkc_cf = unicodedata.normalize("NFKC", s).casefold()
            if title_cf and nfkc_cf == title_cf:
                continue
            if group_filter and nfkc_cf in _NOISE_ALIASES:
                continue
            dedup_key = normalize_title(s) or nfkc_cf
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            result.append(s)

    return result


def _maimai_fit_verdict(cn_const: float | None, fit_diff: float | None) -> tuple[float | None, str]:
    if cn_const is None or fit_diff is None:
        return None, ""
    diff = round(fit_diff - cn_const, 2)
    if diff >= 0.25:
        return diff, "疑似诈称"
    if diff <= -0.25:
        return diff, "疑似雅迪/分奴曲"
    return diff, "符合定数"


def _parse_otoge_maimai_charts(
    item: dict[str, Any], prefixes: tuple[tuple[str, int], ...], chart_type: str
) -> list[dict[str, Any]]:
    charts: list[dict[str, Any]] = []
    for prefix, diff_idx in prefixes:
        lv = item.get(prefix)
        jp_const = _safe_float(item.get(f"{prefix}_i"))
        total_notes = _safe_int(item.get(f"{prefix}_notes"))
        if not lv and jp_const is None and total_notes is None:
            continue
        notes_detail = None
        if total_notes is not None:
            notes_detail = {
                "total": total_notes,
                "tap": _safe_int(item.get(f"{prefix}_notes_tap")),
                "hold": _safe_int(item.get(f"{prefix}_notes_hold")),
                "slide": _safe_int(item.get(f"{prefix}_notes_slide")),
                "touch": _safe_int(item.get(f"{prefix}_notes_touch")),
                "break": _safe_int(item.get(f"{prefix}_notes_break")),
            }
        charts.append(
            {
                "type": chart_type,
                "difficulty": diff_idx,
                "difficulty_name": MAI_DIFF_NAMES.get(diff_idx, str(diff_idx)),
                "level": str(lv or ""),
                "level_value": None,
                "jp_constant": round(jp_const, 1) if jp_const is not None else None,
                "jp_diff": None,
                "jp_diff_label": f"日服定数 {jp_const:.1f}" if jp_const is not None else "",
                "note_designer": str(item.get(f"{prefix}_designer") or ""),
                "notes": notes_detail,
                "fit_diff": None,
                "fit_delta": None,
                "fit_verdict": "",
            }
        )
    return charts


def build_maimai_catalog(
    lxns_songs: Any,
    lxns_aliases: Any,
    df_stats: Any,
    otoge_mai: Any,
    arcade_data: dict[str, Any] | None = None,
    yuzu_aliases: Any = None,
    gcm_aliases: dict[str, list[str]] | None = None,
) -> list[dict[str, Any]]:
    """融合 arcade-songs 主曲库、落雪国服曲库、别名、水鱼拟合与 otoge-db。"""
    songs_raw = _extract_song_list(lxns_songs)
    alias_map = _extract_alias_map(lxns_aliases)
    if (
        isinstance(yuzu_aliases, tuple)
        and len(yuzu_aliases) == 2
        and isinstance(yuzu_aliases[0], dict)
        and isinstance(yuzu_aliases[1], dict)
    ):
        yuzu_by_id, yuzu_by_title = yuzu_aliases
    else:
        yuzu_by_id, yuzu_by_title = parse_yuzu_aliases(yuzu_aliases)
    gcm_map = gcm_aliases if isinstance(gcm_aliases, dict) else {}

    def _mai_aliases(title: str, norm_title: str, sid: int | None) -> list[str]:
        lxns_grp = alias_map.get(sid, []) if sid is not None else []
        if sid is not None and sid in yuzu_by_id:
            yuzu_grp = yuzu_by_id[sid]
        else:
            yuzu_grp = yuzu_by_title.get(norm_title, []) if norm_title else []
        gcm_grp = gcm_map.get(norm_title, []) if norm_title else []
        return sanitize_and_merge_aliases(
            title,
            (lxns_grp, False),
            (yuzu_grp, True),
            (gcm_grp, True),
        )

    df_charts = df_stats.get("charts", {}) if isinstance(df_stats, dict) else {}

    otoge_by_title: dict[str, dict[str, Any]] = {}
    if isinstance(otoge_mai, list):
        for item in otoge_mai:
            if isinstance(item, dict) and item.get("title"):
                key = normalize_title(item["title"])
                if key and key not in otoge_by_title:
                    otoge_by_title[key] = item

    matched_otoge_keys: set[str] = set()
    catalog: list[dict[str, Any]] = []

    for song in songs_raw:
        sid = _safe_int(song.get("id"))
        title = str(song.get("title") or "").strip()
        if not title:
            continue
        norm_title = normalize_title(title)
        otoge_item = otoge_by_title.get(norm_title)
        if otoge_item is not None:
            matched_otoge_keys.add(norm_title)

        diffs_raw = song.get("difficulties") or {}
        charts_out: list[dict[str, Any]] = []

        for chart_type, prefix_list in (("standard", _MAI_STD_PREFIXES), ("dx", _MAI_DX_PREFIXES)):
            diff_items = diffs_raw.get(chart_type) if isinstance(diffs_raw, dict) else []
            if not isinstance(diff_items, list):
                continue

            # 水鱼 chart_stats key：Standard 用 str(sid)，DX 用 str(sid + 10000)（若 sid < 10000）
            df_list: list[Any] = []
            if sid is not None and isinstance(df_charts, dict):
                if chart_type == "standard":
                    df_list = df_charts.get(str(sid)) or []
                else:
                    dx_key = str(sid + 10000) if sid < 10000 else str(sid)
                    df_list = df_charts.get(dx_key) or []
                    if not df_list and sid >= 10000:
                        df_list = df_charts.get(str(sid)) or []

            otoge_prefix_by_diff = {d: p for p, d in prefix_list}

            for c in diff_items:
                if not isinstance(c, dict):
                    continue
                d_idx = _safe_int(c.get("difficulty"))
                if d_idx is None:
                    continue
                cn_const = _safe_float(c.get("level_value"))
                fit_diff = None
                avg_ach = None
                if isinstance(df_list, list) and 0 <= d_idx < len(df_list):
                    stat_entry = df_list[d_idx]
                    if isinstance(stat_entry, dict):
                        fit_diff = _safe_float(stat_entry.get("fit_diff"))
                        avg_ach = _safe_float(stat_entry.get("avg"))
                fit_delta, fit_verdict = _maimai_fit_verdict(cn_const, fit_diff)

                jp_const = None
                if otoge_item is not None and d_idx in otoge_prefix_by_diff:
                    p = otoge_prefix_by_diff[d_idx]
                    jp_const = _safe_float(otoge_item.get(f"{p}_i"))
                jp_diff, jp_diff_label = _format_jp_diff(cn_const, jp_const)

                charts_out.append(
                    {
                        "type": chart_type,
                        "difficulty": d_idx,
                        "difficulty_name": MAI_DIFF_NAMES.get(d_idx, str(d_idx)),
                        "level": str(c.get("level") or ""),
                        "level_value": round(cn_const, 1) if cn_const is not None else None,
                        "jp_constant": round(jp_const, 1) if jp_const is not None else None,
                        "jp_diff": jp_diff,
                        "jp_diff_label": jp_diff_label,
                        "note_designer": str(c.get("note_designer") or ""),
                        "notes": c.get("notes") if isinstance(c.get("notes"), dict) else None,
                        "fit_diff": round(fit_diff, 2) if fit_diff is not None else None,
                        "fit_delta": fit_delta,
                        "fit_verdict": fit_verdict,
                        "avg": round(avg_ach, 2) if avg_ach is not None else None,
                    }
                )

        catalog.append(
            {
                "game": "maimai",
                "id": sid,
                "title": title,
                "norm_title": norm_title,
                "artist": str(song.get("artist") or ""),
                "genre": str(song.get("genre") or ""),
                "bpm": song.get("bpm"),
                "aliases": _mai_aliases(title, norm_title, sid),
                "jp_only": False,
                "charts": charts_out,
            }
        )

    # 收录 otoge-db 独有的日服未配信新曲
    for norm_title, item in otoge_by_title.items():
        if norm_title in matched_otoge_keys:
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        charts_out = _parse_otoge_maimai_charts(item, _MAI_STD_PREFIXES, "standard")
        charts_out.extend(_parse_otoge_maimai_charts(item, _MAI_DX_PREFIXES, "dx"))
        if not charts_out:
            continue
        catalog.append(
            {
                "game": "maimai",
                "id": None,
                "title": title,
                "norm_title": norm_title,
                "artist": str(item.get("artist") or ""),
                "genre": str(item.get("catcode") or ""),
                "bpm": item.get("bpm"),
                "aliases": _mai_aliases(title, norm_title, None),
                "jp_only": True,
                "charts": charts_out,
            }
        )

    return _merge_arcade_catalog(
        catalog,
        "maimai",
        arcade_data,
        otoge_by_title=otoge_by_title,
        extra_aliases_fn=lambda s: _mai_aliases(s["title"], s["norm_title"], s.get("id")),
    )


def _extract_otoge_chu_notes(item: dict[str, Any], prefix: str) -> dict[str, Any] | None:
    total = _safe_int(item.get(f"{prefix}_notes"))
    if total is None:
        return None
    return {
        "total": total,
        "tap": _safe_int(item.get(f"{prefix}_notes_tap")),
        "hold": _safe_int(item.get(f"{prefix}_notes_hold")),
        "slide": _safe_int(item.get(f"{prefix}_notes_slide")),
        "air": _safe_int(item.get(f"{prefix}_notes_air")),
        "flick": _safe_int(item.get(f"{prefix}_notes_flick")),
    }


def build_chunithm_catalog(
    lxns_songs: Any,
    lxns_aliases: Any,
    df_chu_music: Any,
    otoge_chu: Any,
    chunirec_stats: Any,
    arcade_data: dict[str, Any] | None = None,
    community_aliases: Any = None,
    gcm_aliases: dict[str, list[str]] | None = None,
) -> list[dict[str, Any]]:
    """融合 arcade-songs 主曲库、落雪 ID/别名、水鱼物量、otoge-db 与 chunirec。"""
    songs_raw = _extract_song_list(lxns_songs)
    alias_map = _extract_alias_map(lxns_aliases)
    if (
        isinstance(community_aliases, dict)
        and all(isinstance(k, int) for k in community_aliases.keys())
    ):
        comm_map = community_aliases
    else:
        comm_map = parse_community_chu_aliases(community_aliases)
    gcm_map = gcm_aliases if isinstance(gcm_aliases, dict) else {}

    def _chu_aliases(title: str, norm_title: str, sid: int | None) -> list[str]:
        lxns_grp = alias_map.get(sid, []) if sid is not None else []
        comm_grp = comm_map.get(sid, []) if sid is not None else []
        gcm_grp = gcm_map.get(norm_title, []) if norm_title else []
        return sanitize_and_merge_aliases(
            title,
            (lxns_grp, False),
            (comm_grp, True),
            (gcm_grp, True),
        )

    df_by_id: dict[int, dict[str, Any]] = {}
    if isinstance(df_chu_music, list):
        for item in df_chu_music:
            if isinstance(item, dict):
                sid = _safe_int(item.get("id"))
                if sid is not None:
                    df_by_id[sid] = item

    otoge_by_id: dict[int, dict[str, Any]] = {}
    otoge_by_title: dict[str, dict[str, Any]] = {}
    otoge_list: list[dict[str, Any]] = []
    if isinstance(otoge_chu, list):
        for item in otoge_chu:
            if not isinstance(item, dict):
                continue
            otoge_list.append(item)
            sid = _safe_int(item.get("id"))
            if sid is not None:
                otoge_by_id[sid] = item
            norm = normalize_title(item.get("title"))
            if norm and norm not in otoge_by_title:
                otoge_by_title[norm] = item

    # chunirec 统计：若尚未计算 verdict，则补算一次
    rec_list: list[dict[str, Any]] = []
    if isinstance(chunirec_stats, list):
        rec_list = [r for r in chunirec_stats if isinstance(r, dict)]
        if rec_list and "verdict" not in rec_list[0]:
            rec_list = compute_chunirec_verdicts(rec_list)

    chunirec_index: dict[tuple[str, int], dict[str, Any]] = {}
    for r in rec_list:
        norm = r.get("norm_title") or normalize_title(r.get("title"))
        d_raw = str(r.get("difficulty") or "").strip().lower()
        d_idx = _CHUNIREC_DIFF_MAP.get(d_raw)
        if norm and d_idx is not None:
            chunirec_index[(norm, d_idx)] = r

    otoge_prefix_by_diff = {d: p for p, d in _CHU_PREFIXES}
    matched_otoge_ids: set[int] = set()
    matched_otoge_titles: set[str] = set()
    catalog: list[dict[str, Any]] = []

    for song in songs_raw:
        sid = _safe_int(song.get("id"))
        title = str(song.get("title") or "").strip()
        if not title:
            continue
        norm_title = normalize_title(title)

        df_item = df_by_id.get(sid) if sid is not None else None
        df_charts = df_item.get("charts") if isinstance(df_item, dict) else None

        otoge_item = otoge_by_id.get(sid) if sid is not None else None
        if otoge_item is None:
            otoge_item = otoge_by_title.get(norm_title)
        if otoge_item is not None:
            oid = _safe_int(otoge_item.get("id"))
            if oid is not None:
                matched_otoge_ids.add(oid)
            onorm = normalize_title(otoge_item.get("title"))
            if onorm:
                matched_otoge_titles.add(onorm)

        diffs_raw = song.get("difficulties") or []
        charts_out: list[dict[str, Any]] = []
        if isinstance(diffs_raw, list):
            for c in diffs_raw:
                if not isinstance(c, dict):
                    continue
                d_idx = _safe_int(c.get("difficulty"))
                if d_idx is None:
                    continue
                cn_const = _safe_float(c.get("level_value"))
                designer = str(c.get("note_designer") or "")

                # 水鱼补全总物量 combo 与谱师
                combo = None
                if isinstance(df_charts, list) and 0 <= d_idx < len(df_charts):
                    dc = df_charts[d_idx]
                    if isinstance(dc, dict):
                        combo = _safe_int(dc.get("combo"))
                        if not designer and dc.get("charter"):
                            designer = str(dc["charter"])

                # otoge-db 补全日服定数、细分物量与谱师
                jp_const = None
                notes_detail = None
                if otoge_item is not None and d_idx in otoge_prefix_by_diff:
                    p = otoge_prefix_by_diff[d_idx]
                    jp_const = _safe_float(otoge_item.get(f"{p}_i"))
                    notes_detail = _extract_otoge_chu_notes(otoge_item, p)
                    if not designer and otoge_item.get(f"{p}_designer"):
                        designer = str(otoge_item[f"{p}_designer"])

                if notes_detail is None and combo is not None:
                    notes_detail = {"total": combo}
                elif notes_detail is not None and combo is not None and not notes_detail.get("total"):
                    notes_detail["total"] = combo

                jp_diff, jp_diff_label = _format_jp_diff(cn_const, jp_const)
                crec = chunirec_index.get((norm_title, d_idx))
                if crec is None and otoge_item is not None:
                    crec = chunirec_index.get((normalize_title(otoge_item.get("title")), d_idx))

                charts_out.append(
                    {
                        "difficulty": d_idx,
                        "difficulty_name": CHU_DIFF_NAMES.get(d_idx, str(d_idx)),
                        "level": str(c.get("level") or ""),
                        "level_value": round(cn_const, 1) if cn_const is not None else None,
                        "jp_constant": round(jp_const, 1) if jp_const is not None else None,
                        "jp_diff": jp_diff,
                        "jp_diff_label": jp_diff_label,
                        "note_designer": designer,
                        "combo": combo if combo is not None else (notes_detail.get("total") if notes_detail else None),
                        "notes": notes_detail,
                        "chunirec": {
                            "constant": crec.get("constant"),
                            "sss_plus_pct": crec.get("sss_plus_pct"),
                            "sss_pct": crec.get("sss_pct"),
                            "fc_pct": crec.get("fc_pct"),
                            "aj_pct": crec.get("aj_pct"),
                            "players": crec.get("players"),
                            "verdict": crec.get("verdict"),
                            "median_sss": crec.get("median_sss"),
                            "sss_diff": crec.get("sss_diff"),
                        }
                        if crec
                        else None,
                    }
                )

        catalog.append(
            {
                "game": "chunithm",
                "id": sid,
                "title": title,
                "norm_title": norm_title,
                "artist": str(song.get("artist") or ""),
                "genre": str(song.get("genre") or ""),
                "bpm": song.get("bpm"),
                "aliases": _chu_aliases(title, norm_title, sid),
                "jp_only": False,
                "charts": charts_out,
            }
        )

    # 收录 otoge-db 独有的日服未配信中二新曲
    for item in otoge_list:
        oid = _safe_int(item.get("id"))
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        norm_title = normalize_title(title)
        if (oid is not None and oid in matched_otoge_ids) or norm_title in matched_otoge_titles:
            continue

        charts_out = []
        for prefix, d_idx in _CHU_PREFIXES:
            lv = item.get(prefix)
            jp_const = _safe_float(item.get(f"{prefix}_i"))
            notes_detail = _extract_otoge_chu_notes(item, prefix)
            if not lv and jp_const is None and notes_detail is None:
                continue
            crec = chunirec_index.get((norm_title, d_idx))
            charts_out.append(
                {
                    "difficulty": d_idx,
                    "difficulty_name": CHU_DIFF_NAMES.get(d_idx, str(d_idx)),
                    "level": str(lv or ""),
                    "level_value": None,
                    "jp_constant": round(jp_const, 1) if jp_const is not None else None,
                    "jp_diff": None,
                    "jp_diff_label": f"日服定数 {jp_const:.1f}" if jp_const is not None else "",
                    "note_designer": str(item.get(f"{prefix}_designer") or ""),
                    "combo": notes_detail.get("total") if notes_detail else None,
                    "notes": notes_detail,
                    "chunirec": {
                        "constant": crec.get("constant"),
                        "sss_plus_pct": crec.get("sss_plus_pct"),
                        "sss_pct": crec.get("sss_pct"),
                        "fc_pct": crec.get("fc_pct"),
                        "aj_pct": crec.get("aj_pct"),
                        "players": crec.get("players"),
                        "verdict": crec.get("verdict"),
                        "median_sss": crec.get("median_sss"),
                        "sss_diff": crec.get("sss_diff"),
                    }
                    if crec
                    else None,
                }
            )
        if not charts_out:
            continue
        catalog.append(
            {
                "game": "chunithm",
                "id": oid,
                "title": title,
                "norm_title": norm_title,
                "artist": str(item.get("artist") or ""),
                "genre": str(item.get("catname") or ""),
                "bpm": item.get("bpm"),
                "aliases": _chu_aliases(title, norm_title, oid),
                "jp_only": True,
                "charts": charts_out,
            }
        )

    return _merge_arcade_catalog(
        catalog,
        "chunithm",
        arcade_data,
        chunirec_index,
        otoge_by_title,
        extra_aliases_fn=lambda s: _chu_aliases(s["title"], s["norm_title"], s.get("id")),
    )


def extract_arcade_versions(arcade_data: dict[str, Any] | None) -> list[dict[str, Any]]:
    """保留上游版本顺序及元数据；纯字符串版本名包装为字典。"""
    versions = arcade_data.get("versions") if isinstance(arcade_data, dict) else None
    if not isinstance(versions, list):
        return []
    return [dict(v) if isinstance(v, dict) else {"version": v}
            for v in versions if isinstance(v, dict) or (isinstance(v, str) and v)]


_ARCADE_DIFFICULTIES = {"basic": 0, "advanced": 1, "expert": 2, "master": 3,
                        "remaster": 4, "ultima": 4, "lunatic": 4}
_ONGEKI_DIFF_NAMES = {**CHU_DIFF_NAMES, 4: "LUNATIC"}
_CHUNIREC_FIELDS = ("constant", "sss_plus_pct", "sss_pct", "fc_pct", "aj_pct", "players",
                    "verdict", "median_sss", "sss_diff")


def _arcade_regions(value: Any) -> dict[str, bool]:
    if isinstance(value, dict):
        return {str(k): v for k, v in value.items() if isinstance(v, bool)}
    if isinstance(value, list):
        return {v: True for v in value if isinstance(v, str) and v}
    return {}


def _arcade_song(raw: dict[str, Any], game: str) -> dict[str, Any]:
    title = str(raw.get("title") or "").strip()
    category = str(raw.get("category") or "")
    arcade_id = raw.get("songId")
    names = {"maimai": MAI_DIFF_NAMES, "chunithm": CHU_DIFF_NAMES, "ongeki": _ONGEKI_DIFF_NAMES}[game]
    regions = _arcade_regions(raw.get("regions"))
    charts: list[dict[str, Any]] = []
    sheets = raw.get("sheets")
    for sheet in sheets if isinstance(sheets, list) else []:
        if not isinstance(sheet, dict):
            continue
        sheet_regions = _arcade_regions(sheet.get("regions"))
        for region, available in sheet_regions.items():
            regions[region] = regions.get(region, False) or available
        kind = normalize_title(sheet.get("type"))
        diff = normalize_title(sheet.get("difficulty"))
        is_lunatic = game == "ongeki" and "lunatic" in (kind, diff)
        idx = 4 if is_lunatic else _ARCADE_DIFFICULTIES.get(diff)
        if idx is None or (idx == 4 and not is_lunatic and diff != normalize_title(names[4])):
            continue
        if game == "maimai":
            kind = {"std": "standard", "deluxe": "dx"}.get(kind, kind or "standard")
        counts = sheet.get("noteCounts")
        notes = {k: _safe_int(v) for k, v in counts.items()} if isinstance(counts, dict) else {}
        jp_constant = _safe_float(sheet.get("internalLevelValue"))
        level_value = _safe_float(sheet.get("levelValue"))
        chart = {
            "type": kind, "difficulty": idx, "difficulty_name": names[idx],
            "level": str(sheet.get("level") or ""),
            # 舞萌/中二的 level_value 仍专指国服定数。
            "level_value": level_value if game == "ongeki" else None,
            "jp_level_value": level_value, "jp_constant": jp_constant,
            "jp_diff": None, "jp_diff_label": _format_jp_diff(None, jp_constant)[1],
            "note_designer": str(sheet.get("noteDesigner") or ""),
            "notes": notes or None, "notes_total": notes.get("total"), "regions": sheet_regions,
        }
        if game == "ongeki":
            chart.update(difficulty_key=names[idx].lower(), bells=notes.get("bell"), is_lunatic=is_lunatic)
        elif game == "chunithm":
            chart["combo"] = chart["notes_total"]
        charts.append(chart)
    return {
        "game": game, "id": _safe_int(arcade_id), "arcade_id": arcade_id,
        "title": title, "norm_title": normalize_title(title),
        "artist": str(raw.get("artist") or ""), "genre": category, "category": category,
        "bpm": raw.get("bpm"), "aliases": [], "jp_only": game != "ongeki",
        "version": raw.get("version"), "release_date": raw.get("releaseDate"),
        "is_new": raw.get("isNew") if isinstance(raw.get("isNew"), bool) else None, "image_name": str(raw.get("imageName") or ""),
        "regions": regions, "charts": charts,
    }


def _merge_arcade_catalog(
    catalog: list[dict[str, Any]], game: str, arcade_data: dict[str, Any] | None,
    chunirec_index: dict[tuple[str, int], dict[str, Any]] | None = None,
    otoge_by_title: dict[str, dict[str, Any]] | None = None,
    extra_aliases_fn: Any = None,
) -> list[dict[str, Any]]:
    if arcade_data is None:
        return catalog

    def chart_key(chart: dict[str, Any]) -> tuple[Any, Any]:
        return chart.get("type") if game == "maimai" else None, chart["difficulty"]

    by_title: dict[str, list[dict[str, Any]]] = {}
    for song in catalog:
        by_title.setdefault(song["norm_title"], []).append(song)
        song.update(version=None, release_date=None, is_new=None, image_name="", regions={})
        for chart in song["charts"]:
            chart["notes_total"] = (chart.get("notes") or {}).get("total")

    matched: set[int] = set()
    for raw in _extract_song_list(arcade_data):
        arcade = _arcade_song(raw, game)
        norm = arcade["norm_title"]
        if not norm:
            continue
        candidates = [s for s in by_title.get(norm, ()) if id(s) not in matched]
        # 跨站点 ID 不一定同源；先按归一化曲名匹配，重名时再用曲师 / ID 区分。
        artist = normalize_title(arcade["artist"])
        same_artist = [s for s in candidates if artist and normalize_title(s["artist"]) == artist]
        matches = same_artist or candidates
        same_id = [s for s in matches if arcade["id"] is not None and s["id"] == arcade["id"]]
        matches = same_id or matches
        if len(matches) != 1:
            song = arcade
            if callable(extra_aliases_fn):
                song["aliases"] = extra_aliases_fn(song)
            catalog.append(song)
        else:
            song = matches[0]
            matched.add(id(song))
            if song["id"] is None:
                song["id"] = arcade["id"]
            for field in ("artist", "genre", "bpm"):
                song[field] = song[field] or arcade[field]
            for field in ("arcade_id", "category", "version", "release_date", "is_new", "image_name", "regions"):
                song[field] = arcade[field]
            existing = {chart_key(c): c for c in song["charts"]}
            for ac in arcade["charts"]:
                k = chart_key(ac)
                previous = existing.get(k)
                if previous is None:
                    song["charts"].append(ac)
                    existing[k] = ac
                    continue
                for field in ("level", "note_designer"):
                    previous[field] = previous.get(field) or ac[field]
                previous.update(jp_level_value=ac["jp_level_value"], regions=ac["regions"])
                if ac["jp_constant"] is not None:
                    previous["jp_constant"] = ac["jp_constant"]
                    previous["jp_diff"], previous["jp_diff_label"] = _format_jp_diff(
                        previous["level_value"], ac["jp_constant"]
                    )
                if ac["notes"]:
                    notes = {**(previous.get("notes") or {}),
                             **{k: v for k, v in ac["notes"].items() if v is not None}}
                    previous.update(notes=notes or None, notes_total=notes.get("total"))
                    if game == "chunithm" and previous.get("combo") is None:
                        previous["combo"] = previous["notes_total"]

        otoge = (otoge_by_title or {}).get(norm)
        if otoge:
            for chart in song["charts"]:
                if chart.get("jp_constant") is not None:
                    continue
                prefixes = _CHU_PREFIXES if game == "chunithm" else (
                    _MAI_DX_PREFIXES if chart.get("type") == "dx" else _MAI_STD_PREFIXES
                )
                prefix = next((p for p, idx in prefixes if idx == chart["difficulty"]), None)
                fallback = _safe_float(otoge.get(f"{prefix}_i")) if prefix else None
                if fallback is not None:
                    chart["jp_constant"] = round(fallback, 1)
                    chart["jp_diff"], chart["jp_diff_label"] = _format_jp_diff(chart.get("level_value"), fallback)

        if chunirec_index:
            for chart in song["charts"]:
                record = chunirec_index.get((norm, chart["difficulty"]))
                if record and not chart.get("chunirec"):
                    chart["chunirec"] = {key: record.get(key) for key in _CHUNIREC_FIELDS}
    return catalog


def build_ongeki_catalog(
    arcade_data: dict[str, Any] | None,
    curated_aliases: dict[str, list[str]] | None = None,
    gcm_aliases: dict[str, list[str]] | None = None,
) -> list[dict[str, Any]]:
    """构建音击曲库（与舞萌/中二一样以列表保存谱面），并挂载精选与 GCM 别名。"""
    curated_by_norm: dict[str, list[str]] = {}
    if isinstance(curated_aliases, dict):
        for raw_title, vals in curated_aliases.items():
            if not isinstance(vals, list):
                continue
            norm = normalize_title(raw_title)
            if norm:
                curated_by_norm.setdefault(norm, []).extend(vals)
    gcm_map = gcm_aliases if isinstance(gcm_aliases, dict) else {}

    catalog: list[dict[str, Any]] = []
    for raw in _extract_song_list(arcade_data):
        if not str(raw.get("title") or "").strip():
            continue
        song = _arcade_song(raw, "ongeki")
        norm = song["norm_title"]
        curated_grp = curated_by_norm.get(norm, []) if norm else []
        gcm_grp = gcm_map.get(norm, []) if norm else []
        song["aliases"] = sanitize_and_merge_aliases(
            song["title"],
            (curated_grp, False),
            (gcm_grp, True),
        )
        catalog.append(song)
    return catalog


def _norm_artist(artist: Any) -> str:
    if not isinstance(artist, str):
        return ""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", artist).strip()).casefold()


_TACHI_SEGA_NAMES = {"maimai": MAI_DIFF_NAMES, "chunithm": CHU_DIFF_NAMES, "ongeki": _ONGEKI_DIFF_NAMES}


def _tachi_chart_level(chart, data):
    history = data.get("levelHistory")
    refresh = history.get("refresh") if isinstance(history, dict) else None
    for row in (refresh, chart, data):
        if not isinstance(row, dict):
            continue
        value = row.get("levelNum")
        if not isinstance(value, bool) and (number := _safe_float(value)) is not None and number > 0:
            return str(row.get("level") or chart.get("level") or f"{number:g}"), number
    return str(chart.get("level") or ""), None


def _tachi_sega_int(value):
    if type(value) is int:
        return value if 0 < value <= 0xFFFFFFFF else None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value):
        return _tachi_sega_int(int(value))
    return None


def compact_tachi_sega_ids(songs, charts, game):
    """Join on Tachi's internal ID and retain only the fields needed for SEGA lookups."""
    if not isinstance(songs, list) or not isinstance(charts, list):
        raise ValueError("Tachi SEGA 曲库或谱面格式无效")
    difficulty = {normalize_title(name): idx for idx, name in _TACHI_SEGA_NAMES[game].items()}
    if game == "ongeki":
        difficulty["remaster"] = 4
    by_id = {}
    for song in songs:
        if (not isinstance(song, dict) or not isinstance(song.get("id"), (str, int))
                or not normalize_title(song.get("title"))):
            continue
        artist, data = song.get("artist"), song.get("data")
        entry = dict(title=song["title"].strip(), artist=artist if isinstance(artist, str) else "")
        version = data.get("displayVersion") if isinstance(data, dict) else None
        if isinstance(version, str) and version.strip():
            entry["version"] = version.strip()
        by_id[str(song["id"])] = entry
    for chart in charts:
        if not isinstance(chart, dict):
            continue
        song = by_id.get(str(chart.get("songID")))
        data = chart.get("data")
        if song is None or not isinstance(data, dict):
            continue
        raw = data.get("inGameID")
        ids = {sid for val in (raw if isinstance(raw, list) else [raw]) if (sid := _tachi_sega_int(val)) is not None}
        if not ids:
            continue
        song.setdefault("alt_ids", set()).update(ids)
        diff = difficulty.get(normalize_title(chart.get("difficulty")))
        sid = min(ids)
        # Prefer regular Ongeki charts; Lunatic often has a standalone 8000+ ID.
        if game != "ongeki" or diff != 4:
            song["primary_id"] = min(sid, song.get("primary_id", sid))
        if diff is not None:
            kind = "dx" if game == "maimai" and sid >= 10000 else "standard" if game == "maimai" else ""
            key = f"{diff}:{kind}" if kind else str(diff)
            level, constant = _tachi_chart_level(chart, data)
            max_plat = _tachi_sega_int(data.get("maxPlatScore")) if game == "ongeki" else None
            rank = (chart.get("isPrimary") is not False, constant is not None, max_plat or 0, -sid)
            sheets = song.setdefault("charts", {})
            if key not in sheets or rank > sheets[key][0]:
                sheet = dict(in_game_id=sid)
                if kind:
                    sheet["type"] = kind
                if level:
                    sheet["level"] = level
                if constant is not None:
                    sheet["level_value"] = constant
                if max_plat is not None:
                    sheet["max_plat_score"] = max_plat
                sheets[key] = (rank, sheet)
    entries = []
    for song in by_id.values():
        if ids := song.get("alt_ids"):
            song["alt_ids"] = sorted(ids)
            song.setdefault("primary_id", min(ids))
            if "charts" in song:
                song["charts"] = {key: sheet for key, (_, sheet) in song["charts"].items()}
            entries.append(song)
    if not entries:
        raise ValueError("Tachi SEGA 曲库无可关联的 inGameID")
    return entries


def apply_tachi_sega_ids(songs_catalog, compact_entries, game):
    """Enrich by title and artist, including disjoint Ongeki chart sets split into separate songs."""
    if not isinstance(compact_entries, list):
        return
    indexes = []
    for songs in (songs_catalog, compact_entries):
        by_title = {}
        for song in songs:
            if isinstance(song, dict) and (norm := normalize_title(song.get("title"))):
                by_title.setdefault(norm, []).append(song)
        indexes.append(by_title)
    targets, entries = indexes
    matched = set()
    for norm, group in targets.items():
        sources = entries.get(norm, [])
        by_artist = {}
        for song in group:
            by_artist.setdefault(_norm_artist(song.get("artist")), []).append(song)
        split_artists = set()
        if game == "ongeki":
            for artist, siblings in by_artist.items():
                if not artist or len(siblings) < 2:
                    continue
                seen = set()
                for sibling in siblings:
                    diffs = {_safe_int(chart.get("difficulty")) for chart in sibling.get("charts") or []}
                    if not diffs or not diffs <= _ONGEKI_DIFF_NAMES.keys() or seen & diffs:
                        break
                    seen.update(diffs)
                else:
                    split_artists.add(artist)
        for song in group:
            artist = _norm_artist(song.get("artist"))
            split = artist in split_artists
            if len(group) == len(sources) == 1:
                candidates = sources
            elif artist and (len(by_artist[artist]) == 1 or split):
                candidates = [s for s in sources if _norm_artist(s.get("artist")) == artist]
            else:
                continue
            if len(candidates) != 1:
                continue
            entry = candidates[0]
            matched.add(id(entry))
            primary = _tachi_sega_int(entry.get("primary_id"))
            sheets = entry.get("charts")
            aliases = entry.get("alt_ids")
            if split:
                # A standalone Lunatic row must not claim the normal row's ID (or vice versa).
                chart_ids = set()
                if isinstance(sheets, dict):
                    for chart in song.get("charts") or []:
                        data = sheets.get(str(chart.get("difficulty")))
                        if isinstance(data, dict) and (sid := _tachi_sega_int(data.get("in_game_id"))) is not None:
                            chart_ids.add(sid)
                if chart_ids and primary not in chart_ids:
                    primary = min(chart_ids)
                aliases = sorted(chart_ids) if chart_ids else [primary] if primary is not None else []
                song["alt_ids"] = []  # Do not retain aliases assigned to the other half.
            if primary is not None and (split or _tachi_sega_int(song.get("id")) is None):
                song["id"] = primary
            if isinstance(aliases, list):
                song["alt_ids"] = sorted({sid for raw in [*(song.get("alt_ids") or []), *aliases]
                                          if (sid := _tachi_sega_int(raw)) is not None})
            if game != "ongeki" or not isinstance(sheets, dict):
                continue
            for chart in song.get("charts") or []:
                data = sheets.get(str(chart.get("difficulty")))
                if not isinstance(data, dict):
                    continue
                if (sid := _tachi_sega_int(data.get("in_game_id"))) is not None:
                    chart["in_game_id"] = sid
                if (max_plat := _tachi_sega_int(data.get("max_plat_score"))) is not None:
                    chart["max_plat_score"] = max_plat
                    if not chart.get("notes_total"):
                        chart["notes_total"] = max_plat // 2

    occupied = {sid for song in songs_catalog for raw in (song.get("id"), song.get("arcade_id"),
                                                         *(song.get("alt_ids") or []))
                if (sid := _tachi_sega_int(raw)) is not None}
    names = _TACHI_SEGA_NAMES[game]
    for norm, group in entries.items():
        existing = targets.get(norm, [])
        for entry in group:
            sid = _tachi_sega_int(entry.get("primary_id"))
            if id(entry) in matched or sid is None or sid in occupied:
                continue
            artist = _norm_artist(entry.get("artist"))
            # Do not invent a second song when title matches but the artist cannot disambiguate it.
            if existing and (not artist or any(_norm_artist(s.get("artist")) in ("", artist) for s in existing)):
                continue
            aliases = {n for raw in entry.get("alt_ids") or [] if (n := _tachi_sega_int(raw)) is not None}
            aliases = sorted((aliases - occupied) | {sid})
            sheets = entry.get("charts")
            charts = []
            for key, sheet in (sheets.items() if isinstance(sheets, dict) else ()):
                diff = _safe_int(str(key).partition(":")[0])
                if diff not in names or not isinstance(sheet, dict):
                    continue
                constant = _safe_float(sheet.get("level_value"))
                constant = constant if constant is not None and constant > 0 else None
                max_plat = _tachi_sega_int(sheet.get("max_plat_score"))
                charts.append(dict(difficulty=diff, difficulty_name=names[diff], level=sheet.get("level") or "",
                                   type=sheet.get("type") or "", level_value=constant, jp_constant=constant,
                                   in_game_id=_tachi_sega_int(sheet.get("in_game_id")), max_plat_score=max_plat,
                                   notes_total=max_plat // 2 if max_plat is not None else None))
            songs_catalog.append(dict(game=game, id=sid, alt_ids=aliases, title=entry["title"], norm_title=norm,
                                      artist=entry.get("artist") or "", version=entry.get("version"), image_name="",
                                      aliases=[], tachi_only=True, charts=sorted(charts, key=lambda c: c["difficulty"])))
            occupied.update(aliases)


def propagate_cross_game_aliases(catalog: dict[str, Any]) -> None:
    """八游联动曲跨游戏中文别名自动继承（按精确 norm_title + 曲师兼容，幂等且不经空曲师中转）。"""
    games = ("maimai", "chunithm", "ongeki", "sdvx", "jubeat", "gc", "taiko", "iidx")
    snapshots: list[tuple[str, dict[str, Any], list[str]]] = []
    by_norm: dict[str, list[tuple[str, dict[str, Any], list[str]]]] = {}
    for game in games:
        songs = catalog.get(game)
        if not isinstance(songs, list):
            continue
        for song in songs:
            if not isinstance(song, dict):
                continue
            norm = song.get("norm_title") or normalize_title(song.get("title"))
            if not norm:
                continue
            own = list(song.get("aliases") or [])
            entry = (game, song, own)
            snapshots.append(entry)
            by_norm.setdefault(norm, []).append(entry)

    distinct_artists_by_norm: dict[str, set[str]] = {}
    for norm, entries in by_norm.items():
        distinct_artists_by_norm[norm] = {
            na for _, s, _ in entries if (na := _norm_artist(s.get("artist")))
        }

    for target_game, target_song, own_aliases in snapshots:
        norm = target_song.get("norm_title") or normalize_title(target_song.get("title"))
        target_artist = _norm_artist(target_song.get("artist"))
        has_artist_conflict = len(distinct_artists_by_norm.get(norm, set())) > 1
        inherited_groups: list[tuple[list[str], bool]] = []
        for src_game, src_song, src_aliases in by_norm.get(norm, ()):
            if src_game == target_game or not src_aliases:
                continue
            if has_artist_conflict or len(norm) <= 3:
                src_artist = _norm_artist(src_song.get("artist"))
                if not target_artist or not src_artist or target_artist != src_artist:
                    continue
            inherited_groups.append((src_aliases, True))
        if inherited_groups:
            target_song["aliases"] = sanitize_and_merge_aliases(
                str(target_song.get("title") or ""),
                (own_aliases, False),
                *inherited_groups,
            )
