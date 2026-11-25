# -*- coding: utf-8 -*-
"""舞萌 DX 与中二节奏精确 Rating 数学计算与推分潜力评估模块（纯函数，无运行时依赖）。"""

from __future__ import annotations

import math
from typing import Any

# 舞萌 DX 达成率系数表（从高到低匹配，100.5000% 封顶）
_MAI_FACTORS: tuple[tuple[float, float], ...] = (
    (100.5, 22.4),
    (100.0, 21.6),
    (99.5, 21.1),
    (99.0, 20.8),
    (98.0, 20.3),
    (97.0, 20.0),
    (94.0, 16.8),
    (90.0, 15.2),
    (80.0, 13.6),
    (75.0, 12.0),
    (70.0, 11.2),
    (60.0, 9.6),
    (50.0, 8.0),
    (40.0, 6.4),
    (30.0, 4.8),
    (20.0, 3.2),
    (10.0, 1.6),
)

_MAI_MILESTONES: tuple[float, ...] = (97.0, 98.0, 99.0, 99.5, 100.0, 100.5)

# 中二节奏 VERSE+ 分段线性断点 (分数, 定数加成)
_CHU_BREAKPOINTS: tuple[tuple[int, float], ...] = (
    (1009000, 2.15),
    (1007500, 2.00),
    (1005000, 1.50),
    (1000000, 1.00),
    (975000, 0.00),
    (925000, -3.00),
    (900000, -5.00),
)

_CHU_MILESTONES: tuple[int, ...] = (1005000, 1007500, 1009000)


def safe_num(val: Any, default: float = 0.0) -> float:
    """安全转为有限浮点数，异常或 NaN/Inf 返回 default。"""
    if val is None or val == "":
        return default
    try:
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def parse_level_fallback(level_val: Any) -> float:
    """当曲库与成绩均缺失定数时，从等级字符串（如 '14+'）估算兜底定数。"""
    s = str(level_val or "").strip()
    if not s:
        return 0.0
    plus = s.endswith("+")
    base_str = s[:-1] if plus else s
    base = safe_num(base_str, 0.0)
    if base <= 0:
        return 0.0
    return base + (0.6 if plus else 0.0)


def resolve_chart_const(
    chart: dict[str, Any],
    game: str,
    const_index: dict[tuple, float] | None = None,
) -> float:
    """解析谱面定数：优先成绩自带定数 -> 曲库索引 -> 等级字符串兜底。"""
    direct = safe_num(
        chart.get("level_value") if chart.get("level_value") is not None else chart.get("ds"),
        0.0,
    )
    if direct > 0:
        return direct
    sid = chart.get("song_id") if chart.get("song_id") is not None else chart.get("id")
    d_idx = chart.get("level_index") if chart.get("level_index") is not None else chart.get("difficulty")
    if sid is not None and d_idx is not None and const_index:
        try:
            sid_int = int(sid)
            d_int = int(d_idx)
            if game == "maimai":
                ctype = str(chart.get("type") or "").lower()
                if (sid_int, ctype, d_int) in const_index:
                    return const_index[(sid_int, ctype, d_int)]
            if (sid_int, d_int) in const_index:
                return const_index[(sid_int, d_int)]
        except (TypeError, ValueError):
            pass
    return parse_level_fallback(chart.get("level"))


def maimai_single_rating(const: float, achievement: float) -> int:
    """计算舞萌 DX 单曲 Rating（100.5000% 封顶，向下取整）。"""
    c = safe_num(const, 0.0)
    ach = safe_num(achievement, 0.0)
    if c <= 0 or ach <= 0:
        return 0
    capped = min(ach, 100.5)
    factor = 0.0
    for threshold, f in _MAI_FACTORS:
        if capped >= threshold:
            factor = f
            break
    if factor <= 0:
        return 0
    return math.floor(round(c * capped / 100.0 * factor, 9))


def maimai_push_candidates(
    charts: list[dict[str, Any]],
    catalog_idx: dict[tuple, float] | None,
    floor_rating: int | float = 0,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """筛选尚未封顶（achievement < 100.5）的舞萌谱面，按推至下一分数线的净增 Rating 排序。"""
    floor_ra = int(safe_num(floor_rating, 0.0))
    candidates: list[dict[str, Any]] = []
    for c in charts:
        ach = safe_num(c.get("achievements"), 0.0)
        if ach >= 100.5:
            continue
        const = resolve_chart_const(c, "maimai", catalog_idx)
        if const <= 0:
            continue

        cur_ra = maimai_single_rating(const, ach)
        base_ra = max(cur_ra, floor_ra)

        next_target = 100.5
        for m in _MAI_MILESTONES:
            if m > ach:
                next_target = m
                break

        next_ra = maimai_single_rating(const, next_target)
        delta = max(0, next_ra - base_ra)
        cap_ra = maimai_single_rating(const, 100.5)
        cap_delta = max(0, cap_ra - base_ra)

        if delta <= 0 and cap_delta <= 0:
            continue

        candidates.append(
            {
                "title": str(c.get("song_name") or c.get("title") or "未知曲目"),
                "type": str(c.get("type") or "").lower(),
                "difficulty": c.get("level_index") if c.get("level_index") is not None else c.get("difficulty"),
                "const": const,
                "achievement": ach,
                "cur_rating": cur_ra,
                "target_achievement": next_target,
                "target_rating": next_ra,
                "delta": delta,
                "cap_rating": cap_ra,
                "cap_delta": cap_delta,
                "chart": c,
            }
        )

    candidates.sort(key=lambda x: (x["delta"], x["cap_delta"], x["const"]), reverse=True)
    return candidates[: max(0, limit)]


def chunithm_single_rating(const: float, score: int | float) -> float:
    """计算中二节奏单曲 Rating（1,009,000 封顶 const+2.15，向下截断保留两位小数）。"""
    c = safe_num(const, 0.0)
    sc = int(safe_num(score, 0.0))
    if c <= 0 or sc <= 500000:
        return 0.0

    if sc >= 1009000:
        raw = c + 2.15
    elif sc < 900000:
        low_val = max(0.0, c - 5.00)
        raw = low_val * (sc - 500000) / 400000.0
    else:
        raw = c - 5.00
        for idx in range(len(_CHU_BREAKPOINTS) - 1):
            hi_s, hi_off = _CHU_BREAKPOINTS[idx]
            lo_s, lo_off = _CHU_BREAKPOINTS[idx + 1]
            if sc >= lo_s:
                ratio = (sc - lo_s) / float(hi_s - lo_s)
                raw = c + lo_off + (hi_off - lo_off) * ratio
                break

    if raw <= 0.0:
        return 0.0
    return math.floor(round(raw * 100.0, 9)) / 100.0


def chunithm_push_candidates(
    charts: list[dict[str, Any]],
    catalog_idx: dict[tuple, float] | None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """筛选尚未封顶（score < 1,009,000）的中二谱面，计算推至下一档的单曲及总 Rating 净增量。"""
    candidates: list[dict[str, Any]] = []
    for c in charts:
        sc = int(safe_num(c.get("score"), 0.0))
        if sc >= 1009000:
            continue
        const = resolve_chart_const(c, "chunithm", catalog_idx)
        if const <= 0:
            continue

        cur_ra = chunithm_single_rating(const, sc)
        next_target = 1009000
        for m in _CHU_MILESTONES:
            if m > sc:
                next_target = m
                break

        target_ra = chunithm_single_rating(const, next_target)
        delta = max(0.0, round(target_ra - cur_ra, 4))
        total_delta = delta / 50.0

        cap_ra = chunithm_single_rating(const, 1009000)
        cap_delta = max(0.0, round(cap_ra - cur_ra, 4))
        cap_total_delta = cap_delta / 50.0

        if delta <= 0 and cap_delta <= 0:
            continue

        candidates.append(
            {
                "title": str(c.get("song_name") or c.get("title") or "未知曲目"),
                "difficulty": c.get("level_index") if c.get("level_index") is not None else c.get("difficulty"),
                "const": const,
                "score": sc,
                "cur_rating": cur_ra,
                "target_score": next_target,
                "target_rating": target_ra,
                "delta": delta,
                "total_delta": total_delta,
                "cap_rating": cap_ra,
                "cap_delta": cap_delta,
                "cap_total_delta": cap_total_delta,
                "chart": c,
            }
        )

    candidates.sort(key=lambda x: (x["delta"], x["cap_delta"], x["const"]), reverse=True)
    return candidates[: max(0, limit)]


def chunithm_s10_to_b30_candidates(
    s10_charts: list[dict[str, Any]],
    catalog_idx: dict[tuple, float] | None,
    b30_floor_rating: float,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """从 selections (S10) 中筛选尚未封顶且满潜 > B30 地板的潜力曲，估算顶进 B30 的净增量。"""
    floor_ra = safe_num(b30_floor_rating, 0.0)
    candidates: list[dict[str, Any]] = []
    for c in s10_charts:
        sc = int(safe_num(c.get("score"), 0.0))
        if sc >= 1009000:
            continue
        const = resolve_chart_const(c, "chunithm", catalog_idx)
        if const <= 0:
            continue

        sss_plus_ra = chunithm_single_rating(const, 1009000)
        if sss_plus_ra <= floor_ra:
            continue

        cur_ra = chunithm_single_rating(const, sc)
        sss_ra = chunithm_single_rating(const, 1007500)

        sss_gain = max(0.0, round(sss_ra - floor_ra, 4))
        sss_total_delta = sss_gain / 50.0
        sss_plus_gain = max(0.0, round(sss_plus_ra - floor_ra, 4))
        sss_plus_total_delta = sss_plus_gain / 50.0

        rec_target = 1007500 if (sc < 1007500 and sss_gain > 0) else 1009000
        rec_gain = sss_gain if rec_target == 1007500 else sss_plus_gain
        rec_total_delta = rec_gain / 50.0

        candidates.append(
            {
                "title": str(c.get("song_name") or c.get("title") or "未知曲目"),
                "difficulty": c.get("level_index") if c.get("level_index") is not None else c.get("difficulty"),
                "const": const,
                "score": sc,
                "cur_rating": cur_ra,
                "sss_rating": sss_ra,
                "sss_gain": sss_gain,
                "sss_total_delta": sss_total_delta,
                "sss_plus_rating": sss_plus_ra,
                "sss_plus_gain": sss_plus_gain,
                "sss_plus_total_delta": sss_plus_total_delta,
                "recommended_target": rec_target,
                "recommended_gain": rec_gain,
                "recommended_total_delta": rec_total_delta,
                "chart": c,
            }
        )

    candidates.sort(key=lambda x: (x["sss_plus_gain"], x["sss_gain"], x["const"]), reverse=True)
    return candidates[: max(0, limit)]
