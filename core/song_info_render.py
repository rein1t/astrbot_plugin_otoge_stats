# -*- coding: utf-8 -*-
"""八游 Y2K Retro OS 横向单曲查歌信息卡渲染器。"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from .board_render import (
    _Card,
    _DIFF_BARS,
    _GAMES,
    _INK,
    _SOFT,
    _WIN_BORDER,
    _WIN_LIGHT,
    _WIN_SHADE,
    _draw_pill,
    _lerp_color,
    _save_png,
)
from .extra_catalog import SONG_INFO_EXTRA_GAMES
from .iidx_catalog import IIDX_DIFFICULTIES, iidx_generation
from .jackets import resolve_jacket_path

_PLUGIN_DIR = Path(__file__).resolve().parent.parent

_CANVAS_W = 1440
_SCALE = 2
_COMPOSITE_PADDING = 36  # physical pixels at 2×
_COMPOSITE_GAP = 28
_COMPOSITE_MAX_HEIGHT = 10_000
_WIN_X0 = 22
_WIN_Y0 = 16
_WIN_X1 = _CANVAS_W - 22  # 1418
_TITLE_BAR_H = 28
_FOOTER_H = 34

_LEFT_X0 = 40
_LEFT_X1 = 346
_COVER_SIZE = 276
_COVER_X = _LEFT_X0 + ((_LEFT_X1 - _LEFT_X0) - _COVER_SIZE) // 2  # 55
_COVER_Y = 62

_RIGHT_X0 = 364
_RIGHT_X1 = _CANVAS_W - 42  # 1398, width = 1034

_TABLE_Y = 128
_TABLE_GAP = 6
_HEADER_BAR_H = 30  # 顶部表头栏加高，字号更清晰
_HEADER_FONT_SIZE = 12

# 统一行高：无论该行有没有谱师，所有难度行外框的长度与高度完全一致（不再按谱师动态增高）。
_ROW_H = 78
_ROW_H_COMPACT = 70
_DESIGNER_MAX_W = 440

_SSS_COLOR = (82, 68, 204)
_SSS_PLUS_COLOR = (204, 118, 18)

_GAME_TITLE_BAR = {
    "maimai": ("MAIMAI DX // SONG INFO", ((18, 130, 182), (146, 98, 242))),
    "chunithm": ("CHUNITHM // SONG INFO", ((108, 99, 255), (235, 92, 210))),
    "ongeki": ("O.N.G.E.K.I. // SONG INFO", ((214, 52, 118), (148, 86, 232))),
    "sdvx": ("SOUND VOLTEX // SONG INFO", ((68, 65, 218), (216, 45, 142))),
    "jubeat": ("jubeat // SONG INFO", ((16, 135, 119), (118, 161, 39))),
    "gc": ("GROOVE COASTER // SONG INFO", ((22, 100, 192), (136, 54, 211))),
    "iidx": ("beatmania IIDX // SONG INFO", ((83, 55, 169), (25, 126, 189))),
    "taiko": ("TAIKO NO TATSUJIN // SONG INFO", ((202, 55, 71), (235, 122, 34))),
}

_EXTRA_SHORT = {"sdvx": "SDVX", "jubeat": "jubeat", "gc": "GROOVE COASTER"}
_EXTRA_COLORS = {
    "iidx": ((34, 135, 83), (42, 105, 202), (162, 99, 16), (192, 49, 67), (119, 60, 181)),
    "sdvx": ((81, 63, 212), (184, 110, 12), (216, 42, 103), (91, 114, 131), (192, 36, 127),
             (197, 71, 37), (21, 124, 171), (161, 52, 178), (19, 101, 200), (158, 86, 14), (10, 136, 112)),
    "jubeat": ((49, 139, 46), (166, 113, 13), (200, 43, 102)),
    "gc": ((34, 122, 215), (25, 143, 101), (211, 67, 43), (168, 48, 153)),
    "taiko": ((213, 79, 37), (37, 144, 63), (40, 110, 208), (213, 38, 128), (117, 57, 176)),
}
_TAIKO_BADGES = (
    (("ポップス", "pops", "流行"), "POPS", "流行音乐", (27, 221, 236)),
    (("アニメ", "anime", "动漫"), "ANIME", "动画音乐", (255, 149, 65)),
    (("ボーカロイド", "vocaloid"), "VOCALOID", "虚拟歌手", (36, 230, 194)),
    (("バラエティ", "variety", "综艺"), "VARIETY", "综艺杂项", (76, 231, 133)),
    (("クラシック", "classic", "古典"), "CLASSIC", "古典音乐", (255, 190, 57)),
    (("ゲーム", "game", "游戏"), "GAME", "游戏音乐", (187, 140, 255)),
    (("ナムコ", "namco"), "NAMCO ORIGINAL", "南梦宫原创", (255, 115, 175)),
    (("キッズ", "kids", "儿童"), "KIDS", "儿童音乐", (255, 218, 98)),
)

_META_PILL_STYLES = (
    ("分类", (255, 224, 236), (192, 46, 108)),
    ("版本", (218, 246, 242), (18, 128, 116)),
    ("BPM", (234, 226, 255), (104, 58, 196)),
    ("上线时间", (255, 236, 214), (188, 96, 18)),
)

_NOTE_LABEL_COLORS = {
    "NOTES": _INK,
    "TAP": (214, 52, 84),
    "HOLD": (204, 122, 16),
    "SLIDE": (28, 116, 214),
    "TOUCH": (28, 158, 176),
    "BREAK": (218, 78, 32),
    "AIR": (34, 152, 84),
    "FLICK": (24, 152, 184),
    "BELL": (204, 122, 16),
    "MAX P-SCORE": (132, 56, 184),
}


def _diff_colors(game: str, diff_idx: int) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    if palette := _EXTRA_COLORS.get(game):
        accent = palette[max(0, min(len(palette) - 1, int(diff_idx)))]
        return accent, accent
    bars = _DIFF_BARS.get(game, _DIFF_BARS["maimai"])
    idx = max(0, min(len(bars) - 1, int(diff_idx)))
    return bars[idx][1], bars[idx][2]


def _format_const(val: float | None, *, level: str = "", allow_zero_level: bool = False) -> str:
    if val is not None:
        if allow_zero_level and val == 0 and str(level).strip() == "0":
            return "0"
        return f"{val:.1f}"
    if allow_zero_level and str(level).strip() == "0":
        return "0"
    return "-"


def _format_int_cell(val: Any) -> str:
    if val is None or val == "":
        return "-"
    try:
        return str(int(val))
    except (TypeError, ValueError):
        return "-"


def _draw_taiko_badge(card, box, song_info):
    x0, y0, x1, y1 = box
    category = str(song_info.get("category") or "").casefold()
    tag, label, hue = next(((tag, label, hue) for keys, tag, label, hue in _TAIKO_BADGES
                            if any(key in category for key in keys)), ("ARCADE", "街机曲库", (255, 132, 110)))
    dark = (22, 19, 51)
    card.h_gradient_box(box, dark, _lerp_color(dark, hue, .47), radius=6)
    grid = _lerp_color(dark, hue, .26)
    for dx in range(16, 270, 16):
        card.line([(x0 + dx, y0 + 14), (x0 + dx, y1 - 14)], fill=grid)
    for dy in range(16, 270, 16):
        card.line([(x0 + 14, y0 + dy), (x1 - 14, y0 + dy)], fill=grid)
    for cx, cy, r in ((62, 116, 38), (215, 84, 39), (218, 207, 25), (55, 215, 22)):
        for inset in (0, 7, 12):
            card.draw.ellipse(card.sbox((x0 + cx - r + inset, y0 + cy - r + inset,
                                        x0 + cx + r - inset, y0 + cy + r - inset)),
                              outline=_lerp_color(dark, hue, .50), width=card.sw(1))
    _draw_pill(card, x0 + 18, y0 + 18, tag, hue, dark, w=144, h=23, size=11, role="tech")
    card.centered_text((x0, y0 + 78, x1, y0 + 150), "TAIKO", 54, color=(255, 255, 255), bold=True, role="display")
    card.centered_text((x0, y0 + 151, x1, y0 + 190), label, 23, color=hue, bold=True)
    levels = [c["level"].lstrip("★") for c in song_info.get("charts", ()) if c.get("level")]
    stars = "★ " + " · ".join(levels) if levels else "街机太鼓谱面"
    card.rounded((x0 + 18, y1 - 51, x1 - 18, y1 - 18), 7, fill=dark, outline=hue)
    card.centered_text((x0 + 18, y1 - 51, x1 - 18, y1 - 18), stars, 16, color=hue, bold=True)


def _draw_iidx_badge(card, box, info):
    x0, y0, x1, y1 = box
    tag, subtitle, _, hue = iidx_generation(info.get("display_version"))
    dark = (19, 19, 46)
    card.h_gradient_box(box, dark, _lerp_color(dark, hue, .38), radius=6)
    for y in range(y0 + 8, y1 - 4, 5):
        card.line([(x0 + 5, y), (x1 - 5, y)], fill=_lerp_color(dark, hue, .21))
    cx, cy = x0 + 164, y0 + 123
    for radius in (18, 30, 55, 71, 92, 106):
        card.draw.ellipse(card.sbox((cx - radius, cy - radius, cx + radius, cy + radius)),
                          outline=_lerp_color(dark, hue, .46), width=card.sw(1))
    for dy, width in ((59, 54), (66, 30), (199, 32)):
        card.line([(x0 + 18, y0 + dy), (x0 + 18 + width, y0 + dy)], fill=hue)
    _draw_pill(card, x0 + 18, y0 + 18, tag, hue, dark, w=153, h=23, size=11, role="tech")
    card.centered_text((x0, y0 + 77, x1, y0 + 151), "IIDX", 66, color=(255, 255, 255), bold=True, role="display")
    size = 23
    while size > 13 and card.text_width(subtitle, size, bold=True) > x1 - x0 - 30:
        size -= 1
    card.centered_text((x0, y0 + 153, x1, y0 + 192), subtitle, size, color=hue, bold=True)
    levels = {"sp": 0, "dp": 0}
    for chart in info.get("charts", ()):
        kind, level = chart.get("type"), str(chart.get("level"))
        if kind in levels and level in {str(v) for v in range(1, 13)}:
            levels[kind] = max(levels[kind], int(level))
    overview = " · ".join(f"{k.upper()} " + (f"★{v}" if v else "—") for k, v in levels.items())
    panel = (x0 + 18, y1 - 51, x1 - 18, y1 - 18)
    card.rounded(panel, 7, fill=dark, outline=hue)
    card.centered_text(panel, overview, 16, color=hue, bold=True)


def _draw_cover_box(
    card: _Card,
    game: str,
    song_info: dict[str, Any],
    cache_dir: Path | None,
    catalog: dict | None,
) -> None:
    x0, y0 = _COVER_X, _COVER_Y
    x1, y1 = x0 + _COVER_SIZE, y0 + _COVER_SIZE
    card.shadow((x0 - 3, y0 - 3, x1 + 3, y1 + 3), offset=4, radius=10)
    card.rounded((x0 - 3, y0 - 3, x1 + 3, y1 + 3), 10, fill=(255, 255, 255), outline=_WIN_BORDER, width=2)

    if game == "iidx":
        _draw_iidx_badge(card, (x0, y0, x1, y1), song_info)
        return
    if game == "taiko":
        _draw_taiko_badge(card, (x0, y0, x1, y1), song_info)
        return

    cover_path = None
    if cache_dir is not None:
        cover_path = resolve_jacket_path(
            cache_dir,
            game,
            image_name=str(song_info.get("image_name") or ""),
            song_id=song_info.get("id"),
            catalog=catalog,
        )

    drawn = False
    if cover_path is not None:
        try:
            with Image.open(cover_path) as img:
                card.paste_image(img.convert("RGB"), (x0, y0, x1, y1))
                drawn = True
        except (OSError, ValueError, Image.DecompressionBombError):
            drawn = False

    if not drawn:
        accent = _GAME_TITLE_BAR[game][1][0] if game in SONG_INFO_EXTRA_GAMES else _GAMES[game]["accent"]
        card.h_gradient_box((x0, y0, x1, y1), (238, 228, 255), (218, 242, 255))
        short = _EXTRA_SHORT.get(game) or _GAMES[game]["short"]
        card.centered_text((x0, y0 + 96, x1, y0 + 136), short, 28, color=accent, bold=True, role="display")
        label, role = ("暂无曲绘", "cjk") if game in SONG_INFO_EXTRA_GAMES else ("NO JACKET", "pixel")
        card.centered_text((x0, y0 + 144, x1, y0 + 172), label, 14, color=_SOFT, bold=True, role=role)


def _draw_meta_grid(card: _Card, song_info: dict[str, Any]) -> int:
    top_y = _COVER_Y + _COVER_SIZE + 18  # 356
    col_w = 146
    col_xs = (_LEFT_X0 + 4, _LEFT_X0 + 4 + col_w + 8)
    values = (
        song_info.get("category") or "—",
        song_info.get("version") or "—",
        song_info.get("bpm") or "—",
        song_info.get("release_date") or "—",
    )

    styles = _META_PILL_STYLES
    if song_info.get("game") == "iidx":
        styles = tuple((label, *style[1:]) for label, style in zip(("流派", "世代", "BPM", "内部ID"), styles))
        values = (*values[:3], song_info.get("id") or "—")

    for idx, ((label, pill_bg, pill_fg), val) in enumerate(zip(styles, values)):
        cx = col_xs[idx % 2]
        cy = top_y + (idx // 2) * 58
        _draw_pill(card, cx, cy, label, pill_bg, pill_fg, w=68, h=19, size=11, role="cjk")
        val_str = str(val or "—")
        val_size = 17
        while val_size > 12 and card.text_width(val_str, val_size, bold=True, role="cjk") > col_w - 4:
            val_size -= 1
        card.text(cx + 2, cy + 24, val_str, val_size, color=_INK, bold=True, width=col_w - 4, role="cjk")

    return top_y + 114


def _wrap_aliases(card: _Card, aliases: list[str], max_w: float) -> list[str]:
    shown = [str(a).strip() for a in aliases[:6] if str(a).strip()]
    if not shown:
        return []
    sep = " · "
    lines: list[str] = []
    cur = ""
    for item in shown:
        candidate = f"{cur}{sep}{item}" if cur else item
        if card.text_width(candidate, 13, bold=False, role="cjk") <= max_w:
            cur = candidate
        else:
            if cur:
                lines.append(cur)
                if len(lines) >= 2:
                    break
                cur = item
            else:
                lines.append(item)
                if len(lines) >= 2:
                    break
                cur = ""
    if cur and len(lines) < 2:
        lines.append(cur)
    return lines[:2]


def _draw_aliases_box(card: _Card, aliases: list[str], top_y: int) -> int:
    if not aliases:
        return top_y
    box_x0, box_x1 = _LEFT_X0 + 2, _LEFT_X1 - 2
    box_y0 = top_y + 10
    lines = _wrap_aliases(card, aliases, (box_x1 - box_x0) - 20)
    if not lines:
        return top_y
    box_h = 34 + len(lines) * 20
    box_y1 = box_y0 + box_h

    card.rect((box_x0, box_y0, box_x1, box_y1), fill=(246, 242, 255), outline=_WIN_BORDER, width=1)
    card.line([(box_x0 + 1, box_y0 + 1), (box_x1 - 1, box_y0 + 1)], fill=_WIN_SHADE, width=1)
    card.line([(box_x0 + 1, box_y0 + 1), (box_x0 + 1, box_y1 - 1)], fill=_WIN_SHADE, width=1)
    card.line([(box_x0 + 1, box_y1 - 1), (box_x1 - 1, box_y1 - 1)], fill=_WIN_LIGHT, width=1)
    card.line([(box_x1 - 1, box_y0 + 1), (box_x1 - 1, box_y1 - 1)], fill=_WIN_LIGHT, width=1)

    _draw_pill(card, box_x0 + 8, box_y0 + 7, "别名", (230, 218, 255), (104, 58, 196), w=44, h=18, size=10, role="cjk")
    if len(aliases) > 6:
        card.text(box_x0 + 58, box_y0 + 9, f"共 {len(aliases)} 个", 11, color=_SOFT, role="cjk")
    for idx, line in enumerate(lines):
        card.text(box_x0 + 10, box_y0 + 30 + idx * 20, line, 13, color=_INK, width=(box_x1 - box_x0) - 20, role="cjk")
    return box_y1


def _draw_header_area(card: _Card, game: str, song_info: dict[str, Any]) -> None:
    title = str(song_info.get("title") or "Unknown")
    max_title_w = _RIGHT_X1 - _RIGHT_X0 - 8
    title_size = 30
    while title_size > 20 and card.text_width(title, title_size, bold=True, role="cjk") > max_title_w:
        title_size -= 1
    card.text(_RIGHT_X0, 56, title, title_size, color=_INK, bold=True, width=max_title_w, role="cjk")

    badges: list[tuple[str, tuple[int, int, int], tuple[int, int, int]]] = []
    if game == "maimai" and song_info.get("has_sd") and song_info.get("has_dx"):
        badges.append(("STD + DX", (218, 238, 255), (24, 108, 188)))
    if game == "chunithm" and song_info.get("has_ultima"):
        badges.append(("ULT", (46, 20, 38), (255, 224, 236)))
    if game == "ongeki" and song_info.get("has_lunatic"):
        badges.append(("LUN", (48, 20, 58), (248, 216, 255)))
    if song_info.get("jp_only"):
        badges.append(("JP ONLY", (255, 230, 240), (192, 42, 108)))

    badge_total_w = sum(max(44, int(card.text_width(lbl, 11, bold=True, role="pixel")) + 16) + 6 for lbl, _, _ in badges)
    artist = str(song_info.get("artist") or "—")
    artist_max_w = max(200, max_title_w - badge_total_w - 8)
    card.text(_RIGHT_X0, 96, artist, 17, color=_SOFT, bold=True, width=artist_max_w, role="cjk")

    bx = _RIGHT_X1 - badge_total_w + 6
    for lbl, bg, fg in badges:
        pw = max(44, int(card.text_width(lbl, 11, bold=True, role="pixel")) + 16)
        _draw_pill(card, bx, 96, lbl, bg, fg, w=pw, h=21, size=11, role="pixel")
        bx += pw + 6



def _extra_values(game, chart, song_info):
    level = chart.get("level") or "—"
    if game == "sdvx":
        regions = chart.get("regions")
        if isinstance(regions, dict):
            regions = " / ".join(str(r).upper() for r, flag in regions.items() if flag)
        elif isinstance(regions, str):
            regions = regions.strip().upper()
        else:
            regions = ""
        return {"level": level, "region": regions}
    if game == "jubeat":
        kind = chart.get("type") or "std"
        return {"kind": "[2]" if kind == "v2" else kind.upper(), "level": level}
    if game == "gc":
        version = song_info.get("version")
        return {"level": level, "version": version if version not in ("—", "-") else ""}
    density = chart.get("max_density")
    branch = chart.get("is_branched")
    return {"level": level, "combo": str(chart.get("max_combo") or ""),
            "density": f"{density:g}/s" if density else "", "branch": "有" if branch else "—" if branch is False else ""}


_EXTRA_HEADERS = {
    "sdvx": (("level", "等级 / 定数"), ("region", "收录地区")),
    "jubeat": (("kind", "谱面类型"), ("level", "等级 / 定数")),
    "gc": (("level", "等级"), ("version", "收录版本")),
    "taiko": (("level", "星级"), ("combo", "最大连击"), ("density", "最大密度"), ("branch", "谱面分歧")),
}


def _iidx_rows(charts):
    grouped = {}
    for chart in charts:
        idx, kind = chart.get("difficulty"), chart.get("type")
        if isinstance(idx, int) and 0 <= idx < len(IIDX_DIFFICULTIES) and kind in ("sp", "dp"):
            grouped.setdefault(idx, {}).setdefault(kind, chart)
    for idx, modes in sorted(grouped.items()):
        row = {"difficulty": idx, "difficulty_name": IIDX_DIFFICULTIES[idx], "cells": {}}
        for kind in ("sp", "dp"):
            chart = modes.get(kind, {})
            tier_keys = ("ncTier", "hcTier") if kind == "sp" else ("dpTier",)
            row["cells"].update({
                f"{kind}_level": str(chart.get("level") or ""),
                f"{kind}_notes": str(chart.get("notecount") or ""),
                f"{kind}_tier": " / ".join(str(chart[k]) for k in tier_keys if chart.get(k)),
            })
        yield row


def _draw_column_headers(card: _Card, game: str, y: int, song_info=None) -> dict[str, Any]:
    bar_x0, bar_x1 = _RIGHT_X0, _RIGHT_X1
    card.rounded((bar_x0, y, bar_x1, y + _HEADER_BAR_H), 8, fill=(238, 234, 252), outline=(206, 198, 232), width=1)

    if game == "iidx":
        rows = list(_iidx_rows((song_info or {}).get("charts", ())))
        entries = [("diff", "难度", 173, _SOFT)]
        for kind, color in (("sp", (89, 51, 155)), ("dp", (25, 103, 157))):
            for key, label, weight in (("level", "等级", 100), ("notes", "物量", 116), ("tier", "定级", 150)):
                key = f"{kind}_{key}"
                if not key.endswith("_tier") or any(row["cells"][key] for row in rows):
                    entries.append((key, f"{kind.upper()} {label}", weight, color))
        start, width = bar_x0 + 14, bar_x1 - bar_x0 - 28
        weights = sum(entry[2] for entry in entries)
        cols, headers, offset = {}, [], 0
        for key, label, weight, color in entries:
            col = (start + offset * width // weights, start + (offset + weight) * width // weights)
            cols[key] = col
            headers.append((col, label, color))
            offset += weight
    elif game in SONG_INFO_EXTRA_GAMES:
        info = song_info or {}
        values = [_extra_values(game, ch, info) for ch in info.get("charts", ())]
        # A missing value on one chart is a dash; an entirely empty column is not shown.
        entries = [(key, label) for key, label in _EXTRA_HEADERS[game]
                   if key == "level" or (any(ch.get("is_branched") is True for ch in info.get("charts", ()))
                                         if key == "branch" else any(row[key] for row in values))]
        entries.insert(0, ("diff", "难度"))
        start, width = bar_x0 + 14, bar_x1 - bar_x0 - 28
        cols = {key: (start + i * width // len(entries), start + (i + 1) * width // len(entries))
                for i, (key, _) in enumerate(entries)}
        headers = [(cols[key], label, _SOFT if key == "diff" else _INK) for key, label in entries]
    elif game == "maimai":
        cols = {
            "diff": (374, 518),
            "cn": (524, 598),
            "jp": (604, 678),
            "div": 688,
            "notes": [
                ("NOTES", "total", 698, 810),
                ("TAP", "tap", 812, 924),
                ("HOLD", "hold", 926, 1038),
                ("SLIDE", "slide", 1040, 1152),
                ("TOUCH", "touch", 1154, 1266),
                ("BREAK", "break", 1268, 1388),
            ],
        }
        headers = [
            (cols["diff"], "难度", _SOFT),
            (cols["cn"], "国服定数", _INK),
            (cols["jp"], "日服定数", _INK),
        ] + [((x0, x1), lbl, _NOTE_LABEL_COLORS[lbl]) for lbl, _, x0, x1 in cols["notes"]]
    elif game == "chunithm":
        cols = {
            "diff": (374, 506),
            "cn": (512, 580),
            "jp": (586, 654),
            "div1": 664,
            "sss": (670, 768),
            "sss_plus": (772, 870),
            "div2": 876,
            "notes": [
                ("NOTES", "total", 882, 964),
                ("TAP", "tap", 966, 1048),
                ("HOLD", "hold", 1050, 1132),
                ("SLIDE", "slide", 1134, 1216),
                ("AIR", "air", 1218, 1300),
                ("FLICK", "flick", 1302, 1388),
            ],
        }
        headers = [
            (cols["diff"], "难度", _SOFT),
            (cols["cn"], "国服定数", _INK),
            (cols["jp"], "日服定数", _INK),
            (cols["sss"], "鸟率", _SSS_COLOR),
            (cols["sss_plus"], "鸟加率", _SSS_PLUS_COLOR),
        ] + [((x0, x1), lbl, _NOTE_LABEL_COLORS[lbl]) for lbl, _, x0, x1 in cols["notes"]]
    else:
        cols = {
            "diff": (374, 518),
            "jp": (524, 670),
            "div1": 680,
            "notes": (692, 918),
            "bell": (922, 1148),
            "max_p": (1152, 1388),
        }
        headers = [
            (cols["diff"], "难度", _SOFT),
            (cols["jp"], "日服定数", _INK),
            (cols["notes"], "NOTES", _NOTE_LABEL_COLORS["NOTES"]),
            (cols["bell"], "BELL", _NOTE_LABEL_COLORS["BELL"]),
            (cols["max_p"], "MAX P-SCORE", _NOTE_LABEL_COLORS["MAX P-SCORE"]),
        ]

    for (hx0, hx1), label, color in headers:
        role = "tech" if label.isascii() else "cjk"
        card.centered_text((hx0, y + 2, hx1, y + _HEADER_BAR_H - 2), label, _HEADER_FONT_SIZE, color=color, bold=True, role=role)

    return cols


def _draw_row_shell(card: _Card, game: str, diff_idx: int, y: int, row_h: int) -> None:
    c1, c2 = _diff_colors(game, diff_idx)
    bg_tint = _lerp_color((255, 255, 255), c2, 0.13)
    border_col = _lerp_color((255, 255, 255), c1, 0.42)
    box = (_RIGHT_X0, y, _RIGHT_X1, y + row_h)
    card.shadow(box, offset=2, radius=12)
    card.rounded(box, 12, fill=bg_tint, outline=border_col, width=1)
    card.rounded((_RIGHT_X0 + 6, y + 7, _RIGHT_X0 + 10, y + row_h - 7), 2, fill=c1)


def _draw_diff_pill(
    card: _Card,
    game: str,
    chart: dict[str, Any],
    col: tuple[int, int],
    y: int,
    *,
    show_type_badge: bool,
) -> None:
    c1, _ = _diff_colors(game, chart["difficulty"])
    pill_w = 88 if show_type_badge else 114
    group_w = pill_w + (5 + 32 if show_type_badge else 0)
    x0 = (col[0] + col[1] - group_w) // 2
    _draw_pill(card, x0, y, chart["difficulty_name"], c1, (255, 255, 255), w=pill_w, h=24, size=11, role="tech")
    if show_type_badge:
        is_dx = chart.get("type") == "dx"
        tag = "DX" if is_dx else "SD"
        bg = (255, 226, 240) if is_dx else (218, 240, 255)
        fg = (198, 42, 118) if is_dx else (20, 110, 186)
        _draw_pill(card, x0 + pill_w + 5, y + 2, tag, bg, fg, w=32, h=20, size=10, role="pixel")


def _jp_const_color(cn_const: float | None, jp_const: float | None) -> tuple[int, int, int]:
    if cn_const is None or jp_const is None:
        return _INK
    cn_r, jp_r = round(cn_const, 1), round(jp_const, 1)
    if jp_r > cn_r:
        return (214, 36, 138)
    if jp_r < cn_r:
        return (18, 128, 204)
    return _INK


def _draw_v_divider(card: _Card, x: int, y: int, row_h: int) -> None:
    card.line([(x, y + 10), (x, y + row_h - 10)], fill=(208, 200, 230), width=1)


def _draw_value(card: _Card, col: tuple[int, int], y: int, row_h: int, value: str, size: int, color=_INK) -> None:
    x0, x1 = col
    card.centered_text((x0, y + 4, x1, y + row_h - 4), value, size,
                       color=color, bold=True, role="display")


def _draw_extra_value(card, col, y, row_h, value, size):
    value = " ".join(value.split())
    max_width = col[1] - col[0] - 16

    def width(text):
        return card.text_width(text, size, bold=True, role="display")

    while size > 13 and width(value) > max_width:
        size -= 1
    if width(value) > max_width:
        suffix = "..."
        lo, hi = 0, len(value)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if width(value[:mid] + suffix) <= max_width:
                lo = mid
            else:
                hi = mid - 1
        value = value[:lo] + suffix if width(suffix) <= max_width else ""
    _draw_value(card, col, y, row_h, value, size)


def _draw_consts(card: _Card, chart: dict[str, Any], cols: dict[str, Any], y: int, row_h: int, size: int) -> None:
    cn, jp = chart.get("cn_const"), chart.get("jp_const")
    _draw_value(card, cols["cn"], y, row_h, _format_const(cn), size)
    _draw_value(card, cols["jp"], y, row_h, _format_const(jp), size, _jp_const_color(cn, jp))


def _draw_note_values(card: _Card, chart: dict[str, Any], cols: dict[str, Any], y: int, row_h: int, size: int) -> None:
    notes = chart.get("notes") or {}
    for _, key, x0, x1 in cols["notes"]:
        _draw_value(card, (x0, x1), y, row_h, _format_int_cell(notes.get(key)), size)


def _draw_maimai_row(card: _Card, chart: dict[str, Any], cols: dict[str, Any], y: int, row_h: int, compact: bool) -> None:
    _draw_consts(card, chart, cols, y, row_h, 24 if compact else 26)
    _draw_v_divider(card, cols["div"], y, row_h)
    _draw_note_values(card, chart, cols, y, row_h, 23 if compact else 25)


def _draw_chuni_row(card: _Card, chart: dict[str, Any], cols: dict[str, Any], y: int, row_h: int, compact: bool) -> None:
    _draw_consts(card, chart, cols, y, row_h, 23 if compact else 25)
    _draw_v_divider(card, cols["div1"], y, row_h)
    _draw_v_divider(card, cols["div2"], y, row_h)
    cr = chart.get("chunirec")
    for key, color in (("sss", _SSS_COLOR), ("sss_plus", _SSS_PLUS_COLOR)):
        pct = cr.get(f"{key}_pct") if isinstance(cr, dict) else None
        value = f"{float(pct):.1f}%" if pct is not None else "-"
        _draw_value(card, cols[key], y, row_h, value, 20 if compact else 21,
                    color if pct is not None else _SOFT)
    _draw_note_values(card, chart, cols, y, row_h, 22 if compact else 24)


def _draw_ongeki_row(card: _Card, chart: dict[str, Any], cols: dict[str, Any], y: int, row_h: int, compact: bool) -> None:
    size = 24 if compact else 26
    jp = _format_const(chart.get("jp_const"), level=str(chart.get("level", "")), allow_zero_level=True)
    _draw_value(card, cols["jp"], y, row_h, jp, size)
    _draw_v_divider(card, cols["div1"], y, row_h)
    total = (chart.get("notes") or {}).get("total")
    max_p = int(total) * 2 if isinstance(total, (int, float)) else None
    for key, value in (("notes", total), ("bell", chart.get("bells")), ("max_p", max_p)):
        _draw_value(card, cols[key], y, row_h, _format_int_cell(value), size)


_ROW_DRAWERS = {"maimai": _draw_maimai_row, "chunithm": _draw_chuni_row, "ongeki": _draw_ongeki_row}


def render_song_info_card(
    song_info: dict[str, Any],
    out_dir: Path,
    cache_dir: Path | None = None,
    catalog: dict | None = None,
) -> Path:
    """渲染 Y2K Retro OS 横向单曲查歌信息卡并保存为 PNG。"""
    card = _draw_song_info_card(song_info, cache_dir, catalog)
    try:
        target_dir = Path(out_dir) if out_dir else (_PLUGIN_DIR / "tmp_cards")
        return card.save(target_dir, f"{_song_game(song_info)}_song_info")
    finally:
        card.image.close()


def _song_game(song_info: dict[str, Any]) -> str:
    game = str(song_info.get("game") or "chunithm")
    return game if game in _GAME_TITLE_BAR else "chunithm"


def _song_info_layout(song_info: dict[str, Any]) -> tuple[int, int, int, int, int]:
    """Return row height/gap/top, window bottom, and logical canvas height."""
    charts = song_info.get("charts") or []
    count = sum(1 for _ in _iidx_rows(charts)) if _song_game(song_info) == "iidx" else len(charts)
    compact = count >= (6 if _song_game(song_info) in SONG_INFO_EXTRA_GAMES else 8)
    row_h = _ROW_H_COMPACT if compact else _ROW_H
    row_gap = 8 if compact else 10
    rows_top = _TABLE_Y + _HEADER_BAR_H + _TABLE_GAP
    rows_h = count * row_h + (count - 1) * row_gap if count else 60
    meta_bottom = _COVER_Y + _COVER_SIZE + 18 + 114  # 470
    left_bottom = meta_bottom + (84 if song_info.get("aliases") else 0)
    win_y1 = max(left_bottom, rows_top + rows_h) + 18
    return row_h, row_gap, rows_top, win_y1, max(500, win_y1 + _FOOTER_H)


def _draw_song_info_card(song_info: dict[str, Any], cache_dir: Path | None, catalog: dict | None) -> _Card:
    game = _song_game(song_info)
    charts = list(song_info.get("charts") or [])
    if game == "iidx":
        charts = list(_iidx_rows(charts))
    aliases = list(song_info.get("aliases") or [])
    row_h, row_gap, rows_top, win_y1, canvas_h = _song_info_layout(song_info)
    compact = row_h == _ROW_H_COMPACT
    card = _Card(_CANVAS_W, canvas_h, _GAMES.get(game, {}).get("bg", "bg_arcade.png"), scale=_SCALE)

    title_text, grad_colors = _GAME_TITLE_BAR[game]
    card.win_window(
        (_WIN_X0, _WIN_Y0, _WIN_X1, win_y1),
        title_text,
        grad_colors,
        title_h=_TITLE_BAR_H,
        body_fill=(255, 255, 255),
        shadow_offset=5,
        title_size=12,
        btn_size=15,
        title_role="pixel",
    )

    sid = song_info.get("id")
    if isinstance(sid, int) or (isinstance(sid, str) and sid.strip().isdigit()):
        id_label = f"ID {sid}"
        id_w = card.text_width(id_label, 12, bold=True, role="pixel")
        id_x = (_WIN_X1 - 2) - (15 * 3 + 12) - id_w - 10
        card.text(id_x, _WIN_Y0 + 8, id_label, 12, color=(255, 255, 255), bold=True, role="pixel")

    _draw_cover_box(card, game, song_info, cache_dir, catalog)
    grid_bottom = _draw_meta_grid(card, song_info)
    _draw_aliases_box(card, aliases, grid_bottom)

    _draw_header_area(card, game, song_info)
    cols = _draw_column_headers(card, game, _TABLE_Y, song_info) if game in SONG_INFO_EXTRA_GAMES else _draw_column_headers(card, game, _TABLE_Y)

    show_type_badge = game == "maimai" and bool(song_info.get("has_sd") and song_info.get("has_dx"))
    if not charts:
        card.rounded((_RIGHT_X0, rows_top, _RIGHT_X1, rows_top + 60), 12, fill=(248, 246, 255), outline=(210, 204, 232), width=1)
        card.centered_text((_RIGHT_X0, rows_top, _RIGHT_X1, rows_top + 60), "暂无谱面数据", 15, color=_SOFT, bold=True, role="cjk")
    else:
        y = rows_top
        draw_values = _ROW_DRAWERS.get(game)
        for chart in charts:
            _draw_row_shell(card, game, chart["difficulty"], y, row_h)
            _draw_diff_pill(card, game, chart, cols["diff"], y + (row_h - 24) // 2,
                            show_type_badge=show_type_badge)
            if draw_values is None:
                values = chart["cells"] if game == "iidx" else _extra_values(game, chart, song_info)
                for key, value in values.items():
                    if key in cols:
                        col = cols[key]
                        _draw_v_divider(card, col[0], y, row_h)
                        _draw_extra_value(card, col, y, row_h, value or "—", 24 if compact else 27)
            else:
                draw_values(card, chart, cols, y, row_h, compact)
            designer = str(chart.get("note_designer") or "").strip() if draw_values else ""
            if designer:
                card.text(_RIGHT_X1 - 14, y + row_h - 9, f"DESIGNER  {designer}", 11,
                          color=_SOFT, width=_DESIGNER_MAX_W, role="cjk", align_right=True, center_y=True)
            y += row_h + row_gap

    footer = "Generated by 奶汐 × OTOGE STATS  //  Y2K ACID.OS"
    card.centered_text((_WIN_X0, canvas_h - _FOOTER_H + 4, _WIN_X1, canvas_h - 6), footer, 12, color=_SOFT, role="tech")

    return card


def render_song_info_composite(
    cards: Sequence[dict[str, Any]],
    out_dir: Path,
    cache_dir: Path | None = None,
    catalog: dict | None = None,
) -> Path:
    """Stack song cards in input order and save just one PNG, without intermediate files."""
    if not cards:
        raise ValueError("at least one song card is required")
    if len(cards) == 1:
        return render_song_info_card(cards[0], out_dir, cache_dir, catalog)

    card_width = _CANVAS_W * _SCALE
    heights = [_song_info_layout(info)[-1] * _SCALE for info in cards]
    total_height = sum(heights) + 2 * _COMPOSITE_PADDING + (len(cards) - 1) * _COMPOSITE_GAP
    scale = min(1.0, _COMPOSITE_MAX_HEIGHT / total_height)
    width = round((card_width + 2 * _COMPOSITE_PADDING) * scale)
    height = round(total_height * scale)
    scaled_card_width = round(card_width * scale)
    x = (width - scaled_card_width) // 2

    with Image.new("RGB", (width, height)) as canvas:
        draw = ImageDraw.Draw(canvas)
        for y in range(height):
            shade = _lerp_color((235, 247, 255), (247, 229, 253), y / (height - 1))
            draw.line((0, y, width - 1, y), fill=shade)
        offset = _COMPOSITE_PADDING
        for info, card_height in zip(cards, heights):
            top = round(offset * scale)
            bottom = round((offset + card_height) * scale)
            draw.rectangle((x - 1, top - 1, x + scaled_card_width, bottom), outline=(191, 176, 225))
            with _draw_song_info_card(info, cache_dir, catalog).image as card_image:
                with card_image.convert("RGB") as rgb:
                    if scale < 1.0:
                        with rgb.resize((scaled_card_width, bottom - top), Image.Resampling.LANCZOS) as resized:
                            canvas.paste(resized, (x, top))
                    else:
                        canvas.paste(rgb, (x, top))
            offset += card_height + _COMPOSITE_GAP
        return _save_png(canvas, out_dir, "song_info_composite")
