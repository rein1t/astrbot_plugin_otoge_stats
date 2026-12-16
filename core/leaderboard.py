# -*- coding: utf-8 -*-
"""中二节奏（CHUNITHM）日服鸟率/鸟加率排行榜查询与定数区间解析模块。"""

from __future__ import annotations

import math
import re
import statistics
import unicodedata
from typing import Any

_CONST_TOLERANCE = 0.001
_EXACT_CONST_RE = re.compile(r"^(\d{1,2})\.(\d)$")
_INT_PLUS_RE = re.compile(r"^(\d{1,2})\+$")
_INT_ONLY_RE = re.compile(r"^(\d{1,2})$")
_RANGE_CONST_RE = re.compile(r"^(\d{1,2}(?:\.\d|\+)?)\s*[-~～–]\s*(\d{1,2}(?:\.\d|\+)?)$")
_EXPLICIT_LIMIT_RE = re.compile(
    r"(?:(?:前|倒数\s*(?:前)?)\s*(?:\d+(?!\s*(?:\.\d|\+))|[一二三四五六七八九十两]{1,3}))"
    r"|(?:(?<![a-z0-9])top\s*\d+(?!\s*(?:\.\d|\+)))"
    r"|(?:(?:(?<![\d.])\d+|[一二三四五六七八九十两]{1,3})\s*(?:个|首|条|名|曲))",
    re.IGNORECASE,
)

_CHU_DIFF_SHORT = {0: "BAS", 1: "ADV", 2: "EXP", 3: "MAS", 4: "ULT"}
_DIFF_ALIAS = {
    "bas": 0,
    "basic": 0,
    "绿": 0,
    "adv": 1,
    "advanced": 1,
    "黄": 1,
    "exp": 2,
    "expert": 2,
    "红": 2,
    "mas": 3,
    "master": 3,
    "紫": 3,
    "ult": 4,
    "ultima": 4,
    "黑": 4,
}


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
        num = float(val)
        if not math.isfinite(num):
            return None
        return int(num)
    except (TypeError, ValueError, OverflowError):
        return None


def _parse_range_bound(token: str) -> tuple[float, float]:
    if m_exact := _EXACT_CONST_RE.match(token):
        val = round(float(f"{m_exact.group(1)}.{m_exact.group(2)}"), 1)
        return val, val
    if m_plus := _INT_PLUS_RE.match(token):
        base = int(m_plus.group(1))
        return round(base + 0.5, 1), round(base + 0.9, 1)
    if m_int := _INT_ONLY_RE.match(token):
        base = int(m_int.group(1))
        return round(float(base), 1), round(base + 0.4, 1)
    raise ValueError(f"无法解析定数边界：{token}")


def parse_constant_filter(spec: str) -> dict[str, Any]:
    """解析定数或定数区间字符串（如 13.4、14、14+、14.7-14.9），返回匹配边界与展示标签。"""
    raw = str(spec or "").strip()
    norm = unicodedata.normalize("NFKC", raw).strip()
    if not norm:
        raise ValueError("请提供有效的定数或定数区间，例如 13.4、14、14+ 或 14.7-14.9。")

    m_range = _RANGE_CONST_RE.match(norm)
    if m_range:
        low_a, _ = _parse_range_bound(m_range.group(1))
        _, high_b = _parse_range_bound(m_range.group(2))
        if low_a <= 0 or high_b <= 0:
            raise ValueError(f"定数必须大于 0：{raw}")
        if low_a > high_b:
            raise ValueError(f"定数区间下限不能大于上限：{raw}")
        return {
            "mode": "range",
            "target": None,
            "low": low_a - _CONST_TOLERANCE,
            "high": high_b + _CONST_TOLERANCE,
            "label": f"{low_a:.1f}–{high_b:.1f}",
        }

    m_exact = _EXACT_CONST_RE.match(norm)
    if m_exact:
        val = round(float(f"{m_exact.group(1)}.{m_exact.group(2)}"), 1)
        if val <= 0:
            raise ValueError(f"定数必须大于 0：{raw}")
        return {
            "mode": "exact",
            "target": val,
            "low": val - _CONST_TOLERANCE,
            "high": val + _CONST_TOLERANCE,
            "label": f"{val:.1f}",
        }

    m_plus = _INT_PLUS_RE.match(norm)
    if m_plus:
        base = int(m_plus.group(1))
        if base <= 0:
            raise ValueError(f"定数必须大于 0：{raw}")
        low_val = round(base + 0.5, 1)
        high_val = round(base + 0.9, 1)
        return {
            "mode": "range",
            "target": None,
            "low": low_val - _CONST_TOLERANCE,
            "high": high_val + _CONST_TOLERANCE,
            "label": f"{low_val:.1f}–{high_val:.1f}",
        }

    m_int = _INT_ONLY_RE.match(norm)
    if m_int:
        base = int(m_int.group(1))
        if base <= 0:
            raise ValueError(f"定数必须大于 0：{raw}")
        low_val = round(float(base), 1)
        high_val = round(base + 0.4, 1)
        return {
            "mode": "range",
            "target": None,
            "low": low_val - _CONST_TOLERANCE,
            "high": high_val + _CONST_TOLERANCE,
            "label": f"{low_val:.1f}–{high_val:.1f}",
        }

    raise ValueError(
        f"无法解析定数格式「{raw}」，请使用精确一位小数（如 13.4）、等级（如 14、14+）或区间（如 14.7-14.9）。"
    )


def _normalize_metric(metric: str) -> str:
    m = unicodedata.normalize("NFKC", str(metric or "sss_plus")).strip().lower()
    if m in ("sss_plus", "sss+", "sssplus", "鸟加", "鸟加率"):
        return "sss_plus"
    if m in ("sss", "鸟", "鸟率"):
        return "sss"
    raise ValueError(f"不支持的排行指标「{metric}」，仅支持 sss_plus（鸟加率）或 sss（鸟率）。")


def _normalize_order(order: str) -> str:
    o = unicodedata.normalize("NFKC", str(order or "desc")).strip().lower()
    if o in ("desc", "high", "top", "yadi", "正序", "雅迪"):
        return "desc"
    if o in ("asc", "low", "bottom", "zhacheng", "倒序", "诈称"):
        return "asc"
    raise ValueError(f"不支持的排序方式「{order}」，仅支持 desc（正序/从高到低）或 asc（倒序/从低到高）。")


def _normalize_difficulty(difficulty: str) -> tuple[int | None, str]:
    d = unicodedata.normalize("NFKC", str(difficulty or "")).strip().lower()
    if not d:
        return None, ""
    if d not in _DIFF_ALIAS:
        raise ValueError(f"不支持的难度过滤「{difficulty}」，可选 exp / mas / ult。")
    idx = _DIFF_ALIAS[d]
    return idx, _CHU_DIFF_SHORT.get(idx, str(idx))


def _resolve_chart_ds(chart: dict[str, Any], chunirec: dict[str, Any]) -> float | None:
    """优先使用日服/chunirec 确认定数，让国服未確定曲也能按精准定数入榜。"""
    for cand in (
        chart.get("jp_constant"),
        chunirec.get("constant"),
        chart.get("level_value"),
    ):
        val = _safe_float(cand)
        if val is not None and val > 0:
            return round(val, 1)
    return None


def _short_verdict(verdict: str) -> str:
    v = str(verdict or "").strip()
    if "雅迪" in v or "偏易" in v:
        return "雅迪"
    if "诈称" in v or "偏难" in v:
        return "诈称"
    return ""


def resolve_rank_limit(
    user_text: str,
    requested_limit: int,
    cfg_limit: int,
    min_val: int = 1,
    max_val: int = 30,
) -> int:
    """仅当用户原话明确指定条数且 requested_limit > 0 时采用请求值，否则严格回退面板配置。"""
    clamped_cfg = max(min_val, min(max_val, int(cfg_limit)))
    try:
        req = int(requested_limit or 0)
    except (TypeError, ValueError):
        req = 0
    if req <= 0:
        return clamped_cfg

    norm_text = unicodedata.normalize("NFKC", str(user_text or ""))
    if not norm_text.strip() or not _EXPLICIT_LIMIT_RE.search(norm_text):
        return clamped_cfg
    return max(min_val, min(max_val, req))


def query_chuni_rate_rank(
    catalog: dict[str, list[dict[str, Any]]],
    constant_spec: str,
    metric: str = "sss_plus",
    order: str = "desc",
    limit: int = 10,
    difficulty: str = "",
) -> dict[str, Any]:
    """查询中二日服鸟率/鸟加率排行榜，返回汇总统计与截取后的 Top N 谱面。"""
    parsed = parse_constant_filter(constant_spec)
    norm_metric = _normalize_metric(metric)
    norm_order = _normalize_order(order)
    diff_idx, diff_label = _normalize_difficulty(difficulty)
    clamped_limit = max(1, min(30, int(limit or 10)))

    primary_key = "sss_plus_rate" if norm_metric == "sss_plus" else "sss_rate"
    other_key = "sss_rate" if norm_metric == "sss_plus" else "sss_plus_rate"
    low = float(parsed["low"])
    high = float(parsed["high"])

    matched: list[dict[str, Any]] = []
    songs = (catalog or {}).get("chunithm") or []
    for song in songs:
        if not isinstance(song, dict):
            continue
        charts = song.get("charts") or []
        for chart in charts:
            if not isinstance(chart, dict):
                continue
            d_idx = _safe_int(chart.get("difficulty"))
            if d_idx is None:
                continue
            if diff_idx is not None and d_idx != diff_idx:
                continue

            chunirec = chart.get("chunirec")
            if not isinstance(chunirec, dict):
                continue
            players = _safe_int(chunirec.get("players")) or 0
            if players <= 0:
                continue

            sss_plus_rate = _safe_float(chunirec.get("sss_plus_pct"))
            sss_rate = _safe_float(chunirec.get("sss_pct"))
            target_rate = sss_plus_rate if norm_metric == "sss_plus" else sss_rate
            if target_rate is None:
                continue

            ds = _resolve_chart_ds(chart, chunirec)
            if ds is None or not (low <= ds <= high):
                continue

            matched.append(
                {
                    "song_id": song.get("id"),
                    "image_name": song.get("image_name") or "",
                    "title": str(song.get("title") or "").strip(),
                    "artist": str(song.get("artist") or "").strip(),
                    "bpm": song.get("bpm"),
                    "genre": str(song.get("genre") or "").strip(),
                    "diff": _CHU_DIFF_SHORT.get(d_idx, str(d_idx)),
                    "difficulty": d_idx,
                    "ds": ds,
                    "combo": chart.get("combo"),
                    "notes": chart.get("notes"),
                    "players": players,
                    "sss_plus_rate": round(sss_plus_rate, 2) if sss_plus_rate is not None else None,
                    "sss_rate": round(sss_rate, 2) if sss_rate is not None else None,
                    "aj_rate": round(_safe_float(chunirec.get("aj_pct")), 2)
                    if _safe_float(chunirec.get("aj_pct")) is not None
                    else None,
                    "fc_rate": round(_safe_float(chunirec.get("fc_pct")), 2)
                    if _safe_float(chunirec.get("fc_pct")) is not None
                    else None,
                    "verdict": _short_verdict(str(chunirec.get("verdict") or "")),
                }
            )

    if norm_order == "desc":
        matched.sort(
            key=lambda x: (
                -float(x[primary_key]),
                -int(x["players"]),
                -float(x[other_key] if x[other_key] is not None else -1.0),
                x["title"],
            )
        )
    else:
        matched.sort(
            key=lambda x: (
                float(x[primary_key]),
                -int(x["players"]),
                float(x[other_key] if x[other_key] is not None else 999.0),
                x["title"],
            )
        )

    rates = [float(x[primary_key]) for x in matched]
    median_rate = round(statistics.median(rates), 2) if rates else None
    top_rate = round(rates[0], 2) if rates else None

    items: list[dict[str, Any]] = []
    for idx, entry in enumerate(matched[:clamped_limit], start=1):
        row = dict(entry)
        row["rank"] = idx
        items.append(row)

    metric_label = "鸟加率" if norm_metric == "sss_plus" else "鸟率"
    order_label = "从高到低 · 雅迪向" if norm_order == "desc" else "从低到高 · 诈称向"

    return {
        "constant_spec": str(constant_spec or "").strip(),
        "constant_label": parsed["label"],
        "constant_mode": parsed["mode"],
        "metric": norm_metric,
        "metric_label": metric_label,
        "order": norm_order,
        "order_label": order_label,
        "difficulty": diff_label,
        "limit": clamped_limit,
        "total_count": len(matched),
        "shown_count": len(items),
        "top_rate": top_rate,
        "median_rate": median_rate,
        "items": items,
    }


_CMD_ORDER_ALIAS = {
    "最高": "desc",
    "高": "desc",
    "易": "desc",
    "偏易": "desc",
    "水": "desc",
    "top": "desc",
    "desc": "desc",
    "high": "desc",
    "正序": "desc",
    "雅迪": "desc",
    "最低": "asc",
    "低": "asc",
    "难": "asc",
    "偏难": "asc",
    "诈称": "asc",
    "bottom": "asc",
    "asc": "asc",
    "low": "asc",
    "倒序": "asc",
    "逆序": "asc",
}

_CMD_METRIC_ALIAS = {
    "sss": "sss",
    "鸟": "sss",
    "鸟率": "sss",
    "sss+": "sss_plus",
    "sss_plus": "sss_plus",
    "sssplus": "sss_plus",
    "鸟加": "sss_plus",
    "鸟加率": "sss_plus",
}


def parse_chuni_rank_args(
    raw_args: str,
    *,
    default_metric: str = "sss",
    default_limit: int = 10,
    allow_metric_override: bool = True,
) -> dict[str, Any]:
    """解析 /鸟率、/鸟加率、/churank 的多参数字符串。"""
    norm = unicodedata.normalize("NFKC", str(raw_args or "")).strip()
    tokens = [tok for tok in norm.split() if tok]

    metric = _normalize_metric(default_metric)
    order = "desc"
    difficulty = ""
    constant = ""
    limit = max(1, min(30, int(default_limit or 10)))
    int_tokens: list[str] = []

    for tok in tokens:
        low = tok.lower()
        if allow_metric_override and low in _CMD_METRIC_ALIAS:
            metric = _CMD_METRIC_ALIAS[low]
        elif low in _CMD_ORDER_ALIAS:
            order = _CMD_ORDER_ALIAS[low]
        elif low in _DIFF_ALIAS:
            difficulty = low
        elif re.fullmatch(r"\d{1,2}", tok):
            int_tokens.append(tok)
        elif (
            _EXACT_CONST_RE.match(tok)
            or _INT_PLUS_RE.match(tok)
            or _INT_ONLY_RE.match(tok)
            or _RANGE_CONST_RE.match(tok)
        ):
            if not constant:
                constant = tok
            else:
                raise ValueError(f"重复指定了定数参数「{tok}」。")
        else:
            raise ValueError(f"无法识别的参数「{tok}」。")

    if not constant and int_tokens:
        constant = int_tokens.pop(0)
    if int_tokens:
        raw_lim = int(int_tokens.pop(0))
        if raw_lim <= 0:
            raise ValueError(f"展示数量必须大于 0：{raw_lim}")
        limit = max(1, min(30, raw_lim))
    if int_tokens:
        raise ValueError(f"多余的数字参数「{int_tokens[0]}」。")

    if not constant:
        raise ValueError("请指定目标定数或区间，例如 14.7、14+ 或 14.7-14.9。")

    # 提前校验定数合法性
    parse_constant_filter(constant)
    return {
        "constant": constant,
        "metric": metric,
        "order": order,
        "difficulty": difficulty,
        "limit": limit,
    }
