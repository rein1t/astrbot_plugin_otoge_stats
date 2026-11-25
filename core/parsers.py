# -*- coding: utf-8 -*-
"""纯函数数据解析与多源曲库融合模块（无 AstrBot 运行时依赖）。"""

from __future__ import annotations

import math
import re
import statistics
import unicodedata
from html.parser import HTMLParser
from typing import Any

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
) -> list[dict[str, Any]]:
    """融合落雪国服曲库、别名、水鱼拟合定数与 otoge-db 日服数据，构建舞萌完整曲库。"""
    songs_raw = _extract_song_list(lxns_songs)
    alias_map = _extract_alias_map(lxns_aliases)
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
                "aliases": alias_map.get(sid, []) if sid is not None else [],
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
                "aliases": [],
                "jp_only": True,
                "charts": charts_out,
            }
        )

    return catalog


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
) -> list[dict[str, Any]]:
    """融合落雪中二曲库、别名、水鱼物量、otoge-db 日服数据与 chunirec 统计。"""
    songs_raw = _extract_song_list(lxns_songs)
    alias_map = _extract_alias_map(lxns_aliases)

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
                "aliases": alias_map.get(sid, []) if sid is not None else [],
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
                "aliases": [],
                "jp_only": True,
                "charts": charts_out,
            }
        )

    return catalog
