# -*- coding: utf-8 -*-
"""舞萌 DX、中二节奏与音击的 Rating 计算和推分评估（纯函数）。"""

from __future__ import annotations

import math
from fractions import Fraction
from typing import Any

def floor_n(val: float, digits: int) -> float:
    """按十进制向下取整，避免浮点乘法让边界值少一档。"""
    return _floor_fraction(Fraction(str(val)), digits)


def floor_int(val: Any) -> int:
    """按十进制严格向下取整为整数（str/Decimal/Fraction 直接精确解析，不经 float 舍入）。"""
    if val is None or val == "" or isinstance(val, bool):
        return 0
    if isinstance(val, int):
        return val
    if isinstance(val, Fraction):
        return math.floor(val)
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return 0
        try:
            f = Fraction(s)
            return math.floor(f)
        except (ValueError, ZeroDivisionError):
            pass
    try:
        from decimal import Decimal
        if isinstance(val, Decimal):
            return math.floor(Fraction(val)) if val.is_finite() else 0
    except Exception:
        pass
    num = safe_num(val, 0.0)
    return math.floor(Fraction(str(num)))


def _floor_fraction(val: Fraction, digits: int) -> float:
    scale = Fraction(10) ** digits
    return float(math.floor(val * scale) / scale)


def calc_ongeki_tech_rating(
    ts: int, chart_const: float, is_fc: bool = False, is_ab: bool = False,
    is_fb: bool = False, is_new_song: bool = False, clear_mark_type: int | None = None,
) -> float:
    """音击 Re:Fresh 技术分：先截断基础分，再叠加三个奖励。"""
    if ts < 500000 or chart_const <= 0:
        return 0.0
    c = Fraction(str(chart_const))
    if ts >= 1010000:
        base = c + 2
    elif ts >= 1007500:
        base = c + Fraction(175, 100) + Fraction(ts - 1007500, 10000)
    elif ts >= 1000000:
        base = c + Fraction(125, 100) + Fraction(ts - 1000000, 15000)
    elif ts >= 990000:
        base = c + Fraction(75, 100) + Fraction(ts - 990000, 20000)
    elif ts >= 970000:
        base = c + Fraction((ts - 970000) * 3, 80000)
    elif ts >= 900000:
        base = c - 4 + Fraction(ts - 900000, 17500)
    elif ts >= 800000:
        base = c - 6 + Fraction(ts - 800000, 50000)
    else:
        base = max(Fraction(0), c - 6) * Fraction(ts - 500000, 300000)
    base = max(Fraction(0), base)
    grade = 300 if ts >= 1007500 else 200 if ts >= 1000000 else 100 if ts >= 990000 else 0
    if clear_mark_type == 3 or (is_ab and is_fb and ts == 1010000):
        combo = 350
    elif is_ab or clear_mark_type == 2:
        combo = 300
    elif is_fc or clear_mark_type == 1:
        combo = 100
    else:
        combo = 0
    return round(_floor_fraction(base, 2 if is_new_song else 3) + (grade + combo + 50 * is_fb) / 1000, 3)


def calc_ongeki_plat_rating(
    plat_score: int, max_plat_score: int, chart_const: float,
    is_lunatic: bool = False, stars_override: int | None = None,
) -> tuple[int, float]:
    if is_lunatic or chart_const <= 0:
        return 0, 0.0
    if stars_override is not None:
        stars = min(5, max(0, int(stars_override)))
    elif max_plat_score > 0:
        stars = min(5, max(0, (plat_score * 100) // max_plat_score - 93))
    else:
        return 0, 0.0
    c = Fraction(str(chart_const))
    return stars, _floor_fraction(c * c * stars / 1000, 3)


def _floor_rating_sum(values: list[float], count: int, divisor: int, digits: int) -> float:
    total = sum((Fraction(str(v)) for v in sorted(values, reverse=True)[:count]), Fraction())
    return _floor_fraction(total / divisor, digits)


def aggregate_ongeki_b110(best50: list[float], new10: list[float], plat50: list[float]) -> dict[str, float]:
    b50_part = _floor_rating_sum(best50, 50, 50, 3)
    n10_part = _floor_rating_sum(new10, 10, 50, 3)
    p50_part = _floor_rating_sum(plat50, 50, 50, 3)
    total = float(Fraction(str(b50_part)) + Fraction(str(n10_part)) + Fraction(str(p50_part)))
    return dict(b50_part=b50_part, n10_part=n10_part, p50_part=p50_part, total_rating=total)


# 舞萌 DX 达成率系数表（从高到低匹配，100.5000% 封顶）
_MAI_FACTORS: tuple[tuple[str, str], ...] = (
    ("100.5", "22.4"),
    ("100.4999", "22.2"),
    ("100.0", "21.6"),
    ("99.9999", "21.4"),
    ("99.5", "21.1"),
    ("99.0", "20.8"),
    ("98.9999", "20.6"),
    ("98.0", "20.3"),
    ("97.0", "20.0"),
    ("96.9999", "17.6"),
    ("94.0", "16.8"),
    ("90.0", "15.2"),
    ("80.0", "13.6"),
    ("79.9999", "12.8"),
    ("75.0", "12.0"),
    ("70.0", "11.2"),
    ("60.0", "9.6"),
    ("50.0", "8.0"),
    ("40.0", "6.4"),
    ("30.0", "4.8"),
    ("20.0", "3.2"),
    ("10.0", "1.6"),
)

_MAI_MILESTONES: tuple[float, ...] = (97.0, 98.0, 99.0, 99.5, 100.0, 100.5)

# 中二节奏 VERSE+ 分段线性断点 (分数, 定数加成)
_CHU_BREAKPOINTS: tuple[tuple[int, str], ...] = (
    (1009000, "2.15"),
    (1007500, "2.00"),
    (1005000, "1.50"),
    (1000000, "1.00"),
    (975000, "0.00"),
    (925000, "-3.00"),
    (900000, "-5.00"),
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
    """计算舞萌 DX 单曲 Rating（100.5000% 封顶，精确十进制向下取整）。"""
    c = safe_num(const, 0.0)
    ach = safe_num(achievement, 0.0)
    if c <= 0 or ach <= 0:
        return 0
    c_frac = Fraction(str(c))
    capped = min(Fraction(str(ach)), Fraction("100.5"))
    factor = Fraction(0)
    for threshold, f in _MAI_FACTORS:
        if capped >= Fraction(threshold):
            factor = Fraction(f)
            break
    if factor <= 0:
        return 0
    return math.floor(c_frac * capped * factor / 100)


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
    """计算中二节奏单曲 Rating（1,009,000 封顶 const+2.15，精确十进制向下截断保留两位小数）。"""
    c = safe_num(const, 0.0)
    sc = int(safe_num(score, 0.0))
    if c <= 0 or sc <= 500000:
        return 0.0

    c_frac = Fraction(str(c))
    if sc >= 1009000:
        raw = c_frac + Fraction("2.15")
    elif sc < 800000:
        mid_val = max(Fraction(0), (c_frac - 5) / 2)
        raw = mid_val * Fraction(sc - 500000, 300000)
    elif sc < 900000:
        lo_val = max(Fraction(0), (c_frac - 5) / 2)
        hi_val = max(Fraction(0), c_frac - 5)
        raw = lo_val + (hi_val - lo_val) * Fraction(sc - 800000, 100000)
    else:
        raw = c_frac - 5
        for idx in range(len(_CHU_BREAKPOINTS) - 1):
            hi_s, hi_off = _CHU_BREAKPOINTS[idx]
            lo_s, lo_off = _CHU_BREAKPOINTS[idx + 1]
            if sc >= lo_s:
                ratio = Fraction(sc - lo_s, hi_s - lo_s)
                lo_f = Fraction(lo_off)
                hi_f = Fraction(hi_off)
                raw = c_frac + lo_f + (hi_f - lo_f) * ratio
                break

    if raw <= 0:
        return 0.0
    return _floor_fraction(raw, 2)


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
