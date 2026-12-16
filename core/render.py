# -*- coding: utf-8 -*-
"""中二日服鸟率/鸟加率排行榜长图及通用卡片渲染底座模块（纯 Pillow，零外部依赖）。
"""

from __future__ import annotations

import math
import random
import re
import struct
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

_PLUGIN_DIR = Path(__file__).resolve().parent.parent

# ── 模板 3（28 risograph 孔版印刷 Zine 风）色彩规范（1080px，上限 5400px） ──
_FULL_WIDTH = 1080
_FULL_PAD = 36
_FULL_MAX_HEIGHT = 5400

_RISO_PAPER = (244, 238, 226)       # #F4EEE2 温润米白纸底
_RISO_CARD_PAPER = (251, 248, 241)  # 米白内卡底
_RISO_BLUE = (0, 120, 191)          # #0078BF 青蓝专色
_RISO_PINK = (255, 72, 176)         # #FF48B0 荧光粉专色
_RISO_YELLOW = (255, 181, 17)       # #FFB511 向日葵黄专色
_RISO_ORANGE = (232, 122, 36)       # #E87A24 暖橙专色
_RISO_INK = (24, 41, 74)            # #18294A 深墨蓝主文字
_RISO_INK_SOFT = (74, 90, 120)      # 次要墨蓝文字
_RISO_BORDER = (214, 206, 190)      # 暖纸边框

_FONTS_DIR = _PLUGIN_DIR / "assets" / "fonts"

_CJK_CANDIDATES_REG = [
    str(_FONTS_DIR / "LXGWNeoXiHeiPlus.ttf"),
    str(_FONTS_DIR / "LXGWNeoXiHei.ttf"),
    str(_FONTS_DIR / "fusion-pixel-12px-proportional-zh_hans.ttf"),
    str(_FONTS_DIR / "NotoSansSC-Regular.otf"),
    str(_PLUGIN_DIR.parent / "astrbot_plugin_memewiki" / "assets" / "fonts" / "NotoSansSC-Regular.otf"),
    str(_PLUGIN_DIR.parent / "memewiki" / "assets" / "fonts" / "NotoSansSC-Regular.otf"),
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
]

_CJK_CANDIDATES_BOLD = [
    str(_FONTS_DIR / "LXGWNeoXiHeiPlus.ttf"),
    str(_FONTS_DIR / "LXGWNeoXiHei.ttf"),
    str(_FONTS_DIR / "fusion-pixel-12px-proportional-zh_hans.ttf"),
    str(_FONTS_DIR / "NotoSansSC-Bold.otf"),
    str(_PLUGIN_DIR.parent / "astrbot_plugin_memewiki" / "assets" / "fonts" / "NotoSansSC-Bold.otf"),
    str(_PLUGIN_DIR.parent / "memewiki" / "assets" / "fonts" / "NotoSansSC-Bold.otf"),
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Bold.otf",
    "C:/Windows/Fonts/msyhbd.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]

_ROLE_CANDIDATES: dict[tuple[str, bool], list[tuple[str, int | None]]] = {
    ("display", True): [
        (str(_FONTS_DIR / "Oxanium-Bold.ttf"), None),
        (str(_FONTS_DIR / "Oxanium[wght].ttf"), 700),
        (str(_FONTS_DIR / "Inter-Bold.ttf"), None),
    ],
    ("display", False): [
        (str(_FONTS_DIR / "Oxanium-SemiBold.ttf"), None),
        (str(_FONTS_DIR / "Oxanium[wght].ttf"), 600),
        (str(_FONTS_DIR / "Inter-SemiBold.ttf"), None),
    ],
    ("pixel", True): [
        (str(_FONTS_DIR / "Silkscreen-Bold.ttf"), None),
        (str(_FONTS_DIR / "Silkscreen-Regular.ttf"), None),
        (str(_FONTS_DIR / "Inter-Bold.ttf"), None),
    ],
    ("pixel", False): [
        (str(_FONTS_DIR / "Silkscreen-Regular.ttf"), None),
        (str(_FONTS_DIR / "Silkscreen-Bold.ttf"), None),
        (str(_FONTS_DIR / "Inter-SemiBold.ttf"), None),
    ],
    ("tech", True): [
        (str(_FONTS_DIR / "Inter-Bold.ttf"), None),
        (str(_FONTS_DIR / "Inter-SemiBold.ttf"), None),
        (str(_FONTS_DIR / "Oxanium-Bold.ttf"), None),
    ],
    ("tech", False): [
        (str(_FONTS_DIR / "Inter-SemiBold.ttf"), None),
        (str(_FONTS_DIR / "Inter-Bold.ttf"), None),
        (str(_FONTS_DIR / "Oxanium-SemiBold.ttf"), None),
    ],
}

_FONT_CANDIDATES_REG = _CJK_CANDIDATES_REG
_FONT_CANDIDATES_BOLD = _CJK_CANDIDATES_BOLD


@lru_cache(maxsize=64)
def _load_font(path: str, size: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(path, size)
    if weight is not None:
        if not hasattr(font, "set_variation_by_axes"):
            raise RuntimeError("Font variation axes not supported")
        font.set_variation_by_axes([weight])
    return font


def _get_font(
    size: int,
    bold: bool = False,
    role: str = "cjk",
    *,
    cjk_override: str | None = None,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if role != "cjk":
        for path, weight in _ROLE_CANDIDATES.get((role, bold), ()):
            if Path(path).exists():
                try:
                    return _load_font(path, size, weight)
                except Exception:
                    continue
    candidates = (_FONT_CANDIDATES_BOLD + _FONT_CANDIDATES_REG) if bold else _FONT_CANDIDATES_REG
    if cjk_override:
        candidates = [cjk_override, *candidates]
    for path in candidates:
        if not Path(path).exists():
            continue
        try:
            return _load_font(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


_MAX_CMAP_CODEPOINTS = 200000
_MAX_CMAP_GROUP_SPAN = 65536


@lru_cache(maxsize=32)
def _parse_ttf_cmap(path: str, index: int = 0) -> frozenset[int] | None:
    """纯 Python 解析 TTF/TTC 的 cmap 表，带长度/范围边界防护并精确跳过 glyph 0。"""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    data_len = len(data)
    if data_len < 12:
        return None
    sfnt_off = 0
    if data[:4] == b"ttcf":
        if data_len < 16:
            return None
        num_fonts = struct.unpack_from(">I", data, 8)[0]
        if num_fonts == 0 or not (0 <= index < num_fonts) or 12 + (index + 1) * 4 > data_len:
            return None
        sfnt_off = struct.unpack_from(">I", data, 12 + index * 4)[0]
    if sfnt_off + 12 > data_len:
        return None
    num_tables = struct.unpack_from(">H", data, sfnt_off + 4)[0]
    if sfnt_off + 12 + num_tables * 16 > data_len:
        return None
    cmap_off = None
    cmap_len = 0
    for i in range(num_tables):
        rec_off = sfnt_off + 12 + i * 16
        if data[rec_off : rec_off + 4] == b"cmap":
            cmap_off = struct.unpack_from(">I", data, rec_off + 8)[0]
            cmap_len = struct.unpack_from(">I", data, rec_off + 12)[0]
            break
    if cmap_off is None or cmap_len < 4 or cmap_off + 4 > data_len:
        return None
    cmap_end = min(data_len, cmap_off + cmap_len)
    if cmap_off + 4 > cmap_end:
        return None
    n_sub = struct.unpack_from(">H", data, cmap_off + 2)[0]
    if cmap_off + 4 + n_sub * 8 > cmap_end:
        return None
    cps: set[int] = set()
    for i in range(n_sub):
        if len(cps) >= _MAX_CMAP_CODEPOINTS:
            break
        sub_rec = cmap_off + 4 + i * 8
        _, _, rel_off = struct.unpack_from(">HHI", data, sub_rec)
        off = cmap_off + rel_off
        if off + 4 > cmap_end:
            continue
        fmt = struct.unpack_from(">H", data, off)[0]
        if fmt == 12 and off + 16 <= cmap_end:
            sub_len = struct.unpack_from(">I", data, off + 4)[0]
            if sub_len < 16:
                continue
            sub_end = min(cmap_end, off + sub_len)
            n_groups = struct.unpack_from(">I", data, off + 12)[0]
            max_groups = (sub_end - (off + 16)) // 12
            for g in range(min(n_groups, max_groups)):
                if len(cps) >= _MAX_CMAP_CODEPOINTS:
                    break
                g_off = off + 16 + g * 12
                start_c, end_c, start_gid = struct.unpack_from(">III", data, g_off)
                end_c = min(end_c, 0x10FFFF)
                if start_c > end_c:
                    continue
                span = min(end_c - start_c + 1, _MAX_CMAP_GROUP_SPAN)
                for offset in range(span):
                    if len(cps) >= _MAX_CMAP_CODEPOINTS:
                        break
                    if start_gid + offset != 0:
                        cps.add(start_c + offset)
        elif fmt == 4 and off + 14 <= cmap_end:
            sub_len = struct.unpack_from(">H", data, off + 2)[0]
            if sub_len < 14:
                continue
            sub_end = min(cmap_end, off + sub_len)
            seg_count = struct.unpack_from(">H", data, off + 6)[0] // 2
            end_off = off + 14
            start_off = end_off + seg_count * 2 + 2
            delta_off = start_off + seg_count * 2
            range_off = delta_off + seg_count * 2
            if range_off + seg_count * 2 > sub_end or seg_count == 0:
                continue
            end_codes = struct.unpack_from(f">{seg_count}H", data, end_off)
            start_codes = struct.unpack_from(f">{seg_count}H", data, start_off)
            id_deltas = struct.unpack_from(f">{seg_count}h", data, delta_off)
            id_ranges = struct.unpack_from(f">{seg_count}H", data, range_off)
            for idx_seg, (s, e, delta, roff) in enumerate(zip(start_codes, end_codes, id_deltas, id_ranges)):
                if len(cps) >= _MAX_CMAP_CODEPOINTS:
                    break
                if s == 0xFFFF or s > e:
                    continue
                e = min(e, 0xFFFE)
                if roff == 0:
                    for c in range(s, e + 1):
                        if len(cps) >= _MAX_CMAP_CODEPOINTS:
                            break
                        if ((c + delta) & 0xFFFF) != 0:
                            cps.add(c)
                else:
                    base_gid_off = range_off + idx_seg * 2 + roff
                    for c in range(s, e + 1):
                        if len(cps) >= _MAX_CMAP_CODEPOINTS:
                            break
                        gid_off = base_gid_off + (c - s) * 2
                        if gid_off + 2 > sub_end:
                            break
                        raw_gid = struct.unpack_from(">H", data, gid_off)[0]
                        if raw_gid != 0 and ((raw_gid + delta) & 0xFFFF) != 0:
                            cps.add(c)
    return frozenset(cps) if cps else None


def _font_codepoints(font: object) -> frozenset[int] | None:
    path = getattr(font, "path", None)
    if not path:
        return None
    index = int(getattr(font, "index", 0) or 0)
    return _parse_ttf_cmap(str(path), index)


def _split_font_runs(
    text: str,
    primary_font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fallback_font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
    *,
    ascii_font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
) -> list[tuple[str, ImageFont.FreeTypeFont | ImageFont.ImageFont]]:
    if not text:
        return []
    use_fallback = fallback_font is not None and fallback_font is not primary_font
    use_ascii = ascii_font is not None and ascii_font is not primary_font
    if not use_fallback and not use_ascii:
        return [(text, primary_font)]
    cps = _font_codepoints(primary_font) if use_fallback else None
    if use_fallback and cps is None and not use_ascii:
        return [(text, primary_font)]
    runs: list[tuple[str, ImageFont.FreeTypeFont | ImageFont.ImageFont]] = []
    buf: list[str] = []
    cur_font = primary_font
    for ch in text:
        code = ord(ch)
        if use_ascii and 0x0020 <= code <= 0x007E:
            target = ascii_font
        elif cps is not None:
            target = primary_font if code in cps else fallback_font
        else:
            target = primary_font
        if buf and target is not cur_font:
            runs.append(("".join(buf), cur_font))
            buf.clear()
        cur_font = target
        buf.append(ch)
    if buf:
        runs.append(("".join(buf), cur_font))
    return runs


def _is_bold_face(font: object) -> bool:
    name = Path(str(getattr(font, "path", "") or "")).name.lower()
    if (
        "bold" in name
        or "heavy" in name
        or "black" in name
        or name.endswith(("bd.ttc", "bd.ttf", "bd.otf"))
    ):
        return True
    return False


def _draw_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int],
    bold: bool = False,
) -> None:
    font_size = getattr(font, "size", 0)
    if bold and not _is_bold_face(font) and font_size >= 24:
        try:
            draw.text(xy, text, font=font, fill=fill, stroke_width=1, stroke_fill=fill)
            return
        except TypeError:
            pass
    draw.text(xy, text, font=font, fill=fill)


def _text_width(
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    text: str,
    fallback_font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
    *,
    ascii_font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
) -> float:
    if (fallback_font is not None and fallback_font is not font) or (ascii_font is not None and ascii_font is not font):
        return sum(_text_width(rf, rt) for rt, rf in _split_font_runs(text, font, fallback_font, ascii_font=ascii_font))
    if hasattr(font, "getlength"):
        return float(font.getlength(text))
    bbox = font.getbbox(text)
    return float(bbox[2] - bbox[0])


def _draw_mixed_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    primary_font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int],
    bold: bool = False,
    fallback_font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
    *,
    ascii_font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
) -> None:
    runs = _split_font_runs(text, primary_font, fallback_font, ascii_font=ascii_font)
    if not runs:
        return
    if len(runs) == 1:
        run_text, run_font = runs[0]
        ry = xy[1]
        if run_font is not primary_font:
            try:
                primary_ascent, _ = primary_font.getmetrics()
                run_ascent, _ = run_font.getmetrics()
                ry = xy[1] + (primary_ascent - run_ascent)
            except Exception:
                pass
        _draw_text(draw, (xy[0], ry), run_text, run_font, fill, bold=bold)
        return
    x, y = xy
    try:
        primary_ascent, _ = primary_font.getmetrics()
    except Exception:
        primary_ascent = None
    cx = x
    for run_text, run_font in runs:
        ry = y
        if primary_ascent is not None and run_font is not primary_font:
            try:
                run_ascent, _ = run_font.getmetrics()
                ry = y + (primary_ascent - run_ascent)
            except Exception:
                pass
        _draw_text(draw, (cx, ry), run_text, run_font, fill, bold=bold)
        cx += _text_width(run_font, run_text)


def _draw_centered_text_in_box(
    draw: ImageDraw.ImageDraw,
    box: tuple[float, float, float, float],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int],
    bold: bool = False,
    fallback_font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
) -> None:
    """使用 textbbox 扣除 bbox[0]/bbox[1] 偏移量，在矩形框内精确水平/垂直居中绘制。"""
    x0, y0, x1, y1 = box
    runs = _split_font_runs(text, font, fallback_font)
    if len(runs) <= 1:
        use_font = runs[0][1] if runs else font
        bbox = draw.textbbox((0, 0), text, font=use_font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        tx = x0 + (x1 - x0 - tw) / 2.0 - bbox[0]
        ty = y0 + (y1 - y0 - th) / 2.0 - bbox[1]
        _draw_text(draw, (tx, ty), text, use_font, fill, bold=bold)
        return
    tw = sum(_text_width(rf, rt) for rt, rf in runs)
    bbox = draw.textbbox((0, 0), text, font=font)
    th = bbox[3] - bbox[1]
    tx = x0 + (x1 - x0 - tw) / 2.0
    ty = y0 + (y1 - y0 - th) / 2.0 - bbox[1]
    _draw_mixed_text(draw, (tx, ty), text, font, fill, bold=bold, fallback_font=fallback_font)


def _truncate_text(
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_w: float,
    fallback_font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
    *,
    ascii_font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
) -> str:
    s = str(text or "")
    if _text_width(font, s, fallback_font, ascii_font=ascii_font) <= max_w:
        return s
    ell = "…"
    ell_w = _text_width(font, ell, fallback_font, ascii_font=ascii_font)
    buf = ""
    for ch in s:
        if _text_width(font, buf + ch, fallback_font, ascii_font=ascii_font) + ell_w > max_w:
            break
        buf += ch
    return (buf + ell) if buf else ell


def _draw_risograph_bg(w: int, h: int) -> Image.Image:
    """生成模板 3（28 risograph 孔版印刷 Zine 风）温润米白纸底 + 细微颗粒感 + 角落半调网点。"""
    tile_sz = 128
    rng = random.Random(28)
    tile = Image.new("RGB", (tile_sz, tile_sz), _RISO_PAPER)
    tpx = tile.load()
    base_r, base_g, base_b = _RISO_PAPER
    for ty in range(tile_sz):
        for tx in range(tile_sz):
            delta = rng.randint(-4, 4)
            tpx[tx, ty] = (
                max(0, min(255, base_r + delta)),
                max(0, min(255, base_g + delta)),
                max(0, min(255, base_b + delta - (1 if delta > 0 else 0))),
            )

    img = Image.new("RGB", (w, h), _RISO_PAPER)
    for py in range(0, h, tile_sz):
        for px in range(0, w, tile_sz):
            img.paste(tile, (px, py))

    draw = ImageDraw.Draw(img)
    # 角落半调网点（Halftone dots）装饰：左上青蓝、右上荧光粉、左下向日葵黄、右下青蓝
    halftone_blue = (196, 218, 232)
    halftone_pink = (246, 206, 224)
    halftone_yellow = (245, 226, 178)

    def _draw_halftone_corner(cx0: int, cy0: int, dx_dir: int, dy_dir: int, color: tuple[int, int, int]) -> None:
        step = 14
        for row in range(8):
            for col in range(8 - row):
                radius = max(1.2, 4.0 - (row + col) * 0.38)
                px = cx0 + dx_dir * (col * step + (step // 2 if row % 2 else 0))
                py = cy0 + dy_dir * (row * step)
                if 0 <= px < w and 0 <= py < h:
                    draw.ellipse([px - radius, py - radius, px + radius, py + radius], fill=color)

    _draw_halftone_corner(14, 14, 1, 1, halftone_blue)
    _draw_halftone_corner(w - 14, 14, -1, 1, halftone_pink)
    _draw_halftone_corner(14, h - 14, 1, -1, halftone_yellow)
    _draw_halftone_corner(w - 14, h - 14, -1, -1, halftone_blue)
    return img


def _draw_riso_offset_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    primary: tuple[int, int, int],
    ghost: tuple[int, int, int],
    offset: int = 2,
    bold: bool = True,
) -> None:
    """绘制 Riso 双色轻微错位重影文字（经典孔版印刷错版质感）。"""
    x, y = xy
    _draw_text(draw, (x + offset, y + offset), text, font, ghost, bold=bold)
    _draw_text(draw, (x, y), text, font, primary, bold=bold)


def _rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return mask


def _paste_jacket(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    size: int,
    item: dict[str, Any],
    jacket_map: dict[int | str, Path] | None,
    theme: dict[str, tuple[int, int, int]],
    font_placeholder: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> None:
    jpath: Path | None = None
    if jacket_map:
        cover = jacket_map.get(item.get("image_name"))
        if cover and Path(cover).is_file():
            jpath = Path(cover)
    if jacket_map and jpath is None:
        for key in (item.get("song_id"), item.get("raw_song_id")):
            if key is not None:
                try:
                    cand = jacket_map.get(int(key))
                except (TypeError, ValueError):
                    cand = None
                if cand and Path(cand).is_file():
                    jpath = Path(cand)
                    break

    if jpath is not None:
        try:
            with Image.open(jpath) as src:
                thumb = src.convert("RGB").resize((size, size), Image.Resampling.LANCZOS)
            canvas.paste(thumb, (x, y), _rounded_mask(size, 12))
            draw.rounded_rectangle([x, y, x + size, y + size], radius=12, outline=theme["border"], width=2)
            return
        except Exception:
            pass

    # 优雅占位图
    draw.rounded_rectangle(
        [x, y, x + size, y + size],
        radius=12,
        fill=theme["tag_bg"],
        outline=theme["border"],
        width=2,
    )
    title = str(item.get("title") or "♪").strip()
    ch = title[0].upper() if title else "♪"
    cw = _text_width(font_placeholder, ch)
    _draw_text(draw, (x + (size - cw) / 2, y + size * 0.28), ch, font_placeholder, theme["accent"], bold=True)
def _rank_badge_colors(rank: int) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    if rank == 1:
        return _RISO_YELLOW, _RISO_INK
    if rank == 2:
        return _RISO_BLUE, (255, 255, 255)
    if rank == 3:
        return _RISO_ORANGE, (255, 255, 255)
    return _RISO_INK, (255, 255, 255)


_DIFF_THEMES: dict[str, dict[str, tuple[int, int, int]]] = {
    "REM": {
        "pill": (240, 236, 248),
        "pill_text": (98, 66, 146),
        "bg": (252, 252, 255),
        "border": (198, 192, 214),
        "accent": (92, 62, 138),
        "tag_bg": (238, 235, 246),
        "bar": (188, 178, 210),
    },
    "ULT": {
        "pill": (82, 86, 98),
        "pill_text": (255, 255, 255),
        "bg": (235, 236, 240),
        "border": (176, 180, 190),
        "accent": (52, 56, 68),
        "tag_bg": (218, 220, 226),
        "bar": (82, 86, 98),
    },
    "MAS": {
        "pill": (142, 68, 173),
        "pill_text": (255, 255, 255),
        "bg": (241, 234, 248),
        "border": (196, 168, 224),
        "accent": (112, 44, 146),
        "tag_bg": (229, 214, 244),
        "bar": (142, 68, 173),
    },
    "EXP": {
        "pill": (214, 64, 78),
        "pill_text": (255, 255, 255),
        "bg": (250, 235, 236),
        "border": (232, 174, 180),
        "accent": (176, 38, 52),
        "tag_bg": (246, 216, 220),
        "bar": (214, 64, 78),
    },
    "ADV": {
        "pill": (232, 168, 24),
        "pill_text": _RISO_INK,
        "bg": (252, 246, 226),
        "border": (230, 202, 126),
        "accent": (156, 102, 6),
        "tag_bg": (248, 234, 186),
        "bar": (232, 168, 24),
    },
    "BAS": {
        "pill": (46, 160, 96),
        "pill_text": (255, 255, 255),
        "bg": (232, 245, 236),
        "border": (156, 208, 174),
        "accent": (28, 118, 68),
        "tag_bg": (212, 236, 220),
        "bar": (46, 160, 96),
    },
}
_CHUNI_DIFF_THEMES = _DIFF_THEMES

_DIFF_PATTERNS: tuple[tuple[str, tuple[str, ...], re.Pattern[str]], ...] = (
    ("REM", ("re:master", "remaster"), re.compile(r"(?:^|[^a-z])rem(?:[^a-z]|$)")),
    ("ULT", ("ultima",), re.compile(r"(?:^|[^a-z])ult(?:[^a-z]|$)")),
    ("MAS", ("master",), re.compile(r"(?:^|[^a-z])mas(?:[^a-z]|$)")),
    ("EXP", ("expert",), re.compile(r"(?:^|[^a-z])exp(?:[^a-z]|$)")),
    ("ADV", ("advanced",), re.compile(r"(?:^|[^a-z])adv(?:[^a-z]|$)")),
    ("BAS", ("basic",), re.compile(r"(?:^|[^a-z])bas(?:[^a-z]|$)")),
)


def _diff_theme(diff_text: str) -> dict[str, tuple[int, int, int]]:
    """根据难度名称或简称（支持带定数后缀）返回对应的 6 色底板主题。"""
    s = str(diff_text or "").strip().lower()
    if s:
        for key, substrings, pat in _DIFF_PATTERNS:
            if any(sub in s for sub in substrings) or pat.search(s):
                return _DIFF_THEMES[key]
    return _DIFF_THEMES["MAS"]


_chuni_diff_theme = _diff_theme


def _chuni_diff_pill_color(diff_short: str) -> tuple[int, int, int]:
    return _diff_theme(diff_short)["pill"]


# Phase 1 & 2 Y2K Retro OS public entry points; the board skin lives in its own module.
from .board_render import (  # noqa: E402
    render_chuni_b30_card as render_chuni_b30_card,
    render_chuni_rank_card as render_chuni_rank_card,
    render_help_card as render_help_card,
    render_maimai_b50_card as render_maimai_b50_card,
    render_ongeki_b110_card as render_ongeki_b110_card,
)
from .song_info_render import (  # noqa: E402
    render_song_info_card as render_song_info_card,
    render_song_info_composite as render_song_info_composite,
)
