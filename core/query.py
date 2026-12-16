# -*- coding: utf-8 -*-
"""纯函数查歌与玩家 B50 高密度实力画像生成模块（无 AstrBot 运行时依赖）。"""

from __future__ import annotations

import math
from fractions import Fraction
from typing import Any

from .parsers import normalize_title
from .rating import (
    _floor_fraction,
    _floor_rating_sum,
    chunithm_push_candidates,
    chunithm_s10_to_b30_candidates,
    floor_int,
    floor_n,
    maimai_push_candidates,
    maimai_single_rating,
    resolve_chart_const,
    safe_num as _safe_num,
)

_GAME_LABELS = {"maimai": "舞萌", "chunithm": "中二", "ongeki": "音击"}

_GAME_ALIAS = {
    "ongeki": "ongeki",
    "geki": "ongeki",
    "音击": "ongeki",
    "auto": "auto",
    "all": "auto",
    "": "auto",
    "maimai": "maimai",
    "mai": "maimai",
    "dx": "maimai",
    "舞萌": "maimai",
    "舞萌dx": "maimai",
    "chunithm": "chunithm",
    "chu": "chunithm",
    "chuni": "chunithm",
    "中二": "chunithm",
    "中二节奏": "chunithm",
}

_DIFF_ALIAS = {
    "lunatic": 4,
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
    "remas": 4,
    "remaster": 4,
    "re:master": 4,
    "白": 4,
    "ult": 4,
    "ultima": 4,
    "黑": 4,
}

_MAI_DIFF_SHORT = {0: "BAS", 1: "ADV", 2: "EXP", 3: "MAS", 4: "Re:MAS"}
_CHU_DIFF_SHORT = {0: "BAS", 1: "ADV", 2: "EXP", 3: "MAS", 4: "ULT"}


def _resolve_game(game: str) -> str:
    return _GAME_ALIAS.get(str(game or "auto").strip().lower(), "auto")


def _resolve_diff(difficulty: str) -> int | None:
    if not difficulty:
        return None
    return _DIFF_ALIAS.get(str(difficulty).strip().lower())


def _match_song_tier(song: dict[str, Any], raw_q: str, norm_q: str, q_int: int | None) -> int | None:
    sid = song.get("id")
    game = song.get("game")
    if raw_q == str(song.get("arcade_id") or "") or (isinstance(sid, str) and raw_q.casefold() == sid.casefold()):
        return 0
    if q_int is not None and sid is not None:
        if sid == q_int or (game == "maimai" and sid < 10000 and sid + 10000 == q_int):
            return 0

    title = str(song.get("title") or "")
    aliases = [str(a) for a in (song.get("aliases") or []) if a]
    raw_lower = raw_q.lower()

    if title.lower() == raw_lower or any(a.lower() == raw_lower for a in aliases):
        return 1

    norm_title = song.get("norm_title") or normalize_title(title)
    norm_aliases = [normalize_title(a) for a in aliases]
    if norm_q and (norm_title == norm_q or any(na == norm_q for na in norm_aliases if na)):
        return 2

    if norm_q:
        if norm_q in norm_title or any(norm_q in na for na in norm_aliases if na):
            return 3
        if len(norm_q) >= 3 and len(norm_title) >= 2 and norm_title in norm_q:
            return 4

    return None


def _format_notes_brief(notes: dict[str, Any] | None, game: str) -> str:
    if not isinstance(notes, dict):
        return ""
    total = notes.get("total")
    if total is None:
        return ""
    if game == "maimai":
        parts = []
        for k, label in (("tap", "T"), ("hold", "H"), ("slide", "S"), ("touch", "Tc"), ("break", "B")):
            v = notes.get(k)
            if v is not None:
                parts.append(f"{label}{v}")
        return f"物量{total}({'/'.join(parts)})" if parts else f"物量{total}"
    parts = []
    for k, label in (("tap", "T"), ("hold", "H"), ("slide", "S"), ("air", "A"), ("flick", "F")):
        v = notes.get(k)
        if v is not None:
            parts.append(f"{label}{v}")
    return f"物量{total}({'/'.join(parts)})" if parts else f"物量{total}"


def _format_song_detail(song: dict[str, Any], diff_filter: int | None) -> str:
    game = song.get("game", "maimai")
    game_tag = "音击" if game == "ongeki" else "舞萌DX" if game == "maimai" else "中二节奏"
    sid = song.get("id")
    id_str = f"ID:{sid}" if sid is not None else "仅日服"
    jp_tag = " [仅日服]" if song.get("jp_only") else ""
    header = f"【{game_tag}】{song.get('title')} ({id_str}){jp_tag}"

    meta_parts = []
    if song.get("artist"):
        meta_parts.append(f"曲师:{song['artist']}")
    if song.get("bpm"):
        meta_parts.append(f"BPM:{song['bpm']}")
    if song.get("version"):
        meta_parts.append(f"版本:{song['version']}")
    aliases = song.get("aliases") or []
    if aliases:
        meta_parts.append(f"别名:{'/'.join(str(a) for a in aliases[:4])}")

    lines = [header]
    if meta_parts:
        lines.append(" | ".join(meta_parts))

    charts = song.get("charts") or []
    if diff_filter is not None:
        filtered = [c for c in charts if c.get("difficulty") == diff_filter]
        if filtered:
            charts = filtered

    for c in charts:
        d_name = c.get("difficulty_name") or str(c.get("difficulty"))
        prefix = f"[{ 'DX' if c.get('type') == 'dx' else 'STD' }] " if game == "maimai" and c.get("type") else ""
        lv = c.get("level") or "-"
        cn_const = c.get("level_value")
        const_str = f"{cn_const:.1f}" if cn_const is not None else "国服未配信"

        seg = [f"- {prefix}{d_name} Lv.{lv} (国服定数:{const_str})"]
        if game == "ongeki":
            seg = [f"- {d_name} Lv.{lv}"]
            if c.get("bells") is not None:
                seg.append(f"Bell:{c['bells']}")
        if c.get("jp_diff_label"):
            seg.append(c["jp_diff_label"])

        notes_str = _format_notes_brief(c.get("notes"), game)
        if not notes_str and c.get("combo"):
            notes_str = f"物量{c['combo']}"
        if notes_str:
            seg.append(notes_str)
        if c.get("note_designer"):
            seg.append(f"谱师:{c['note_designer']}")

        if game == "maimai" and c.get("fit_diff") is not None:
            delta = c.get("fit_delta")
            delta_s = f"{delta:+.2f}" if delta is not None else ""
            verdict = c.get("fit_verdict") or ""
            seg.append(f"拟合:{c['fit_diff']:.2f}({delta_s} {verdict})".strip())
        elif game == "chunithm" and isinstance(c.get("chunirec"), dict):
            cr = c["chunirec"]
            sss_r = _safe_num(cr.get("sss_pct"))
            sss_p = _safe_num(cr.get("sss_plus_pct"))
            aj = _safe_num(cr.get("aj_pct"))
            fc = _safe_num(cr.get("fc_pct"))
            verdict = cr.get("verdict") or ""
            players = int(_safe_num(cr.get("players")))
            stat_s = f"chunirec({players}人): 鸟{sss_r:.1f}% 鸟加{sss_p:.1f}% AJ{aj:.1f}% FC{fc:.1f}% [{verdict}]"
            seg.append(stat_s)

        lines.append(" | ".join(seg))

    return "\n".join(lines)


def search_songs(
    catalog: dict[str, Any] | list[dict[str, Any]],
    query: str,
    game: str = "auto",
    difficulty: str = "",
    limit: int = 5,
) -> str:
    """在融合曲库中检索曲目并返回高密度可读情报文本。"""
    raw_q = str(query or "").strip()
    if not raw_q:
        return "请提供要查询的曲名、别名或曲目 ID。"

    target_game = _resolve_game(game)
    diff_filter = _resolve_diff(difficulty)
    norm_q = normalize_title(raw_q)
    q_int = int(raw_q) if raw_q.isascii() and raw_q.isdigit() else None

    pool: list[dict[str, Any]] = []
    if isinstance(catalog, dict):
        for key in _GAME_LABELS if target_game == "auto" else (target_game,):
            pool.extend(catalog.get(key) or [])
    elif isinstance(catalog, list):
        for s in catalog:
            if target_game == "auto" or s.get("game") == target_game:
                pool.append(s)

    if not pool:
        return "本地曲库尚未加载或为空，请稍后重试或使用 /refresh 刷新缓存。"

    scored: list[tuple[int, int, int, int, int, dict[str, Any]]] = []
    for song in pool:
        tier = _match_song_tier(song, raw_q, norm_q, q_int)
        if tier is not None:
            sid = song.get("id")
            matched_num_id = q_int is not None and sid is not None and (
                sid == q_int or (song.get("game") == "maimai" and isinstance(sid, int) and sid < 10000 and sid + 10000 == q_int)
            )
            is_exact_id = 0 if (
                tier == 0
                and (matched_num_id or str(song.get("arcade_id") or "").lower() != str(song.get("title") or "").lower())
            ) else 1
            has_diff = 0 if (
                diff_filter is None
                or any(c.get("difficulty") == diff_filter for c in (song.get("charts") or []))
            ) else 1
            jp_rank = 1 if song.get("jp_only") else 0
            title_len = len(str(song.get("title") or ""))
            scored.append((is_exact_id, has_diff, tier, jp_rank, title_len, song))

    if not scored:
        scope = "/".join(_GAME_LABELS.values()) if target_game == "auto" else _GAME_LABELS[target_game]
        return f"在{scope}曲库中未找到与「{raw_q}」匹配的曲目。"

    scored.sort(key=lambda x: (x[0], x[1], x[2], x[3], x[4]))
    matches = [x[5] for x in scored[: max(1, limit)]]

    if len(matches) == 1:
        return _format_song_detail(matches[0], diff_filter)

    cand_lines = [f"共命中多个候选（展示前 {len(matches)} 首，并展开第 1 首）："]
    for idx, s in enumerate(matches, start=1):
        g_label = _GAME_LABELS.get(s.get("game"), "")
        sid = s.get("id")
        id_tag = f"#{sid}" if sid is not None else "日服"
        jp_tag = "[日服]" if s.get("jp_only") else ""
        cand_lines.append(f"{idx}. [{g_label} {id_tag}] {s.get('title')}{jp_tag}")
    cand_lines.append("")
    cand_lines.append(_format_song_detail(matches[0], diff_filter))
    return "\n".join(cand_lines)


def _build_const_index(catalog: dict[str, Any] | list[dict[str, Any]] | None, game: str) -> dict[tuple, float]:
    index: dict[tuple, float] = {}
    if not catalog:
        return index
    songs = catalog.get(game, []) if isinstance(catalog, dict) else [s for s in catalog if s.get("game") == game]
    for s in songs:
        sid = s.get("id")
        if sid is None:
            continue
        try:
            sid_int = int(sid)
        except (TypeError, ValueError):
            continue
        for c in s.get("charts") or []:
            d_idx = c.get("difficulty")
            const = _safe_num(c.get("level_value") if c.get("level_value") is not None else c.get("jp_constant"), 0.0)
            if d_idx is None or const <= 0:
                continue
            if game == "maimai":
                ctype = str(c.get("type") or "").lower()
                if ctype:
                    index[(sid_int, ctype, int(d_idx))] = const
                index.setdefault((sid_int, int(d_idx)), const)
            else:
                index[(sid_int, int(d_idx))] = const
    return index


def _build_stats_index(catalog: dict[str, Any] | list[dict[str, Any]] | None, game: str) -> dict[tuple, dict[str, Any]]:
    index: dict[tuple, dict[str, Any]] = {}
    if not catalog:
        return index
    songs = catalog.get(game, []) if isinstance(catalog, dict) else [s for s in catalog if s.get("game") == game]
    for s in songs:
        sid = s.get("id")
        if sid is None:
            continue
        try:
            sid_int = int(sid)
        except (TypeError, ValueError):
            continue
        for c in s.get("charts") or []:
            d_idx = c.get("difficulty")
            if d_idx is None:
                continue
            if game == "maimai":
                ctype = str(c.get("type") or "").lower()
                if ctype:
                    index[(sid_int, ctype, int(d_idx))] = c
                index.setdefault((sid_int, int(d_idx)), c)
            else:
                index[(sid_int, int(d_idx))] = c
    return index


def _lookup_chart_stats(
    chart: dict[str, Any],
    game: str,
    stats_index: dict[tuple, dict[str, Any]],
) -> dict[str, Any] | None:
    if not stats_index:
        return None
    sid = chart.get("song_id") if chart.get("song_id") is not None else chart.get("id")
    d_idx = chart.get("level_index") if chart.get("level_index") is not None else chart.get("difficulty")
    if sid is None or d_idx is None:
        return None
    try:
        sid_int = int(sid)
        d_int = int(d_idx)
    except (TypeError, ValueError):
        return None
    if game == "maimai":
        ctype = str(chart.get("type") or "").lower()
        if (sid_int, ctype, d_int) in stats_index:
            return stats_index[(sid_int, ctype, d_int)]
    return stats_index.get((sid_int, d_int))


def _mai_chart_rating(c: dict[str, Any], const_index: dict[tuple, float] | None = None) -> int:
    for k in ("dx_rating", "rating", "ra"):
        if c.get(k) is not None and c.get(k) != "":
            return floor_int(c.get(k))
    const = resolve_chart_const(c, "maimai", const_index or {})
    ach = _safe_num(c.get("achievements"), 0.0)
    if const > 0 and ach > 0:
        return maimai_single_rating(const, ach)
    return 0


def _mai_chart_line(c: dict[str, Any], const_index: dict[tuple, float] | None = None) -> str:
    title = str(c.get("song_name") or c.get("title") or "未知曲目")
    ctype = "DX" if str(c.get("type") or "").lower() == "dx" else "SD"
    d_idx = c.get("level_index") if c.get("level_index") is not None else c.get("difficulty")
    d_name = _MAI_DIFF_SHORT.get(d_idx, str(d_idx or "?"))
    resolved_const = resolve_chart_const(c, "maimai", const_index or {})
    const = f"{resolved_const:.1f}" if resolved_const > 0 else (c.get("level") or "?")
    ach = _safe_num(c.get("achievements"), 0.0)
    ra = int(_mai_chart_rating(c))
    fc = str(c.get("fc") or "").upper()
    fs = str(c.get("fs") or "").upper()
    badges = "/".join(x for x in (fc, fs) if x)
    badge_s = f" {badges}" if badges else ""
    cap_tag = " [已满RA封顶]" if ach >= 100.5 else ""
    return f"{title}[{ctype} {d_name} {const}] {ach:.4f}%{badge_s} ({ra}){cap_tag}"


def _summarize_mai_pool(
    label: str,
    charts: list[dict[str, Any]],
    const_index: dict[tuple, float],
    total_override: int | None = None,
) -> tuple[list[str], float, int]:
    if not charts:
        return [f"【{label}】暂无上榜曲目"], 0.0, 0

    total = total_override if total_override and total_override > 0 else sum(_mai_chart_rating(c, const_index) for c in charts)
    avg_ra = total / len(charts)
    avg_ach = sum(_safe_num(c.get("achievements")) for c in charts) / len(charts)
    sorted_c = sorted(charts, key=_mai_chart_rating, reverse=True)
    max_ra = int(_mai_chart_rating(sorted_c[0]))
    floor_ra = int(_mai_chart_rating(sorted_c[-1]))

    buckets = {"14.5+": 0, "14.0-14.4": 0, "13.5-13.9": 0, "<13.5": 0}
    capped_cnt = sss_cnt = 0
    for c in charts:
        lv = resolve_chart_const(c, "maimai", const_index)
        if lv >= 14.5:
            buckets["14.5+"] += 1
        elif lv >= 14.0:
            buckets["14.0-14.4"] += 1
        elif lv >= 13.5:
            buckets["13.5-13.9"] += 1
        else:
            buckets["<13.5"] += 1
        ach = _safe_num(c.get("achievements"))
        if ach >= 100.5:
            capped_cnt += 1
        elif ach >= 100.0:
            sss_cnt += 1

    top3 = sorted_c[:3]
    floor2 = list(reversed(sorted_c[-2:])) if len(sorted_c) >= 2 else list(reversed(sorted_c))
    pushes = maimai_push_candidates(charts, const_index, floor_ra, limit=3)

    lines = [
        f"【{label}】{len(charts)}首 | 合计 {total} | 均分 {avg_ra:.1f}（均达成 {avg_ach:.2f}%）| 最高 {max_ra} / 地板 {floor_ra} | 已封顶(>=100.5%) {capped_cnt}首 / 鸟 {sss_cnt}首",
        f"- 定数分布：14.5+({buckets['14.5+']}) / 14.0-14.4({buckets['14.0-14.4']}) / 13.5-13.9({buckets['13.5-13.9']}) / <13.5({buckets['<13.5']})",
        "- Top 3：" + "；".join(_mai_chart_line(c, const_index) for c in top3),
        "- 地板 2 曲：" + "；".join(_mai_chart_line(c, const_index) for c in floor2),
    ]
    if pushes:
        push_strs = [
            f"{p['title']}({p['const']:.1f}, {p['achievement']:.4f}%->{p['target_achievement']:.1f}% 预计+{p['delta']})"
            for p in pushes
        ]
        lines.append("- 未封顶推分潜力：" + "；".join(push_strs))
    else:
        lines.append("- 未封顶推分潜力：当前池内曲目均已封顶或暂无高收益推分曲")
    return lines, avg_ra, total


def summarize_maimai_profile(
    player: dict[str, Any],
    bests: dict[str, Any],
    catalog: dict[str, Any] | list[dict[str, Any]] | None = None,
    source_note: str = "",
) -> str:
    """将落雪/水鱼舞萌玩家信息与 B50 提炼为分池精确实力画像。"""
    name = str(player.get("name") or "未知玩家")
    rating = int(_safe_num(player.get("rating"), 0.0))
    std_list = bests.get("standard") or []
    dx_list = bests.get("dx") or []

    if not std_list and not dx_list:
        return f"玩家【{name}】总 Rating {rating}，但当前 B50 暂无上榜成绩记录。"

    const_index = _build_const_index(catalog, "maimai")
    stats_index = _build_stats_index(catalog, "maimai")
    std_override = int(_safe_num(bests.get("standard_total"), 0.0)) or None
    dx_override = int(_safe_num(bests.get("dx_total"), 0.0)) or None

    b35_lines, std_avg_ra, _ = _summarize_mai_pool("旧曲 B35", std_list, const_index, std_override)
    b15_lines, dx_avg_ra, _ = _summarize_mai_pool("新曲 B15", dx_list, const_index, dx_override)

    gap = round(std_avg_ra - dx_avg_ra, 1)
    if not dx_list:
        shortboard = "B15 新曲空缺明显，优先补打当前版本新曲即可快速涨分"
    elif gap >= 12:
        shortboard = f"B15 新曲均分({dx_avg_ra:.1f})明显低于 B35 旧曲({std_avg_ra:.1f})，新曲池是当前主要短板"
    elif gap <= -12:
        shortboard = f"B35 旧曲均分({std_avg_ra:.1f})低于 B15 新曲({dx_avg_ra:.1f})，可回头补高性价比旧曲"
    else:
        shortboard = f"新旧曲均分均衡（旧{std_avg_ra:.1f} vs 新{dx_avg_ra:.1f}），可同步向更高定数 鸟加 突破"

    hard_hits: list[tuple[float, str]] = []
    soft_hits: list[tuple[float, str]] = []
    for c in [*std_list, *dx_list]:
        st = _lookup_chart_stats(c, "maimai", stats_index)
        if not st:
            continue
        ds = resolve_chart_const(c, "maimai", const_index)
        fit_diff = st.get("fit_diff")
        avg_ach = st.get("avg")
        ach = _safe_num(c.get("achievements"), 0.0)
        title = str(c.get("song_name") or c.get("title") or "未知曲目")
        d_idx = c.get("level_index") if c.get("level_index") is not None else c.get("difficulty")
        d_name = _MAI_DIFF_SHORT.get(d_idx, str(d_idx or "?"))

        fit_delta = (float(fit_diff) - ds) if (fit_diff is not None and ds > 0) else None
        avg_delta = (ach - float(avg_ach)) if (avg_ach is not None and float(avg_ach) > 0) else None

        is_hard = (fit_delta is not None and fit_delta >= 0.2 and ach >= 100.0) or (
            avg_delta is not None and avg_delta >= 0.8
        )
        cap_tag = " [已满RA封顶]" if ach >= 100.5 else ""
        if is_hard:
            tags = []
            if fit_delta is not None and fit_delta >= 0.2:
                tags.append(f"拟合{float(fit_diff):.2f}/{fit_delta:+.2f}")
            if avg_delta is not None and avg_delta >= 0.8:
                tags.append(f"超全服均{avg_delta:+.2f}%")
            score = max(fit_delta or 0.0, (avg_delta or 0.0) * 0.25)
            hard_hits.append((score, f"{title}[{d_name} {ds:.1f}] {ach:.4f}%({', '.join(tags)}){cap_tag}"))
        elif fit_delta is not None and fit_delta <= -0.25:
            soft_hits.append((-fit_delta, f"{title}[{d_name} {ds:.1f}] {ach:.4f}%(拟合{float(fit_diff):.2f}/{fit_delta:+.2f}){cap_tag}"))

    hard_hits.sort(key=lambda x: x[0], reverse=True)
    soft_hits.sort(key=lambda x: x[0], reverse=True)
    quality_lines = [f"【B50 含金量标记】硬核亮点曲 {len(hard_hits)} 首 | 分奴水曲 {len(soft_hits)} 首"]
    if hard_hits:
        quality_lines.append("- 硬核亮点代表：" + "；".join(x[1] for x in hard_hits[:3]))
    if soft_hits:
        quality_lines.append("- 分奴水曲代表：" + "；".join(x[1] for x in soft_hits[:3]))

    src_suffix = f" | {source_note}" if source_note else ""
    lines = [
        f"【舞萌DX 实力画像】玩家：{name} | 总 Rating：{rating}{src_suffix}",
        f"诊断：{shortboard}",
        *b35_lines,
        *b15_lines,
        *quality_lines,
        "【封顶铁律，绝不可编造】舞萌只要 ≥ 100.5000%（鸟加）单曲 RA 即 100% 彻底封顶（100.5000% 与 100.9999% 拿的 RA 完全一样，绝不存在 100.7%/100.8% 才封顶的说法！）；中二只要 ≥ 1,009,000（鸟加）即彻底封顶（+2.15）。凡带 `[已满RA封顶]` 标记的曲目严禁说它『没咬住/没封顶/还能推分』，也严禁建议刷 AP/AJ 涨分！旧曲 B35 与新曲 B15 必须分开点评。\n"
    ]
    return "\n".join(lines)


def _chu_chart_line(c: dict[str, Any], const_index: dict[tuple, float] | None = None) -> str:
    title = str(c.get("song_name") or c.get("title") or "未知曲目")
    d_idx = c.get("level_index") if c.get("level_index") is not None else c.get("difficulty")
    d_name = _CHU_DIFF_SHORT.get(d_idx, str(d_idx or "?"))
    resolved_const = resolve_chart_const(c, "chunithm", const_index or {})
    const = f"{resolved_const:.1f}" if resolved_const > 0 else (c.get("level") or "?")
    score = int(_safe_num(c.get("score")))
    ra = _safe_num(c.get("rating"))
    fc = str(c.get("full_combo") or "").upper()
    fc_s = f" {fc}" if fc and fc not in ("NONE", "0") else ""
    cap_tag = " [已满RA封顶]" if score >= 1009000 else ""
    return f"{title}[{d_name} {const}] {score}{fc_s} ({ra:.2f}){cap_tag}"


def _summarize_chu_pool(
    label: str,
    charts: list[dict[str, Any]],
    const_index: dict[tuple, float],
) -> tuple[list[str], float, float]:
    if not charts:
        return [f"【{label}】暂无上榜曲目"], 0.0, 0.0

    ratings = [_safe_num(c.get("rating")) for c in charts]
    sum_ra = _floor_fraction(sum((Fraction(str(v)) for v in ratings), Fraction()), 2)
    avg_ra = _floor_rating_sum(ratings, len(charts), len(charts), 2)
    avg_sc = sum(_safe_num(c.get("score")) for c in charts) / len(charts)
    sorted_c = sorted(charts, key=lambda x: _safe_num(x.get("rating")), reverse=True)
    max_ra = _safe_num(sorted_c[0].get("rating"))
    floor_ra = _safe_num(sorted_c[-1].get("rating"))

    buckets = {"15.0+": 0, "14.5-14.9": 0, "14.0-14.4": 0, "<14.0": 0}
    capped_cnt = sss_cnt = aj_cnt = fc_cnt = 0
    for c in charts:
        lv = resolve_chart_const(c, "chunithm", const_index)
        if lv >= 15.0:
            buckets["15.0+"] += 1
        elif lv >= 14.5:
            buckets["14.5-14.9"] += 1
        elif lv >= 14.0:
            buckets["14.0-14.4"] += 1
        else:
            buckets["<14.0"] += 1

        sc = int(_safe_num(c.get("score")))
        if sc >= 1009000:
            capped_cnt += 1
        elif sc >= 1007500:
            sss_cnt += 1

        fc_raw = c.get("full_combo")
        fc = str(fc_raw or "").strip().lower()
        if fc in ("alljustice", "alljusticecritical", "aj", "ajc") or fc_raw in (2, 3):
            aj_cnt += 1
            fc_cnt += 1
        elif fc in ("fullcombo", "fc") or fc_raw == 1:
            fc_cnt += 1

    top3 = sorted_c[:3]
    floor2 = list(reversed(sorted_c[-2:])) if len(sorted_c) >= 2 else list(reversed(sorted_c))
    pushes = chunithm_push_candidates(charts, const_index, limit=3)

    lines = [
        f"【{label}】{len(charts)}首 | 合计 {sum_ra:.2f} | 均单曲 {avg_ra:.2f}（均分 {avg_sc:.0f}）| 最高 {max_ra:.2f} / 地板 {floor_ra:.2f} | 已封顶(>=1009000) {capped_cnt}首 / 鸟 {sss_cnt}首 | AJ {aj_cnt} / FC+ {fc_cnt}",
        f"- 定数分布：15.0+({buckets['15.0+']}) / 14.5-14.9({buckets['14.5-14.9']}) / 14.0-14.4({buckets['14.0-14.4']}) / <14.0({buckets['<14.0']})",
        "- Top 3：" + "；".join(_chu_chart_line(c, const_index) for c in top3),
        "- 地板 2 曲：" + "；".join(_chu_chart_line(c, const_index) for c in floor2),
    ]
    if pushes:
        push_strs = [
            f"{p['title']}({p['const']:.1f}, {p['score']}->{p['target_score']} 单曲+{p['delta']:.2f}/总+{p['total_delta']:.3f})"
            for p in pushes
        ]
        lines.append("- 未封顶推分潜力：" + "；".join(push_strs))
    else:
        lines.append("- 未封顶推分潜力：当前池内曲目均已封顶或暂无高收益推分曲")
    return lines, avg_ra, floor_ra


def summarize_chunithm_profile(
    player: dict[str, Any],
    bests: dict[str, Any],
    catalog: dict[str, Any] | list[dict[str, Any]] | None = None,
    source_note: str = "",
) -> str:
    """将落雪/水鱼中二玩家信息与 B30/N20/S10 提炼为分池精确实力画像。"""
    name = str(player.get("name") or "未知玩家")
    rating = _safe_num(player.get("rating"))
    over_power = player.get("over_power")
    b30 = bests.get("bests") or bests.get("best") or []
    n20 = bests.get("new_bests") or bests.get("new") or []
    s10 = bests.get("selections") or bests.get("selection_bests") or []

    if not b30 and not n20 and not s10:
        return f"玩家【{name}】总 Rating {rating:.2f}，当前 B30/N20 暂无上榜成绩记录。"

    const_index = _build_const_index(catalog, "chunithm")
    stats_index = _build_stats_index(catalog, "chunithm")
    b30_lines, b30_avg_ra, b30_floor_ra = _summarize_chu_pool("旧曲 B30", b30, const_index)
    n20_lines, n20_avg_ra, _ = _summarize_chu_pool("新曲 N20", n20, const_index)

    gap = round(b30_avg_ra - n20_avg_ra, 2)
    if not n20:
        shortboard = "N20 新曲槽位为空，打新版本曲目可直接拉高整体 Rating"
    elif gap >= 0.15:
        shortboard = f"N20 新曲均分({n20_avg_ra:.2f})落后 B30 旧曲({b30_avg_ra:.2f})，新曲池推分空间更大"
    elif gap <= -0.15:
        shortboard = f"B30 旧曲均分({b30_avg_ra:.2f})低于 N20 新曲({n20_avg_ra:.2f})，可回头刷高定数旧曲 鸟加"
    else:
        shortboard = f"新旧曲实力均衡（B30 {b30_avg_ra:.2f} vs N20 {n20_avg_ra:.2f}），建议冲击更高定数鸟加"

    hard_hits: list[tuple[float, str]] = []
    soft_hits: list[tuple[float, str]] = []
    for c in [*b30, *n20]:
        st = _lookup_chart_stats(c, "chunithm", stats_index)
        crec = st.get("chunirec") if isinstance(st, dict) else None
        if not isinstance(crec, dict):
            continue
        verdict = str(crec.get("verdict") or "")
        raw_diff = crec.get("sss_diff") if crec.get("sss_diff") is not None else crec.get("sss_plus_diff")
        diff = _safe_num(raw_diff, 0.0)
        sss_r = _safe_num(crec.get("sss_pct"), 0.0)
        title = str(c.get("song_name") or c.get("title") or "未知曲目")
        d_idx = c.get("level_index") if c.get("level_index") is not None else c.get("difficulty")
        d_name = _CHU_DIFF_SHORT.get(d_idx, str(d_idx or "?"))
        ds = resolve_chart_const(c, "chunithm", const_index)
        score_val = int(_safe_num(c.get("score")))
        cap_tag = " [已满RA封顶]" if score_val >= 1009000 else ""
        if "偏易" in verdict or "分奴" in verdict or "雅迪" in verdict or "逆诈称" in verdict:
            soft_hits.append((diff, f"{title}[{d_name} {ds:.1f}] {score_val}(鸟率{sss_r:.1f}%, {verdict}){cap_tag}"))
        elif "偏难" in verdict or "诈称" in verdict:
            hard_hits.append((-diff, f"{title}[{d_name} {ds:.1f}] {score_val}(鸟率{sss_r:.1f}%, {verdict}){cap_tag}"))

    hard_hits.sort(key=lambda x: x[0], reverse=True)
    soft_hits.sort(key=lambda x: x[0], reverse=True)
    quality_lines = [f"【B50 含金量标记】硬核/诈称亮点 {len(hard_hits)} 首 | 分奴雅迪 {len(soft_hits)} 首"]
    if hard_hits:
        quality_lines.append("- 硬核亮点代表：" + "；".join(x[1] for x in hard_hits[:2]))
    if soft_hits:
        quality_lines.append("- 分奴曲代表：" + "；".join(x[1] for x in soft_hits[:2]))

    s10_lines = [f"【旧曲候补 S10（不计入总分）】共 {len(s10)} 首（对比 B30 地板 {b30_floor_ra:.2f}）"]
    if s10:
        s10_cands = chunithm_s10_to_b30_candidates(s10, const_index, b30_floor_ra, limit=5)
        if s10_cands:
            cand_strs = [
                f"{p['title']}({p['const']:.1f}, 现{p['score']}->{p['recommended_target']} 单曲溢价+{p['recommended_gain']:.2f}/总+{p['recommended_total_delta']:.3f}；满潜1009k +{p['sss_plus_total_delta']:.3f})"
                for p in s10_cands
            ]
            s10_lines.append("- 可提分打进 B30 潜力曲：" + "；".join(cand_strs))
        else:
            s10_lines.append("- 可提分打进 B30 潜力曲：当前 S10 暂无满潜能超过 B30 地板的未封顶曲目")
    else:
        s10_lines.append("- 暂无 S10 候补记录")

    op_str = f" | OP：{over_power}" if over_power is not None else ""
    src_suffix = f" | {source_note}" if source_note else ""
    lines = [
        f"【中二节奏 实力画像】玩家：{name} | Rating：{rating:.2f}{op_str}{src_suffix}",
        f"诊断：{shortboard}",
        *b30_lines,
        *n20_lines,
        *s10_lines,
        *quality_lines,
        "【封顶铁律，绝不可编造】舞萌只要 ≥ 100.5000%（鸟加）单曲 RA 即 100% 彻底封顶（100.5000% 与 100.9999% 拿的 RA 完全一样，绝不存在 100.7%/100.8% 才封顶的说法！）；中二只要 ≥ 1,009,000（鸟加）即彻底封顶（+2.15）。凡带 `[已满RA封顶]` 标记的曲目严禁说它『没咬住/没封顶/还能推分』，也严禁建议刷 AP/AJ 涨分！B30/N20/S10 必须分开点评，优先提 S10 中能顶进 B30 的潜力曲。\n"
    ]
    return "\n".join(lines)


_MAI_DIFF_FULL = {0: "Basic", 1: "Advanced", 2: "Expert", 3: "Master", 4: "Re:MASTER"}
_CHU_DIFF_FULL = {0: "Basic", 1: "Advanced", 2: "Expert", 3: "Master", 4: "ULTIMA"}


def _mai_rank_badge(ach: float) -> str:
    if ach >= 100.5:
        return "SSS+"
    if ach >= 100.0:
        return "SSS"
    if ach >= 99.5:
        return "SS+"
    if ach >= 99.0:
        return "SS"
    if ach >= 98.0:
        return "S+"
    if ach >= 97.0:
        return "S"
    if ach >= 94.0:
        return "AAA"
    return "AA"


def _chu_rank_badge(score: int) -> str:
    if score >= 1009000:
        return "SSS+"
    if score >= 1007500:
        return "SSS"
    if score >= 1005000:
        return "SS+"
    if score >= 1000000:
        return "SS"
    if score >= 990000:
        return "S+"
    if score >= 975000:
        return "S"
    if score >= 950000:
        return "AAA"
    return "AA"


def _extract_song_id(chart: dict[str, Any], game: str) -> tuple[int, int]:
    """返回 (用于曲绘的 song_id, 原始 song_id)。"""
    raw = chart.get("song_id") if chart.get("song_id") is not None else chart.get("id")
    try:
        sid = int(raw) if raw is not None and raw != "" else 0
    except (TypeError, ValueError):
        sid = 0
    if sid <= 0:
        return 0, 0
    if game == "maimai" and 10000 <= sid < 100000:
        return sid % 10000, sid
    return sid, sid


def _build_mai_card_item(
    c: dict[str, Any],
    pool_tag: str,
    const_index: dict[tuple, float],
    stats_index: dict[tuple, dict[str, Any]],
    extra_tags: list[str] | None = None,
    reason: str = "",
) -> dict[str, Any]:
    jacket_id, raw_sid = _extract_song_id(c, "maimai")
    title = str(c.get("song_name") or c.get("title") or "未知曲目")
    d_idx = c.get("level_index") if c.get("level_index") is not None else c.get("difficulty")
    try:
        d_int = int(d_idx) if d_idx is not None else 3
    except (TypeError, ValueError):
        d_int = 3
    diff_name = _MAI_DIFF_FULL.get(d_int, "Master")
    ds = resolve_chart_const(c, "maimai", const_index)
    const_str = f"{ds:.1f}" if ds > 0 else str(c.get("level") or "?")
    diff_label = f"{diff_name} {const_str}"

    ach = _safe_num(c.get("achievements"), 0.0)
    ra = int(_mai_chart_rating(c))
    badge = _mai_rank_badge(ach)
    score_str = f"{ach:.4f}%"
    ra_str = f"RA: {ra}"

    st = _lookup_chart_stats(c, "maimai", stats_index)
    sub_parts: list[str] = []
    quality_tag = ""
    if isinstance(st, dict):
        avg_val = st.get("avg")
        fit_val = st.get("fit_diff")
        if avg_val is not None and _safe_num(avg_val) > 0:
            sub_parts.append(f"全服均值 {_safe_num(avg_val):.2f}%")
        if fit_val is not None and _safe_num(fit_val) > 0:
            sub_parts.append(f"拟合定数 {_safe_num(fit_val):.2f}")
            if ds > 0:
                delta = _safe_num(fit_val) - ds
                if delta >= 0.2:
                    quality_tag = "硬核亮点"
                elif delta <= -0.25:
                    quality_tag = "水曲"
    if not sub_parts:
        ctype_s = "DX" if str(c.get("type") or "").lower() == "dx" else "STD"
        sub_parts.append(f"{ctype_s} 谱面 | 定数 {const_str}")

    tags: list[str] = []
    for t in [pool_tag, *(extra_tags or [])]:
        if t and t not in tags:
            tags.append(t)
    if quality_tag and quality_tag not in tags:
        tags.append(quality_tag)
    if ach >= 100.5 and "已封顶" not in tags:
        tags.append("已封顶")

    return {
        "song_id": jacket_id,
        "raw_song_id": raw_sid,
        "title": title,
        "diff_label": diff_label,
        "score_str": score_str,
        "ra_str": ra_str,
        "badge": badge,
        "sub_info": " | ".join(sub_parts[:2]),
        "tags": tags[:4],
        "reason": reason,
    }


def _build_chu_card_item(
    c: dict[str, Any],
    pool_tag: str,
    const_index: dict[tuple, float],
    stats_index: dict[tuple, dict[str, Any]],
    extra_tags: list[str] | None = None,
    reason: str = "",
) -> dict[str, Any]:
    jacket_id, raw_sid = _extract_song_id(c, "chunithm")
    title = str(c.get("song_name") or c.get("title") or "未知曲目")
    d_idx = c.get("level_index") if c.get("level_index") is not None else c.get("difficulty")
    try:
        d_int = int(d_idx) if d_idx is not None else 3
    except (TypeError, ValueError):
        d_int = 3
    diff_name = _CHU_DIFF_FULL.get(d_int, "Master")
    ds = resolve_chart_const(c, "chunithm", const_index)
    const_str = f"{ds:.1f}" if ds > 0 else str(c.get("level") or "?")
    diff_label = f"{diff_name} {const_str}"

    sc = int(_safe_num(c.get("score"), 0.0))
    ra = _safe_num(c.get("rating"), 0.0)
    badge = _chu_rank_badge(sc)
    score_str = f"{sc:,}"
    ra_str = f"RA: {ra:.2f}"

    st = _lookup_chart_stats(c, "chunithm", stats_index)
    crec = st.get("chunirec") if isinstance(st, dict) else None
    sub_parts: list[str] = []
    quality_tag = ""
    if isinstance(crec, dict):
        sss_r = _safe_num(crec.get("sss_pct"), 0.0)
        verdict = str(crec.get("verdict") or "")
        if sss_r > 0:
            sub_parts.append(f"中二 鸟率 {sss_r:.1f}%")
        if verdict:
            sub_parts.append(verdict)
            if "偏难" in verdict or "诈称" in verdict:
                quality_tag = "硬核亮点"
            elif "偏易" in verdict or "分奴" in verdict:
                quality_tag = "水曲"
    if not sub_parts:
        sub_parts.append(f"{pool_tag} | 定数 {const_str}")

    tags: list[str] = []
    for t in [pool_tag, *(extra_tags or [])]:
        if t and t not in tags:
            tags.append(t)
    if quality_tag and quality_tag not in tags:
        tags.append(quality_tag)
    if sc >= 1009000 and "已封顶" not in tags:
        tags.append("已封顶")

    return {
        "song_id": jacket_id,
        "raw_song_id": raw_sid,
        "title": title,
        "diff_label": diff_label,
        "score_str": score_str,
        "ra_str": ra_str,
        "badge": badge,
        "sub_info": " | ".join(sub_parts[:2]),
        "tags": tags[:4],
        "reason": reason,
    }


def _chart_uid(c: dict[str, Any]) -> tuple[Any, Any, Any]:
    sid = c.get("song_id") if c.get("song_id") is not None else c.get("id")
    d_idx = c.get("level_index") if c.get("level_index") is not None else c.get("difficulty")
    title = str(c.get("song_name") or c.get("title") or "")
    return (sid, d_idx, title)


def build_profile_card_data(
    game: str,
    player: dict[str, Any],
    bests: dict[str, Any],
    catalog: dict[str, Any] | list[dict[str, Any]] | None = None,
    source_note: str = "",
) -> dict[str, Any]:
    """提取舞萌 DX / 中二节奏长图渲染所需的全部结构化字段。"""
    norm_game = "chunithm" if _resolve_game(game) == "chunithm" else "maimai"
    nickname = str(player.get("name") or "未知玩家")

    if norm_game == "maimai":
        rating = int(_safe_num(player.get("rating"), 0.0))
        band_low = (max(0, rating) // 200) * 200
        rating_band = f"{band_low}-{band_low + 199}"

        std_list = bests.get("standard") or []
        dx_list = bests.get("dx") or []
        const_index = _build_const_index(catalog, "maimai")
        stats_index = _build_stats_index(catalog, "maimai")

        b35_total = int(_safe_num(bests.get("standard_total"), 0.0)) or int(sum(_mai_chart_rating(c) for c in std_list))
        b15_total = int(_safe_num(bests.get("dx_total"), 0.0)) or int(sum(_mai_chart_rating(c) for c in dx_list))
        old_new_str = f"B35 {b35_total} / B15 {b15_total}"

        all_charts = [(c, "旧曲 B35") for c in std_list] + [(c, "新曲 B15") for c in dx_list]
        total_cnt = len(all_charts)
        avg_ach = sum(_safe_num(c.get("achievements")) for c, _ in all_charts) / total_cnt if total_cnt else 0.0
        b35_avg_ach = sum(_safe_num(c.get("achievements")) for c in std_list) / len(std_list) if std_list else 0.0
        b15_avg_ach = sum(_safe_num(c.get("achievements")) for c in dx_list) / len(dx_list) if dx_list else 0.0
        b35_avg_ra = b35_total / len(std_list) if std_list else 0.0
        b15_avg_ra = b15_total / len(dx_list) if dx_list else 0.0
        consts = [resolve_chart_const(c, "maimai", const_index) for c, _ in all_charts]
        valid_consts = [x for x in consts if x > 0]
        avg_const = sum(valid_consts) / len(valid_consts) if valid_consts else 0.0
        capped_cnt = sum(1 for c, _ in all_charts if _safe_num(c.get("achievements")) >= 100.5)

        stats = [
            ("总达成率均值", f"{avg_ach:.2f}%"),
            ("B35 旧曲均值", f"{b35_avg_ach:.2f}% / {b35_avg_ra:.1f}" if std_list else "暂无"),
            ("B15 新曲均值", f"{b15_avg_ach:.2f}% / {b15_avg_ra:.1f}" if dx_list else "暂无"),
            ("平均定数", f"{avg_const:.2f}"),
            ("已封顶 (鸟加)", f"{capped_cnt} / {total_cnt} 首"),
        ]

        # 1. 亮点谱面 (2-4 张)
        highlight_scored: list[tuple[float, dict[str, Any], str]] = []
        for c, ptag in all_charts:
            st = _lookup_chart_stats(c, "maimai", stats_index)
            ds = resolve_chart_const(c, "maimai", const_index)
            ach = _safe_num(c.get("achievements"), 0.0)
            ra = _mai_chart_rating(c)
            fit_delta = (float(st["fit_diff"]) - ds) if (isinstance(st, dict) and st.get("fit_diff") is not None and ds > 0) else 0.0
            avg_delta = (ach - float(st["avg"])) if (isinstance(st, dict) and st.get("avg") is not None and _safe_num(st.get("avg")) > 0) else 0.0
            score = ra * 0.01 + (fit_delta * 3.0 if fit_delta >= 0.2 else 0.0) + (avg_delta * 1.2 if avg_delta >= 0.5 else 0.0)
            if ach >= 100.5:
                score += 0.8
            highlight_scored.append((score, c, ptag))
        highlight_scored.sort(key=lambda x: x[0], reverse=True)
        highlight_items: list[dict[str, Any]] = []
        seen_hl: set[tuple] = set()
        for _, c, ptag in highlight_scored:
            uid = _chart_uid(c)
            if uid in seen_hl:
                continue
            seen_hl.add(uid)
            highlight_items.append(_build_mai_card_item(c, ptag, const_index, stats_index))
            if len(highlight_items) >= 4:
                break

        # 2. 短板 / 地板 (2 张)
        low_candidates: list[tuple[float, dict[str, Any], str]] = []
        if std_list:
            std_min = min(std_list, key=_mai_chart_rating)
            low_candidates.append((_mai_chart_rating(std_min), std_min, "旧曲 B35"))
        if dx_list:
            dx_min = min(dx_list, key=_mai_chart_rating)
            low_candidates.append((_mai_chart_rating(dx_min), dx_min, "新曲 B15"))
        if len(low_candidates) < 2:
            for c, ptag in sorted(all_charts, key=lambda x: _mai_chart_rating(x[0])):
                if all(_chart_uid(c) != _chart_uid(x[1]) for x in low_candidates):
                    low_candidates.append((_mai_chart_rating(c), c, ptag))
                if len(low_candidates) >= 2:
                    break
        low_items = [
            _build_mai_card_item(c, ptag, const_index, stats_index, extra_tags=["池内地板"])
            for _, c, ptag in low_candidates[:2]
        ]

        # 3. 单曲 RA 最高 (1-2 张)
        top_sorted = sorted(all_charts, key=lambda x: (_mai_chart_rating(x[0]), _safe_num(x[0].get("achievements"))), reverse=True)
        top_items = [
            _build_mai_card_item(c, ptag, const_index, stats_index, extra_tags=["最高 RA"])
            for c, ptag in top_sorted[:2]
        ]

        # 4. 推分推荐 (2-4 张，绝不推 AP)
        b35_floor = min((_mai_chart_rating(c) for c in std_list), default=0.0)
        b15_floor = min((_mai_chart_rating(c) for c in dx_list), default=0.0)
        push_pool: list[tuple[int, int, float, dict[str, Any], str, dict[str, Any]]] = []
        for pool_list, ptag, flr in ((std_list, "旧曲 B35", b35_floor), (dx_list, "新曲 B15", b15_floor)):
            for cand in maimai_push_candidates(pool_list, const_index, flr, limit=4):
                push_pool.append((cand["delta"], cand["cap_delta"], cand["const"], cand["chart"], ptag, cand))
        push_pool.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        push_items: list[dict[str, Any]] = []
        seen_push: set[tuple] = set()
        for _, _, _, c, ptag, cand in push_pool:
            uid = _chart_uid(c)
            if uid in seen_push:
                continue
            seen_push.add(uid)
            cap_gain = cand["cap_delta"]
            nxt_gain = cand["delta"]
            gain_tag = f"鸟加 +{cap_gain}" if cap_gain > 0 else f"目标 +{nxt_gain}"
            tgt_ach = cand["target_achievement"]
            gap_ach = max(0.0, tgt_ach - cand["achievement"])
            reason = f"差 {gap_ach:.2f}% 到 {tgt_ach:.1f}%，净赚 +{nxt_gain} RA（鸟加 满潜 +{cap_gain}）"
            push_items.append(_build_mai_card_item(c, ptag, const_index, stats_index, extra_tags=[gain_tag], reason=reason))
            if len(push_items) >= 4:
                break

        sections = [
            {"key": "highlights", "title": "亮点谱面", "theme": "green", "items": highlight_items},
            {"key": "lowlights", "title": "短板 / 地板", "theme": "pink", "items": low_items},
            {"key": "top_ra", "title": "单曲 RA 最高", "theme": "yellow", "items": top_items},
            {"key": "push", "title": "推分推荐", "theme": "orange", "items": push_items},
        ]
        return {
            "game": "maimai",
            "header": {
                "nickname": nickname,
                "rating_str": str(rating),
                "rating_band": rating_band,
                "old_new_str": old_new_str,
                "source_note": str(source_note or "").strip(),
            },
            "stats": stats,
            "sections": sections,
        }

    # ── CHUNITHM ────────────────────────────────────────────────────────
    rating_f = _safe_num(player.get("rating"), 0.0)
    band_idx = math.floor(round(max(0.0, rating_f) * 100.0, 6) / 20.0)
    band_lo = band_idx * 0.20
    rating_band = f"{band_lo:.2f}-{band_lo + 0.19:.2f}"

    b30 = bests.get("bests") or bests.get("best") or []
    n20 = bests.get("new_bests") or bests.get("new") or []
    s10 = bests.get("selections") or bests.get("selection_bests") or []
    const_index = _build_const_index(catalog, "chunithm")
    stats_index = _build_stats_index(catalog, "chunithm")

    b30_avg_ra = _floor_rating_sum([_safe_num(c.get("rating")) for c in b30], len(b30), len(b30), 2) if b30 else 0.0
    n20_avg_ra = _floor_rating_sum([_safe_num(c.get("rating")) for c in n20], len(n20), len(n20), 2) if n20 else 0.0
    b30_floor_ra = min((_safe_num(c.get("rating")) for c in b30), default=0.0)
    old_new_str = f"B30 {b30_avg_ra:.2f} / N20 {n20_avg_ra:.2f}"

    all_charts = [(c, "旧曲 B30") for c in b30] + [(c, "新曲 N20") for c in n20]
    total_cnt = len(all_charts)
    avg_sc = sum(_safe_num(c.get("score")) for c, _ in all_charts) / total_cnt if total_cnt else 0.0
    b30_avg_sc = sum(_safe_num(c.get("score")) for c in b30) / len(b30) if b30 else 0.0
    n20_avg_sc = sum(_safe_num(c.get("score")) for c in n20) / len(n20) if n20 else 0.0
    consts = [resolve_chart_const(c, "chunithm", const_index) for c, _ in all_charts]
    valid_consts = [x for x in consts if x > 0]
    avg_const = sum(valid_consts) / len(valid_consts) if valid_consts else 0.0
    capped_cnt = sum(1 for c, _ in all_charts if int(_safe_num(c.get("score"))) >= 1009000)

    stats = [
        ("B50 均分", f"{int(round(avg_sc)):,}"),
        ("B30 旧曲均值", f"{b30_avg_ra:.2f} ({int(round(b30_avg_sc)):,})" if b30 else "暂无"),
        ("N20 新曲均值", f"{n20_avg_ra:.2f} ({int(round(n20_avg_sc)):,})" if n20 else "暂无"),
        ("平均定数", f"{avg_const:.2f}"),
        ("已封顶 (鸟加)", f"{capped_cnt} / {total_cnt} 首"),
    ]

    # 1. 亮点谱面 (2-4 张)
    hl_scored: list[tuple[float, dict[str, Any], str]] = []
    for c, ptag in all_charts:
        ra = _safe_num(c.get("rating"), 0.0)
        sc = int(_safe_num(c.get("score"), 0.0))
        st = _lookup_chart_stats(c, "chunithm", stats_index)
        crec = st.get("chunirec") if isinstance(st, dict) else None
        verdict = str(crec.get("verdict") or "") if isinstance(crec, dict) else ""
        bonus = 0.35 if ("偏难" in verdict or "诈称" in verdict) else 0.0
        if sc >= 1009000:
            bonus += 0.15
        hl_scored.append((ra + bonus, c, ptag))
    hl_scored.sort(key=lambda x: x[0], reverse=True)
    highlight_items = []
    seen_hl = set()
    for _, c, ptag in hl_scored:
        uid = _chart_uid(c)
        if uid in seen_hl:
            continue
        seen_hl.add(uid)
        highlight_items.append(_build_chu_card_item(c, ptag, const_index, stats_index))
        if len(highlight_items) >= 4:
            break

    # 2. 短板 / 地板 (2 张)
    low_cands: list[tuple[float, dict[str, Any], str]] = []
    if b30:
        b30_min = min(b30, key=lambda x: _safe_num(x.get("rating")))
        low_cands.append((_safe_num(b30_min.get("rating")), b30_min, "旧曲 B30"))
    if n20:
        n20_min = min(n20, key=lambda x: _safe_num(x.get("rating")))
        low_cands.append((_safe_num(n20_min.get("rating")), n20_min, "新曲 N20"))
    if len(low_cands) < 2:
        for c, ptag in sorted(all_charts, key=lambda x: _safe_num(x[0].get("rating"))):
            if all(_chart_uid(c) != _chart_uid(x[1]) for x in low_cands):
                low_cands.append((_safe_num(c.get("rating")), c, ptag))
            if len(low_cands) >= 2:
                break
    low_items = [
        _build_chu_card_item(c, ptag, const_index, stats_index, extra_tags=["池内地板"])
        for _, c, ptag in low_cands[:2]
    ]

    # 3. 单曲 RA 最高 (1-2 张)
    top_sorted = sorted(all_charts, key=lambda x: (_safe_num(x[0].get("rating")), int(_safe_num(x[0].get("score")))), reverse=True)
    top_items = [
        _build_chu_card_item(c, ptag, const_index, stats_index, extra_tags=["最高 RA"])
        for c, ptag in top_sorted[:2]
    ]

    # 4. 推分推荐 (2-4 张，含 S10 进 B30，绝不推 AJ)
    push_items: list[dict[str, Any]] = []
    seen_push: set[tuple] = set()
    if s10:
        for cand in chunithm_s10_to_b30_candidates(s10, const_index, b30_floor_ra, limit=2):
            c = cand["chart"]
            uid = _chart_uid(c)
            if uid in seen_push:
                continue
            seen_push.add(uid)
            tgt = cand["recommended_target"]
            tot_delta = cand["recommended_total_delta"]
            sss_plus_tot = cand["sss_plus_total_delta"]
            tag = f"进B30 +{tot_delta:.2f}"
            reason = f"S10 候补推至 {tgt:,} 可顶进 B30，总分 +{tot_delta:.3f}（1009k +{sss_plus_tot:.3f}）"
            push_items.append(
                _build_chu_card_item(c, "S10候补", const_index, stats_index, extra_tags=[tag], reason=reason)
            )

    pool_pushes: list[tuple[float, float, dict[str, Any], str, dict[str, Any]]] = []
    for pool_list, ptag in ((n20, "新曲 N20"), (b30, "旧曲 B30")):
        for cand in chunithm_push_candidates(pool_list, const_index, limit=4):
            pool_pushes.append((cand["total_delta"], cand["cap_total_delta"], cand["chart"], ptag, cand))
    pool_pushes.sort(key=lambda x: (x[0], x[1]), reverse=True)
    for _, _, c, ptag, cand in pool_pushes:
        if len(push_items) >= 4:
            break
        uid = _chart_uid(c)
        if uid in seen_push:
            continue
        seen_push.add(uid)
        tgt = cand["target_score"]
        tot_d = cand["total_delta"]
        cap_d = cand["cap_total_delta"]
        tag = f"鸟加 +{cap_d:.2f}" if cap_d > 0 else f"目标 +{tot_d:.2f}"
        reason = f"差 {max(0, tgt - cand['score']):,} 分到 {tgt:,}，总分 +{tot_d:.3f}（鸟加 满潜 +{cap_d:.3f}）"
        push_items.append(_build_chu_card_item(c, ptag, const_index, stats_index, extra_tags=[tag], reason=reason))

    sections = [
        {"key": "highlights", "title": "亮点谱面", "theme": "green", "items": highlight_items},
        {"key": "lowlights", "title": "短板 / 地板", "theme": "pink", "items": low_items},
        {"key": "top_ra", "title": "单曲 RA 最高", "theme": "yellow", "items": top_items},
        {"key": "push", "title": "推分推荐", "theme": "orange", "items": push_items},
    ]
    return {
        "game": "chunithm",
        "header": {
            "nickname": nickname,
            "rating_str": f"{rating_f:.2f}",
            "rating_band": rating_band,
            "old_new_str": old_new_str,
            "source_note": str(source_note or "").strip(),
        },
        "stats": stats,
        "sections": sections,
    }
