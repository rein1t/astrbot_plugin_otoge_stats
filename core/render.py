# -*- coding: utf-8 -*-
"""高清 B50/B30 分析长图与暖纸手账风 Markdown 锐评卡片渲染模块（纯 Pillow，零外部依赖）。"""

from __future__ import annotations

import math
import random
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

_PLUGIN_DIR = Path(__file__).resolve().parent.parent

# ── 暖纸单卡模式规范（card_data=None 时向下兼容） ──────────────────────
_PAPER_BG = (245, 242, 231)
_PAPER_GRID = (238, 233, 220)
_PAPER_EDGE = (217, 211, 197)
_PAPER_INNER_EDGE = (233, 227, 211)
_INK = (43, 43, 43)
_INK_TITLE = (35, 35, 35)
_INK_SOFT = (95, 90, 80)
_INK_FAINT = (139, 133, 119)
_ACCENT = (47, 93, 140)
_NOTE = (165, 55, 43)
_LINE = (207, 200, 182)
_QUOTE_BG = (238, 234, 221)
_CODE_BG = (234, 229, 214)

_CARD_WIDTH = 900
_CARD_PAD = 44
_MAX_HEIGHT = 4800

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
_RISO_NOTE = (217, 43, 107)         # #D92B6B 荧光粉/朱红粗体标红
_RISO_BORDER = (214, 206, 190)      # 暖纸边框

_THEMES: dict[str, dict[str, tuple[int, int, int]]] = {
    "green": {
        "pill": _RISO_BLUE,
        "pill_text": (255, 255, 255),
        "bg": (232, 241, 246),
        "border": (152, 198, 226),
        "accent": (0, 96, 158),
        "tag_bg": (216, 234, 245),
        "bar": _RISO_BLUE,
    },
    "pink": {
        "pill": _RISO_PINK,
        "pill_text": (255, 255, 255),
        "bg": (250, 234, 242),
        "border": (238, 176, 210),
        "accent": (196, 36, 126),
        "tag_bg": (248, 218, 234),
        "bar": _RISO_PINK,
    },
    "yellow": {
        "pill": _RISO_YELLOW,
        "pill_text": _RISO_INK,
        "bg": (250, 242, 222),
        "border": (232, 202, 130),
        "accent": (154, 98, 0),
        "tag_bg": (248, 232, 186),
        "bar": _RISO_YELLOW,
    },
    "orange": {
        "pill": _RISO_ORANGE,
        "pill_text": (255, 255, 255),
        "bg": (250, 238, 226),
        "border": (235, 184, 144),
        "accent": (182, 82, 16),
        "tag_bg": (248, 222, 198),
        "bar": _RISO_ORANGE,
    },
}

_MD_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_MD_NOTE_RE = re.compile(r"==(.+?)==|<r>(.+?)</r>")
_MD_INLINE_RE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|==.+?==|<r>.+?</r>)")
_MD_OL_RE = re.compile(r"^(\d+)\.\s+(.*)$")

_FONT_CANDIDATES_REG = [
    str(_PLUGIN_DIR / "assets" / "fonts" / "NotoSansSC-Regular.otf"),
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

_FONT_CANDIDATES_BOLD = [
    str(_PLUGIN_DIR / "assets" / "fonts" / "NotoSansSC-Bold.otf"),
    str(_PLUGIN_DIR.parent / "astrbot_plugin_memewiki" / "assets" / "fonts" / "NotoSansSC-Bold.otf"),
    str(_PLUGIN_DIR.parent / "memewiki" / "assets" / "fonts" / "NotoSansSC-Bold.otf"),
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Bold.otf",
    "C:/Windows/Fonts/msyhbd.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]


@lru_cache(maxsize=32)
def _load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def _get_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (_FONT_CANDIDATES_BOLD + _FONT_CANDIDATES_REG) if bold else _FONT_CANDIDATES_REG
    for path in candidates:
        if not Path(path).exists():
            continue
        try:
            return _load_font(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _is_bold_face(font: object) -> bool:
    name = Path(str(getattr(font, "path", "") or "")).name.lower()
    return (
        "bold" in name
        or "heavy" in name
        or "black" in name
        or name.endswith(("bd.ttc", "bd.ttf", "bd.otf"))
    )


def _draw_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int],
    bold: bool = False,
) -> None:
    if bold and not _is_bold_face(font):
        try:
            draw.text(xy, text, font=font, fill=fill, stroke_width=1, stroke_fill=fill)
            return
        except TypeError:
            pass
    draw.text(xy, text, font=font, fill=fill)


def _draw_centered_text_in_box(
    draw: ImageDraw.ImageDraw,
    box: tuple[float, float, float, float],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int],
    bold: bool = False,
) -> None:
    """使用 textbbox 扣除 bbox[0]/bbox[1] 偏移量，在矩形框内精确水平/垂直居中绘制。"""
    x0, y0, x1, y1 = box
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = x0 + (x1 - x0 - tw) / 2.0 - bbox[0]
    ty = y0 + (y1 - y0 - th) / 2.0 - bbox[1]
    _draw_text(draw, (tx, ty), text, font, fill, bold=bold)


def _compact_source_note(src_note: str) -> str:
    """将双源择优长文案缩短为简洁不截断格式，如：数据源: 落雪 (16076 > 水鱼 16050)。"""
    raw = str(src_note or "").strip()
    if not raw:
        return "数据源: 落雪 / 水鱼"
    m = re.match(
        r"^数据源[：:]\s*(落雪|水鱼)（双源择优[：:]\s*落雪\s*([0-9.]+)\s*vs\s*水鱼\s*([0-9.]+)）$",
        raw,
    )
    if m:
        winner, lx_val, df_val = m.group(1), m.group(2), m.group(3)
        if winner == "落雪":
            return f"数据源: 落雪 ({lx_val} > 水鱼 {df_val})"
        return f"数据源: 水鱼 ({df_val} > 落雪 {lx_val})"
    return raw.replace("数据源：", "数据源: ").replace("（", " (").replace("）", ")")


def _clean_review_title(title: str, norm_game: str, nickname: str = "") -> str:
    """规范化底部锐评标题，默认标题干净且不包含玩家昵称/ID。"""
    default_title = "中二节奏 B30+N20 锐评" if norm_game == "chunithm" else "舞萌 DX B50 锐评"
    cleaned = str(title or "").strip()
    if not cleaned:
        return default_title
    nick = str(nickname or "").strip()
    if nick and nick != "未知玩家" and nick in cleaned:
        cleaned = cleaned.replace(nick, "")
        cleaned = re.sub(r"\s*[·•\-—|/｜:]+\s*", " ", cleaned).strip(" ·•-—|/｜:的")
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned or default_title


def _text_width(font: ImageFont.FreeTypeFont | ImageFont.ImageFont, text: str) -> float:
    if hasattr(font, "getlength"):
        return float(font.getlength(text))
    bbox = font.getbbox(text)
    return float(bbox[2] - bbox[0])


def _line_height(font: ImageFont.FreeTypeFont | ImageFont.ImageFont, scale: float = 1.5) -> int:
    return int(getattr(font, "size", 16) * scale)


def _truncate_text(text: str, font: ImageFont.FreeTypeFont | ImageFont.ImageFont, max_w: float) -> str:
    s = str(text or "")
    if _text_width(font, s) <= max_w:
        return s
    ell = "…"
    ell_w = _text_width(font, ell)
    buf = ""
    for ch in s:
        if _text_width(font, buf + ch) + ell_w > max_w:
            break
        buf += ch
    return (buf + ell) if buf else ell


def _paper_image(w: int, h: int) -> Image.Image:
    img = Image.new("RGB", (w, h), _PAPER_BG)
    draw = ImageDraw.Draw(img)
    for x in range(0, w, 28):
        draw.line([(x, 0), (x, h)], fill=_PAPER_GRID)
    for y in range(0, h, 28):
        draw.line([(0, y), (w, y)], fill=_PAPER_GRID)
    draw.rectangle([0, 0, w - 1, h - 1], outline=_PAPER_EDGE, width=3)
    draw.rectangle([7, 7, w - 8, h - 8], outline=_PAPER_INNER_EDGE, width=1)
    return img


def _paper_decor(draw: ImageDraw.ImageDraw, w: int) -> None:
    draw.rectangle([w // 2 - 48, 0, w // 2 + 48, 9], fill=(228, 216, 166))
    for x in (24, w - 24):
        draw.ellipse([x - 7, 8, x + 7, 22], fill=(32, 74, 112))
        draw.ellipse([x - 3, 11, x + 1, 15], fill=(126, 167, 205))


def _dashed_line(
    draw: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    fill: tuple[int, int, int] = _LINE,
    width: int = 2,
    dash: int = 9,
    gap: int = 7,
) -> None:
    x = x0
    while x < x1:
        draw.line([(x, y0), (min(x + dash, x1), y0)], fill=fill, width=width)
        x += dash + gap


def _inline_runs(text: str) -> list[tuple[str, str]]:
    """解析行内 **粗体**、`代码`、==重点== 与 <r>重点</r> 为 [(片段, style)]。"""
    s = str(text or "")
    if not s:
        return []
    runs: list[tuple[str, str]] = []
    pos = 0
    for m in _MD_INLINE_RE.finditer(s):
        if m.start() > pos:
            runs.append((s[pos:m.start()], "plain"))
        tok = m.group(0)
        if tok.startswith("**") and tok.endswith("**"):
            runs.append((tok[2:-2], "bold"))
        elif tok.startswith("`") and tok.endswith("`"):
            runs.append((tok[1:-1], "code"))
        elif tok.startswith("==") and tok.endswith("=="):
            runs.append((tok[2:-2], "note"))
        elif tok.startswith("<r>") and tok.endswith("</r>"):
            runs.append((tok[3:-4], "note"))
        pos = m.end()
    if pos < len(s):
        runs.append((s[pos:], "plain"))
    return [(t, k) for t, k in runs if t]


def _wrap_runs(
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> list[list[tuple[str, str]]]:
    """按像素宽度折行并保留行内样式。"""
    lines: list[list[tuple[str, str]]] = []
    cur: list[tuple[str, str]] = []
    cur_w = 0.0
    for seg, style in _inline_runs(text):
        buf = ""
        for ch in seg:
            w = _text_width(font, ch)
            if cur_w + w > max_width and (cur or buf):
                if buf:
                    cur.append((buf, style))
                    buf = ""
                lines.append(cur)
                cur, cur_w = [], 0.0
            buf += ch
            cur_w += w
        if buf:
            cur.append((buf, style))
    if cur:
        lines.append(cur)
    return lines or [[]]


def _parse_markdown(markdown_body: str) -> list[tuple[str, str]]:
    """将 Markdown 拆解为块列表: (kind, content)。"""
    blocks: list[tuple[str, str]] = []
    for raw in str(markdown_body or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if re.fullmatch(r"[-*_]{3,}", line):
            blocks.append(("hr", ""))
            continue
        if line.startswith("### "):
            blocks.append(("h3", line[4:].strip()))
        elif line.startswith("## "):
            blocks.append(("h2", line[3:].strip()))
        elif line.startswith("# "):
            blocks.append(("h1", line[2:].strip()))
        elif line.startswith("> "):
            blocks.append(("quote", line[2:].strip()))
        elif line.startswith(">"):
            blocks.append(("quote", line[1:].strip()))
        elif line.startswith(("- ", "* ")):
            blocks.append(("li", "• " + line[2:].strip()))
        else:
            ol = _MD_OL_RE.match(line)
            if ol:
                blocks.append(("li", f"{ol.group(1)}. {ol.group(2).strip()}"))
            else:
                blocks.append(("p", line))
    return blocks


def _game_badge(game: str) -> str:
    g = str(game or "maimai").strip().lower()
    if g in ("chunithm", "chu", "chuni", "中二", "中二节奏"):
        return "CHUNITHM"
    return "maimai DX"


def _layout_markdown_blocks(
    markdown_body: str,
    inner_w: int,
    start_y: int,
    max_y: int,
    font_h1: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    font_h2: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    font_h3: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    font_body: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> tuple[list[dict[str, Any]], int, bool]:
    layout: list[dict[str, Any]] = []
    y_cursor = start_y
    truncated = False
    for kind, content in _parse_markdown(markdown_body):
        if kind == "hr":
            blk_h = 20
            if y_cursor + blk_h > max_y:
                truncated = True
                break
            layout.append({"kind": "hr", "y": y_cursor})
            y_cursor += blk_h
            continue

        if kind in ("h1", "h2", "h3"):
            font = font_h1 if kind == "h1" else (font_h2 if kind == "h2" else font_h3)
            gap_top = 16 if kind == "h1" else 12
            clean = _MD_NOTE_RE.sub(
                lambda m: m.group(1) or m.group(2) or "",
                _MD_BOLD_RE.sub(r"\1", content),
            ).replace("`", "")
            wrapped = _wrap_runs(clean, font, inner_w)
            lh = _line_height(font, 1.4)
            blk_h = gap_top + lh * len(wrapped) + 4
            if y_cursor + blk_h > max_y:
                truncated = True
                break
            layout.append(
                {
                    "kind": kind,
                    "lines": wrapped,
                    "font": font,
                    "y": y_cursor + gap_top,
                    "lh": lh,
                }
            )
            y_cursor += blk_h
        elif kind == "quote":
            wrapped = _wrap_runs(content, font_body, inner_w - 28)
            lh = _line_height(font_body, 1.45)
            blk_h = 8 + lh * len(wrapped) + 16
            if y_cursor + blk_h > max_y:
                truncated = True
                break
            layout.append(
                {
                    "kind": "quote",
                    "lines": wrapped,
                    "font": font_body,
                    "y": y_cursor + 8,
                    "lh": lh,
                    "box_h": lh * len(wrapped) + 10,
                }
            )
            y_cursor += blk_h
        elif kind == "li":
            wrapped = _wrap_runs(content, font_body, inner_w - 12)
            lh = _line_height(font_body, 1.45)
            blk_h = 4 + lh * len(wrapped) + 4
            if y_cursor + blk_h > max_y:
                truncated = True
                break
            layout.append(
                {
                    "kind": "li",
                    "lines": wrapped,
                    "font": font_body,
                    "y": y_cursor + 4,
                    "lh": lh,
                }
            )
            y_cursor += blk_h
        else:
            wrapped = _wrap_runs(content, font_body, inner_w)
            lh = _line_height(font_body, 1.45)
            blk_h = 6 + lh * len(wrapped) + 6
            if y_cursor + blk_h > max_y:
                truncated = True
                break
            layout.append(
                {
                    "kind": "p",
                    "lines": wrapped,
                    "font": font_body,
                    "y": y_cursor + 6,
                    "lh": lh,
                }
            )
            y_cursor += blk_h
    return layout, y_cursor, truncated


def _draw_markdown_blocks(
    draw: ImageDraw.ImageDraw,
    layout: list[dict[str, Any]],
    x_left: int,
    x_right: int,
    font_body: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    font_body_bold: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    accent_color: tuple[int, int, int] = _ACCENT,
    note_color: tuple[int, int, int] = _NOTE,
) -> None:
    for item in layout:
        kind = item["kind"]
        if kind == "hr":
            _dashed_line(draw, x_left, item["y"] + 10, x_right, item["y"] + 10)
            continue

        if kind in ("h1", "h2", "h3"):
            y = item["y"]
            lh = item["lh"]
            font = item["font"]
            color = accent_color if kind in ("h1", "h2") else _INK_TITLE
            for line_runs in item["lines"]:
                x = float(x_left)
                for seg, _ in line_runs:
                    _draw_text(draw, (x, y), seg, font, color, bold=True)
                    x += _text_width(font, seg)
                y += lh
            continue

        if kind == "quote":
            y = item["y"]
            lh = item["lh"]
            box_h = item["box_h"]
            draw.rectangle([x_left, y - 4, x_right, y - 4 + box_h], fill=_QUOTE_BG)
            draw.rectangle([x_left, y - 4, x_left + 5, y - 4 + box_h], fill=accent_color)
            cur_y = y + 2
            for line_runs in item["lines"]:
                x = float(x_left + 18)
                for seg, style in line_runs:
                    is_bold = style in ("bold", "note")
                    f_use = font_body_bold if is_bold else font_body
                    color = accent_color if style == "code" else (note_color if style == "note" else _INK_SOFT)
                    _draw_text(draw, (x, cur_y), seg, f_use, color, bold=is_bold)
                    x += _text_width(f_use, seg)
                cur_y += lh
            continue

        y = item["y"]
        lh = item["lh"]
        x_start = float(x_left + 10) if kind == "li" else float(x_left)
        for line_runs in item["lines"]:
            x = x_start
            for seg, style in line_runs:
                is_bold = style in ("bold", "note")
                f_use = font_body_bold if is_bold else font_body
                seg_w = _text_width(f_use, seg)
                if style == "code":
                    draw.rounded_rectangle(
                        [x - 2, y + 1, x + seg_w + 2, y + lh - 4],
                        radius=4,
                        fill=_CODE_BG,
                    )
                    _draw_text(draw, (x, y), seg, f_use, accent_color, bold=False)
                elif style == "note":
                    _draw_text(draw, (x, y), seg, f_use, note_color, bold=True)
                else:
                    _draw_text(draw, (x, y), seg, f_use, _INK, bold=is_bold)
                x += seg_w
            y += lh


def _render_legacy_card(
    title: str,
    markdown_body: str,
    game: str,
    out_dir: str | Path | None,
) -> Path:
    """暖纸手账风单卡模式（无 card_data 时兼容保留）。"""
    w = _CARD_WIDTH
    pad = _CARD_PAD
    inner = w - pad * 2

    font_title = _get_font(38, bold=True)
    font_h1 = _get_font(28, bold=True)
    font_h2 = _get_font(25, bold=True)
    font_h3 = _get_font(23, bold=True)
    font_body = _get_font(22, bold=False)
    font_body_bold = _get_font(22, bold=True)
    font_small = _get_font(18, bold=False)

    badge = _game_badge(game)
    norm_game = "chunithm" if badge == "CHUNITHM" else "maimai"
    title_text = _clean_review_title(title, norm_game)
    title_lines = _wrap_runs(title_text, font_title, inner - 140)
    title_lh = _line_height(font_title, 1.35)
    y_after_header = pad + 12 + title_lh * len(title_lines) + 18

    layout, y_cursor, truncated = _layout_markdown_blocks(
        markdown_body,
        inner,
        y_after_header,
        _MAX_HEIGHT - 90,
        font_h1,
        font_h2,
        font_h3,
        font_body,
    )

    footer_h = _line_height(font_small, 1.4) + 34
    total_h = min(_MAX_HEIGHT, max(240, y_cursor + footer_h + pad // 2))

    img = _paper_image(w, total_h)
    draw = ImageDraw.Draw(img)
    _paper_decor(draw, w)

    y = pad + 12
    badge_w = int(_text_width(font_small, badge)) + 22
    bx1 = w - pad
    bx0 = bx1 - badge_w
    badge_box = (bx0, y + 4, bx1, y + 36)
    draw.rounded_rectangle(badge_box, radius=6, fill=_ACCENT)
    _draw_centered_text_in_box(draw, badge_box, badge, font_small, (248, 246, 240), bold=True)
    for line_runs in title_lines:
        x = float(pad)
        for seg, _ in line_runs:
            _draw_text(draw, (x, y), seg, font_title, _INK_TITLE, bold=True)
            x += _text_width(font_title, seg)
        y += title_lh
    _dashed_line(draw, pad, y + 6, w - pad, y + 6)

    _draw_markdown_blocks(draw, layout, pad, w - pad, font_body, font_body_bold)

    footer_y = total_h - pad - _line_height(font_small, 1.2)
    _dashed_line(draw, pad, footer_y - 12, w - pad, footer_y - 12)
    footer_txt = f"Chumai Stats · {badge} 锐评卡片"
    if truncated:
        footer_txt += " · （内容过长已截断）"
    _draw_text(draw, (pad, footer_y), footer_txt, font_small, _INK_FAINT)

    target_dir = Path(out_dir) if out_dir else (_PLUGIN_DIR / "tmp_cards")
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / f"chumai_review_{time.time_ns()}.png"
    img.save(out_path, format="PNG")
    return out_path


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
    jacket_map: dict[int, Path] | None,
    theme: dict[str, tuple[int, int, int]],
    font_placeholder: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> None:
    jpath: Path | None = None
    if jacket_map:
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


def _render_full_analysis_card(
    title: str,
    markdown_body: str,
    game: str,
    out_dir: str | Path | None,
    card_data: dict[str, Any],
    summary: str,
    jacket_map: dict[int, Path] | None,
) -> Path:
    """渲染 1080px 高清双列曲绘 + 奶汐锐评长图。"""
    w = _FULL_WIDTH
    pad = _FULL_PAD
    inner = w - pad * 2  # 1008

    f_nick = _get_font(26, bold=True)
    f_rating = _get_font(24, bold=True)
    f_sub = _get_font(16, bold=False)
    f_sub_bold = _get_font(16, bold=True)
    f_stat_val = _get_font(17, bold=True)
    f_sec_pill = _get_font(19, bold=True)
    f_song_title = _get_font(19, bold=True)
    f_song_score = _get_font(24, bold=True)
    f_song_meta = _get_font(15, bold=False)
    f_song_badge = _get_font(14, bold=True)
    f_tag = _get_font(13, bold=True)
    f_reason = _get_font(15, bold=False)
    f_placeholder = _get_font(32, bold=True)

    f_rev_pill = _get_font(22, bold=True)
    f_h1 = _get_font(26, bold=True)
    f_h2 = _get_font(23, bold=True)
    f_h3 = _get_font(21, bold=True)
    f_body = _get_font(20, bold=False)
    f_body_bold = _get_font(20, bold=True)
    f_sum_text = _get_font(19, bold=True)
    f_footer = _get_font(16, bold=False)

    norm_game = "chunithm" if _game_badge(game) == "CHUNITHM" else "maimai"
    badge = _game_badge(norm_game)
    header = card_data.get("header") or {}
    stats = card_data.get("stats") or []
    sections = [s for s in (card_data.get("sections") or []) if s.get("items")]

    # 1. 顶部 2 栏等高卡片（左卡 520 + 间距 14 + 右卡 474 = 1008）
    top_y = pad
    top_h = 192

    # 2. 计算双列曲目卡片区高度
    col_gap = 14
    col_w = (inner - col_gap) // 2  # 497
    y_cursor = top_y + top_h + 22

    sec_layouts: list[dict[str, Any]] = []
    for sec in sections:
        items = sec.get("items") or []
        theme_name = str(sec.get("theme") or "green")
        theme = _THEMES.get(theme_name, _THEMES["green"])

        sec_header_y = y_cursor
        y_cursor += 42

        rows: list[list[dict[str, Any]]] = []
        for idx in range(0, len(items), 2):
            pair = items[idx : idx + 2]
            row_cards: list[dict[str, Any]] = []
            row_h = 136
            for it in pair:
                reason = str(it.get("reason") or "").strip()
                r_lines = _wrap_runs(reason, f_reason, col_w - 32)[:2] if reason else []
                card_h = 136 + (16 + len(r_lines) * _line_height(f_reason, 1.3) if r_lines else 0)
                row_h = max(row_h, card_h)
                row_cards.append({"item": it, "reason_lines": r_lines})
            for rc in row_cards:
                rc["h"] = row_h
                rc["y"] = y_cursor
            rows.append(row_cards)
            y_cursor += row_h + 12
        y_cursor += 10
        sec_layouts.append(
            {
                "title": str(sec.get("title") or ""),
                "count": len(items),
                "theme": theme,
                "header_y": sec_header_y,
                "rows": rows,
            }
        )

    # 3. 底部奶汐锐评长卡高度预估
    rev_card_y = y_cursor + 4
    rev_inner_pad = 26
    rev_box_w = inner - rev_inner_pad * 2  # 956
    md_inner_w = rev_box_w - 40  # 正文框内左右各 20px

    summary_clean = str(summary or "").strip()
    sum_lines = _wrap_runs(summary_clean, f_sum_text, rev_box_w - 96) if summary_clean else []
    sum_lh = _line_height(f_sum_text, 1.4)
    sum_box_h = (len(sum_lines) * sum_lh + 28) if sum_lines else 0

    footer_reserve = 56
    bottom_reserve = (sum_box_h + 24 if sum_box_h else 0) + footer_reserve + pad
    md_start_y = rev_card_y + 72 + 18
    md_max_y = _FULL_MAX_HEIGHT - bottom_reserve

    md_layout, md_end_y, truncated = _layout_markdown_blocks(
        markdown_body,
        md_inner_w,
        md_start_y,
        md_max_y,
        f_h1,
        f_h2,
        f_h3,
        f_body,
    )
    body_box_top = rev_card_y + 72
    body_box_h = max(90, (md_end_y - body_box_top) + 18)
    sum_box_top = body_box_top + body_box_h + 16
    rev_card_h = (sum_box_top + sum_box_h + 22 - rev_card_y) if sum_box_h else (body_box_top + body_box_h + 22 - rev_card_y)

    total_h = min(_FULL_MAX_HEIGHT, max(480, rev_card_y + rev_card_h + footer_reserve))

    # ── 开始绘制（模板 3：28 risograph 孔版印刷 Zine 风） ─────────────────
    img = _draw_risograph_bg(w, total_h)
    draw = ImageDraw.Draw(img)

    # 1. 顶部 2 栏等高米白卡片（左卡 497 + 间距 14 + 右卡 497 = 1008，与下方双列中缝对齐）
    w_left = col_w
    w_right = col_w
    gap_top = col_gap
    x_left = pad
    x_right = x_left + w_left + gap_top

    for cx, cw in ((x_left, w_left), (x_right, w_right)):
        draw.rounded_rectangle(
            [cx, top_y, cx + cw, top_y + top_h],
            radius=16,
            fill=_RISO_CARD_PAPER,
            outline=_RISO_BORDER,
            width=2,
        )

    # 左卡：专色游戏徽章 + 玩家名 + 错位重影巨型 Rating & 专色徽章 + 旧/新曲拆解 + 数据源
    lx = x_left + 18
    ly = top_y + 15
    g_pill_w = int(_text_width(f_tag, badge)) + 20
    g_pill_box = (lx, ly, lx + g_pill_w, ly + 24)
    g_pill_color = _RISO_PINK if norm_game == "chunithm" else _RISO_BLUE
    draw.rounded_rectangle(g_pill_box, radius=12, fill=g_pill_color)
    _draw_centered_text_in_box(draw, g_pill_box, badge, f_tag, (255, 255, 255), bold=True)

    raw_nick = str(header.get("nickname") or "未知玩家")
    nick = _truncate_text(raw_nick, f_nick, w_left - 36)
    _draw_riso_offset_text(draw, (lx, ly + 29), nick, f_nick, _RISO_INK, (210, 224, 238), offset=2, bold=True)

    r_str = str(header.get("rating_str") or "0")
    r_band = str(header.get("rating_band") or "")
    f_giant_rating = _get_font(30, bold=True)
    _draw_riso_offset_text(
        draw,
        (lx, ly + 64),
        r_str,
        f_giant_rating,
        _RISO_BLUE,
        _RISO_PINK,
        offset=2,
        bold=True,
    )
    r_num_w = int(_text_width(f_giant_rating, r_str))
    r_badge_txt = r_band if r_band else "RATING"
    rb_w = int(_text_width(f_tag, r_badge_txt)) + 18
    r_pill_box = (lx + r_num_w + 12, ly + 70, min(x_left + w_left - 14, lx + r_num_w + 12 + rb_w), ly + 96)
    if r_pill_box[2] - r_pill_box[0] >= 44:
        draw.rounded_rectangle(r_pill_box, radius=10, fill=_RISO_YELLOW)
        _draw_centered_text_in_box(draw, r_pill_box, _truncate_text(r_badge_txt, f_tag, r_pill_box[2] - r_pill_box[0] - 10), f_tag, _RISO_INK, bold=True)

    old_new = _truncate_text(str(header.get("old_new_str") or ""), f_sub_bold, w_left - 36)
    _draw_text(draw, (lx, ly + 114), old_new, f_sub_bold, _RISO_INK, bold=True)

    src_note = _compact_source_note(str(header.get("source_note") or ""))
    src_trunc = _truncate_text(src_note, f_sub, w_left - 36)
    _draw_text(draw, (lx, ly + 142), src_trunc, f_sub, _RISO_INK_SOFT)

    # 右卡：数据概览
    rx = x_right + 18
    ry = top_y + 16
    _draw_text(draw, (rx, ry), "数据概览", f_sub_bold, _RISO_BLUE, bold=True)
    row_y = ry + 30
    for lbl, val in stats[:5]:
        _draw_text(draw, (rx, row_y), str(lbl), f_sub, _RISO_INK_SOFT)
        val_s = str(val)
        vw = _text_width(f_stat_val, val_s)
        _draw_text(draw, (x_right + w_right - 18 - vw, row_y - 1), val_s, f_stat_val, _RISO_INK, bold=True)
        row_y += 28

    # 2. 双列精选曲目卡片区（纸白挖空分区胶囊 + 专色左条 + 半透明专色卡片底）
    for sec in sec_layouts:
        theme = sec["theme"]
        hy = sec["header_y"]
        pill_txt = f"{sec['title']}  ({sec['count']})"
        pw = int(_text_width(f_sec_pill, pill_txt)) + 28
        sec_pill_box = (pad, hy, pad + pw, hy + 32)
        draw.rounded_rectangle(
            sec_pill_box,
            radius=16,
            fill=_RISO_CARD_PAPER,
            outline=theme["pill"],
            width=2,
        )
        _draw_centered_text_in_box(draw, sec_pill_box, pill_txt, f_sec_pill, theme["accent"], bold=True)

        for row in sec["rows"]:
            for c_idx, rc in enumerate(row):
                cx = pad + c_idx * (col_w + col_gap)
                cy = rc["y"]
                ch = rc["h"]
                it = rc["item"]
                card_theme = _diff_theme(str(it.get("diff_label") or it.get("diff") or ""))

                draw.rounded_rectangle(
                    [cx, cy, cx + col_w, cy + ch],
                    radius=14,
                    fill=card_theme["bg"],
                    outline=card_theme["border"],
                    width=2,
                )
                # 专色左条
                draw.rounded_rectangle(
                    [cx, cy, cx + 6, cy + ch],
                    radius=3,
                    fill=card_theme["bar"],
                )

                _paste_jacket(img, draw, cx + 16, cy + 16, 96, it, jacket_map, card_theme, f_placeholder)

                tx = cx + 126
                tw = col_w - 126 - 14
                s_title = _truncate_text(str(it.get("title") or "未知曲目"), f_song_title, tw)
                _draw_text(draw, (tx, cy + 12), s_title, f_song_title, _RISO_INK, bold=True)

                # 分数 + 专色 Rank 胶囊
                sc_str = str(it.get("score_str") or "")
                _draw_text(draw, (tx, cy + 38), sc_str, f_song_score, card_theme["accent"], bold=True)
                rk_badge = str(it.get("badge") or "")
                if rk_badge:
                    bw = int(_text_width(f_song_badge, rk_badge)) + 14
                    bx = cx + col_w - 14 - bw
                    rk_box = (bx, cy + 41, bx + bw, cy + 65)
                    draw.rounded_rectangle(rk_box, radius=8, fill=card_theme["pill"])
                    _draw_centered_text_in_box(
                        draw,
                        rk_box,
                        rk_badge,
                        f_song_badge,
                        card_theme.get("pill_text", (255, 255, 255)),
                        bold=True,
                    )

                # 难度 + RA
                meta_str = f"{it.get('diff_label', '')}  ·  {it.get('ra_str', '')}"
                _draw_text(draw, (tx, cy + 72), _truncate_text(meta_str, f_song_meta, tw), f_song_meta, _RISO_INK, bold=True)

                # 全服对比
                sub_info = _truncate_text(str(it.get("sub_info") or ""), f_song_meta, tw)
                _draw_text(draw, (tx, cy + 93), sub_info, f_song_meta, _RISO_INK_SOFT)

                # 小标签胶囊
                tag_x = tx
                tag_y = cy + 114
                for tg in (it.get("tags") or [])[:4]:
                    tg_s = str(tg)
                    tg_w = int(_text_width(f_tag, tg_s)) + 12
                    if tag_x + tg_w > cx + col_w - 12:
                        break
                    tg_box = (tag_x, tag_y, tag_x + tg_w, tag_y + 20)
                    draw.rounded_rectangle(tg_box, radius=6, fill=card_theme["tag_bg"])
                    _draw_centered_text_in_box(draw, tg_box, tg_s, f_tag, card_theme["accent"], bold=True)
                    tag_x += tg_w + 6

                # 推分理由
                r_lines = rc["reason_lines"]
                if r_lines:
                    ry_line = cy + 142
                    draw.line([(cx + 16, ry_line - 4), (cx + col_w - 14, ry_line - 4)], fill=card_theme["border"], width=1)
                    for r_runs in r_lines:
                        rx_cur = float(cx + 16)
                        for seg, _ in r_runs:
                            _draw_text(draw, (rx_cur, ry_line), seg, f_reason, card_theme["accent"])
                            rx_cur += _text_width(f_reason, seg)
                        ry_line += _line_height(f_reason, 1.3)

    # 3. 底部锐评长卡
    draw.rounded_rectangle(
        [pad, rev_card_y, w - pad, rev_card_y + rev_card_h],
        radius=18,
        fill=_RISO_CARD_PAPER,
        outline=_RISO_BORDER,
        width=2,
    )

    rev_title = _clean_review_title(title, norm_game, raw_nick)
    rp_txt_w = _text_width(f_rev_pill, rev_title)
    rp_pill_w = min(inner - 40, math.ceil(rp_txt_w) + 40)
    rev_title_draw = (
        _truncate_text(rev_title, f_rev_pill, rp_pill_w - 32)
        if rp_txt_w > rp_pill_w - 32
        else rev_title
    )
    rev_pill_box = (pad + rev_inner_pad, rev_card_y + 18, pad + rev_inner_pad + rp_pill_w, rev_card_y + 56)
    rev_pill_color = _RISO_PINK if norm_game == "chunithm" else _RISO_BLUE
    draw.rounded_rectangle(
        rev_pill_box,
        radius=18,
        fill=rev_pill_color,
    )
    _draw_centered_text_in_box(
        draw,
        rev_pill_box,
        rev_title_draw,
        f_rev_pill,
        (255, 255, 255),
        bold=True,
    )

    # 暖米白「正文」框（==词== / <r>词</r> 用荧光粉/朱红 #D92B6B 粗体标红）
    bx0 = pad + rev_inner_pad
    bx1 = w - pad - rev_inner_pad
    draw.rounded_rectangle(
        [bx0, body_box_top, bx1, body_box_top + body_box_h],
        radius=14,
        fill=(252, 248, 238),
        outline=_RISO_BORDER,
        width=2,
    )
    _draw_markdown_blocks(
        draw,
        md_layout,
        bx0 + 20,
        bx1 - 20,
        f_body,
        f_body_bold,
        accent_color=_RISO_BLUE,
        note_color=_RISO_NOTE,
    )

    # 淡青蓝「总结」框
    if sum_lines:
        draw.rounded_rectangle(
            [bx0, sum_box_top, bx1, sum_box_top + sum_box_h],
            radius=14,
            fill=(232, 243, 250),
            outline=(168, 204, 228),
            width=2,
        )
        sum_pill_box = (bx0 + 16, sum_box_top + 13, bx0 + 70, sum_box_top + 39)
        draw.rounded_rectangle(sum_pill_box, radius=8, fill=_RISO_BLUE)
        _draw_centered_text_in_box(draw, sum_pill_box, "总结", f_sub_bold, (255, 255, 255), bold=True)
        sy = sum_box_top + 13
        for s_runs in sum_lines:
            sx = float(bx0 + 82)
            for seg, _ in s_runs:
                _draw_text(draw, (sx, sy), seg, f_sum_text, _RISO_INK, bold=True)
                sx += _text_width(f_sum_text, seg)
            sy += sum_lh

    # 底部 Footer
    footer_txt = "Generated by 奶汐 × chumai_stats · Risograph Zine"
    if truncated:
        footer_txt += " · （锐评正文过长已截断）"
    fw = _text_width(f_footer, footer_txt)
    _draw_text(draw, ((w - fw) / 2, total_h - 36), footer_txt, f_footer, _RISO_INK_SOFT)

    target_dir = Path(out_dir) if out_dir else (_PLUGIN_DIR / "tmp_cards")
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / f"chumai_analysis_{time.time_ns()}.png"
    img.save(out_path, format="PNG")
    return out_path


def render_review_card(
    title: str,
    markdown_body: str,
    game: str = "maimai",
    out_dir: str | Path | None = None,
    card_data: dict[str, Any] | None = None,
    summary: str = "",
    jacket_map: dict[int, Path] | None = None,
) -> Path:
    """渲染 B50/B30 分析长图（有 card_data 时）或暖纸手账风单卡（card_data 为 None 时）。"""
    if card_data is None:
        return _render_legacy_card(title=title, markdown_body=markdown_body, game=game, out_dir=out_dir)
    return _render_full_analysis_card(
        title=title,
        markdown_body=markdown_body,
        game=game,
        out_dir=out_dir,
        card_data=card_data,
        summary=summary,
        jacket_map=jacket_map,
    )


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


def render_chuni_rank_card(
    rank_data: dict[str, Any],
    out_dir: str | Path | None = None,
    jacket_map: dict[int, Path] | None = None,
) -> Path:
    """复用模板 3（Risograph Zine 风）渲染中二日服鸟率/鸟加率排行榜长图。"""
    w = _FULL_WIDTH
    pad = _FULL_PAD
    inner = w - pad * 2  # 1008

    f_title_big = _get_font(28, bold=True)
    f_sub = _get_font(16, bold=False)
    f_sub_bold = _get_font(16, bold=True)
    f_stat_val = _get_font(17, bold=True)
    f_song_title = _get_font(18, bold=True)
    f_song_score = _get_font(22, bold=True)
    f_song_meta = _get_font(15, bold=False)
    f_song_badge = _get_font(14, bold=True)
    f_tag = _get_font(13, bold=True)
    f_placeholder = _get_font(32, bold=True)
    f_footer = _get_font(16, bold=False)

    const_label = str(rank_data.get("constant_label") or "-")
    metric = str(rank_data.get("metric") or "sss_plus")
    metric_label = str(rank_data.get("metric_label") or ("鸟加率" if metric == "sss_plus" else "鸟率"))
    other_label = "鸟率" if metric == "sss_plus" else "鸟加率"
    order = str(rank_data.get("order") or "desc")
    order_label = str(rank_data.get("order_label") or ("从高到低 · 雅迪向" if order == "desc" else "从低到高 · 诈称向"))
    diff_filter = str(rank_data.get("difficulty") or "")
    total_count = int(rank_data.get("total_count") or 0)
    shown_count = int(rank_data.get("shown_count") or 0)
    top_rate = rank_data.get("top_rate")
    median_rate = rank_data.get("median_rate")
    items = list(rank_data.get("items") or [])

    # 1. 顶部 2 栏等高卡片（左卡 520 + 间距 14 + 右卡 474 = 1008）
    top_y = pad
    top_h = 204
    col_gap = 14
    col_w = (inner - col_gap) // 2  # 497
    card_h = 144
    row_gap = 12

    cards_start_y = top_y + top_h + 22
    if items:
        num_rows = (len(items) + 1) // 2
        cards_total_h = num_rows * card_h + (num_rows - 1) * row_gap
    else:
        cards_total_h = 120

    footer_reserve = 56
    total_h = min(_FULL_MAX_HEIGHT, max(440, cards_start_y + cards_total_h + footer_reserve))

    img = _draw_risograph_bg(w, total_h)
    draw = ImageDraw.Draw(img)

    w_left = col_w
    w_right = col_w
    x_left = pad
    x_right = x_left + w_left + col_gap

    for cx, cw in ((x_left, w_left), (x_right, w_right)):
        draw.rounded_rectangle(
            [cx, top_y, cx + cw, top_y + top_h],
            radius=16,
            fill=_RISO_CARD_PAPER,
            outline=_RISO_BORDER,
            width=2,
        )

    # 左卡：CHUNITHM JP 徽章 + 错位重影大标题 + 排序胶囊 + 数据源
    lx = x_left + 20
    ly = top_y + 18
    badge_txt = "CHUNITHM JP"
    g_pill_w = math.ceil(_text_width(f_tag, badge_txt)) + 22
    g_pill_box = (lx, ly, lx + g_pill_w, ly + 24)
    draw.rounded_rectangle(g_pill_box, radius=12, fill=_RISO_PINK)
    _draw_centered_text_in_box(draw, g_pill_box, badge_txt, f_tag, (255, 255, 255), bold=True)

    main_title = _truncate_text(f"{const_label} {metric_label}排行榜", f_title_big, w_left - 40)
    _draw_riso_offset_text(
        draw,
        (lx, ly + 36),
        main_title,
        f_title_big,
        _RISO_INK,
        (210, 224, 238),
        offset=2,
        bold=True,
    )

    order_pill_color = _RISO_BLUE if order == "desc" else _RISO_PINK
    op_w = math.ceil(_text_width(f_sub_bold, order_label)) + 26
    op_box = (lx, ly + 86, min(x_left + w_left - 20, lx + op_w), ly + 116)
    draw.rounded_rectangle(op_box, radius=12, fill=order_pill_color)
    _draw_centered_text_in_box(draw, op_box, order_label, f_sub_bold, (255, 255, 255), bold=True)

    if diff_filter:
        df_txt = f"仅 {diff_filter}"
        df_w = math.ceil(_text_width(f_tag, df_txt)) + 20
        df_x0 = op_box[2] + 10
        if df_x0 + df_w <= x_left + w_left - 18:
            df_box = (df_x0, ly + 89, df_x0 + df_w, ly + 113)
            draw.rounded_rectangle(df_box, radius=10, fill=_RISO_YELLOW)
            _draw_centered_text_in_box(draw, df_box, df_txt, f_tag, _RISO_INK, bold=True)

    src_line = _truncate_text("chunirec 日服统计 · 每日 05:00 JST 更新", f_sub, w_left - 40)
    _draw_text(draw, (lx, ly + 138), src_line, f_sub, _RISO_INK_SOFT)

    # 右卡：榜单概览
    rx = x_right + 20
    ry = top_y + 16
    _draw_text(draw, (rx, ry), "榜单概览", f_sub_bold, _RISO_BLUE, bold=True)

    range_val = f"{const_label} ({diff_filter})" if diff_filter else const_label
    top_val = f"{float(top_rate):.2f}%" if top_rate is not None else "-"
    med_val = f"{float(median_rate):.2f}%" if median_rate is not None else "-"
    order_short = "从高到低 (雅迪向)" if order == "desc" else "从低到高 (诈称向)"
    overview_rows = [
        ("定数范围", range_val),
        ("区间谱面数", f"{total_count} 谱"),
        ("展示条数", f"Top {shown_count}"),
        (f"榜首{metric_label}", top_val),
        ("区间中位数", med_val),
        ("排序方式", order_short),
    ]
    row_y = ry + 28
    for lbl, val in overview_rows:
        _draw_text(draw, (rx, row_y), lbl, f_sub, _RISO_INK_SOFT)
        val_s = str(val)
        vw = _text_width(f_stat_val, val_s)
        _draw_text(draw, (x_right + w_right - 20 - vw, row_y - 1), val_s, f_stat_val, _RISO_INK, bold=True)
        row_y += 25

    # 2. 双列排名卡片
    if not items:
        draw.rounded_rectangle(
            [pad, cards_start_y, w - pad, cards_start_y + cards_total_h],
            radius=16,
            fill=_RISO_CARD_PAPER,
            outline=_RISO_BORDER,
            width=2,
        )
        empty_msg = "该定数区间暂无符合条件的 chunirec 日服统计数据"
        _draw_centered_text_in_box(
            draw,
            (pad, cards_start_y, w - pad, cards_start_y + cards_total_h),
            empty_msg,
            f_song_title,
            _RISO_INK_SOFT,
            bold=True,
        )
    else:
        for idx, it in enumerate(items):
            r_idx = idx // 2
            c_idx = idx % 2
            cx = pad + c_idx * (col_w + col_gap)
            cy = cards_start_y + r_idx * (card_h + row_gap)
            diff_s = str(it.get("diff") or "MAS")
            card_theme = _diff_theme(diff_s)

            draw.rounded_rectangle(
                [cx, cy, cx + col_w, cy + card_h],
                radius=14,
                fill=card_theme["bg"],
                outline=card_theme["border"],
                width=2,
            )
            draw.rounded_rectangle(
                [cx, cy, cx + 6, cy + card_h],
                radius=3,
                fill=card_theme["bar"],
            )

            _paste_jacket(img, draw, cx + 16, cy + 24, 96, it, jacket_map, card_theme, f_placeholder)

            # 左上角排名徽章
            rank_num = int(it.get("rank") or (idx + 1))
            rk_txt = f"#{rank_num}"
            rk_w = max(34, math.ceil(_text_width(f_song_badge, rk_txt)) + 14)
            rk_box = (cx + 12, cy + 14, cx + 12 + rk_w, cy + 36)
            rk_bg, rk_fg = _rank_badge_colors(rank_num)
            draw.rounded_rectangle(rk_box, radius=8, fill=rk_bg, outline=_RISO_CARD_PAPER, width=2)
            _draw_centered_text_in_box(draw, rk_box, rk_txt, f_song_badge, rk_fg, bold=True)

            tx = cx + 126
            tw = col_w - 126 - 14

            # 右上难度+定数胶囊 + 曲名
            ds_val = it.get("ds")
            ds_pill_txt = f"{diff_s} {float(ds_val):.1f}" if ds_val is not None else diff_s
            dp_w = math.ceil(_text_width(f_song_badge, ds_pill_txt)) + 16
            dp_x0 = cx + col_w - 14 - dp_w
            dp_box = (dp_x0, cy + 13, dp_x0 + dp_w, cy + 37)
            draw.rounded_rectangle(dp_box, radius=8, fill=card_theme["pill"])
            _draw_centered_text_in_box(draw, dp_box, ds_pill_txt, f_song_badge, card_theme["pill_text"], bold=True)

            title_max_w = max(80, dp_x0 - tx - 8)
            s_title = _truncate_text(str(it.get("title") or "未知曲目"), f_song_title, title_max_w)
            _draw_text(draw, (tx, cy + 13), s_title, f_song_title, _RISO_INK, bold=True)

            # 大号主指标 + 副指标
            p_rate = it.get("sss_plus_rate") if metric == "sss_plus" else it.get("sss_rate")
            s_rate = it.get("sss_rate") if metric == "sss_plus" else it.get("sss_plus_rate")
            p_str = f"{metric_label} {float(p_rate):.2f}%" if p_rate is not None else f"{metric_label} -"
            _draw_text(draw, (tx, cy + 44), p_str, f_song_score, card_theme["accent"], bold=True)
            if s_rate is not None:
                s_str = f"{other_label} {float(s_rate):.2f}%"
                pw_used = _text_width(f_song_score, p_str)
                sw_val = _text_width(f_song_meta, s_str)
                if tx + pw_used + 10 + sw_val <= cx + col_w - 14:
                    _draw_text(draw, (cx + col_w - 14 - sw_val, cy + 50), s_str, f_song_meta, _RISO_INK_SOFT)

            # 曲目详细信息行：曲师 / BPM / 物量 / 游玩人数
            meta_parts: list[str] = []
            if it.get("artist"):
                meta_parts.append(str(it["artist"]))
            if it.get("bpm"):
                meta_parts.append(f"BPM {it['bpm']}")
            if it.get("combo"):
                meta_parts.append(f"{it['combo']}物量")
            if it.get("players"):
                meta_parts.append(f"{it['players']}人")
            meta_line = _truncate_text(" · ".join(meta_parts), f_song_meta, tw)
            _draw_text(draw, (tx, cy + 80), meta_line, f_song_meta, _RISO_INK_SOFT)

            # 底部小标签：AJ / FC / 雅迪或诈称
            tags: list[str] = []
            if it.get("aj_rate") is not None:
                tags.append(f"AJ {float(it['aj_rate']):.1f}%")
            if it.get("fc_rate") is not None:
                tags.append(f"FC {float(it['fc_rate']):.1f}%")
            verdict = str(it.get("verdict") or "").strip()
            if verdict in ("雅迪", "诈称"):
                tags.append(verdict)

            tag_x = tx
            tag_y = cy + 108
            for tg in tags:
                tg_w = math.ceil(_text_width(f_tag, tg)) + 14
                if tag_x + tg_w > cx + col_w - 12:
                    break
                tg_box = (tag_x, tag_y, tag_x + tg_w, tag_y + 22)
                if tg == "雅迪":
                    t_bg, t_fg = _RISO_BLUE, (255, 255, 255)
                elif tg == "诈称":
                    t_bg, t_fg = _RISO_PINK, (255, 255, 255)
                else:
                    t_bg, t_fg = card_theme["tag_bg"], card_theme["accent"]
                draw.rounded_rectangle(tg_box, radius=6, fill=t_bg)
                _draw_centered_text_in_box(draw, tg_box, tg, f_tag, t_fg, bold=True)
                tag_x += tg_w + 6

    # 3. 底部 Footer
    footer_txt = "Generated by 奶汐 × chumai_stats · Risograph Zine"
    fw = _text_width(f_footer, footer_txt)
    _draw_text(draw, ((w - fw) / 2, total_h - 36), footer_txt, f_footer, _RISO_INK_SOFT)

    target_dir = Path(out_dir) if out_dir else (_PLUGIN_DIR / "tmp_cards")
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / f"chuni_rank_{time.time_ns()}.png"
    img.save(out_path, format="PNG")
    return out_path
