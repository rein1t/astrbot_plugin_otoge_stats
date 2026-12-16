"""Phase 2 Y2K Retro OS (Win95 + Acid Dreamcore) 成绩榜、排行榜与帮助卡渲染器。"""
from __future__ import annotations

from pathlib import Path
from time import time_ns
from uuid import uuid4

from PIL import Image, ImageChops, ImageDraw, ImageOps

from .board_records import rows
from .jackets import resolve_jacket_path
from .rating import floor_int, safe_num

_PLUGIN_DIR = Path(__file__).resolve().parent.parent
_ASSETS_DIR = _PLUGIN_DIR / "assets"

_WIDTH, _PAD, _GAP, _COLS = 1560, 26, 14, 5
_CARD_W = (_WIDTH - 2 * _PAD - (_COLS - 1) * _GAP) // _COLS  # 290
_TITLE_H = 24
_CARD_H = 148
_CHU_CARD_H = 166
_COVER = 94
_HEADER_H = 216
_HEADER_SPLIT_X = 860
_SECTION_H = 48
_FOOTER_H = 38

_INK = (27, 23, 48)
_SOFT = (94, 88, 122)
_WIN_BORDER = (74, 66, 104)
_WIN_LIGHT = (255, 255, 255)
_WIN_SHADE = (168, 160, 196)
_WIN_BTN_BG = (224, 220, 238)
_SHADOW_RGBA = (52, 40, 88, 68)

_GAMES = {
    "maimai": {
        "bg": "bg_maimai.jpg",
        "title": "MAIMAI DX",
        "subtitle": "BEST 50 · B35 + B15",
        "short": "MAI",
        "accent": (18, 130, 182),
        "pill": ((78, 148, 255), (218, 92, 232)),
        "banner": ((205, 245, 255, 175), (252, 212, 248, 175)),
    },
    "chunithm": {
        "bg": "bg_chuni.jpg",
        "title": "CHUNITHM",
        "subtitle": "BEST 30 · ALL CHARTS",
        "short": "CHU",
        "accent": (124, 72, 210),
        "pill": ((108, 99, 255), (235, 92, 210)),
        "banner": ((228, 216, 255, 175), (208, 244, 255, 175)),
    },
    "ongeki": {
        "bg": "bg_ongeki.jpg",
        "title": "O.N.G.E.K.I. Re:Fresh",
        "subtitle": "BEST 110 · B50 + N10 + P50",
        "short": "GEKI",
        "accent": (196, 56, 148),
        "pill": ((224, 82, 184), (128, 106, 255)),
        "banner": ((255, 220, 244, 175), (232, 224, 255, 175)),
    },
}

_HEADER_GRAD = ((255, 42, 212), (122, 68, 255))

_DIFF_BARS = {
    "maimai": (
        ("BASIC", (40, 162, 92), (72, 194, 118)),
        ("ADVANCED", (222, 128, 24), (242, 162, 52)),
        ("EXPERT", (214, 52, 84), (238, 86, 116)),
        ("MASTER", (134, 64, 186), (174, 96, 222)),
        ("Re:MASTER", (196, 108, 232), (236, 152, 248)),
    ),
    "chunithm": (
        ("BASIC", (40, 162, 92), (72, 194, 118)),
        ("ADVANCED", (222, 128, 24), (242, 162, 52)),
        ("EXPERT", (214, 52, 84), (238, 86, 116)),
        ("MASTER", (142, 52, 192), (204, 72, 224)),
        ("ULTIMA", (36, 14, 28), (168, 32, 68)),
    ),
    "ongeki": (
        ("BASIC", (40, 162, 92), (72, 194, 118)),
        ("ADVANCED", (222, 128, 24), (242, 162, 52)),
        ("EXPERT", (214, 52, 84), (238, 86, 116)),
        ("MASTER", (132, 56, 184), (186, 86, 224)),
        ("LUNATIC", (34, 14, 42), (148, 36, 108)),
    ),
}

_SOURCE = {"LX": "落雪", "DF": "水鱼", "RIN": "RinNET"}

_RANK_COLORS = {
    "SSS+": (217, 130, 0),
    "SSS": (217, 130, 0),
    "SS+": (142, 58, 230),
    "SS": (142, 58, 230),
    "S+": (42, 110, 210),
    "S": (42, 110, 210),
}

_LAMP_STYLES = {
    "AP+": ((255, 236, 186), (178, 96, 0)),
    "AP": ((255, 240, 200), (178, 96, 0)),
    "AJC": ((255, 232, 182), (178, 96, 0)),
    "AJ": ((248, 226, 255), (138, 42, 196)),
    "AB+": ((255, 232, 182), (178, 96, 0)),
    "AB": ((248, 226, 255), (138, 42, 196)),
    "FC+": ((216, 248, 232), (24, 128, 76)),
    "FC": ((220, 244, 255), (24, 112, 178)),
    "FB": ((255, 226, 242), (178, 42, 118)),
    "FDX+": ((255, 234, 210), (186, 82, 16)),
    "FDX": ((255, 238, 218), (186, 82, 16)),
    "FS+": ((224, 234, 255), (56, 88, 196)),
    "FS": ((230, 238, 255), (56, 88, 196)),
    "SYNC": ((230, 232, 255), (72, 78, 186)),
}

_MAIMAI_MARK_ALIASES = {
    "fc": "FC",
    "fcp": "FC+",
    "fc+": "FC+",
    "ap": "AP",
    "app": "AP+",
    "ap+": "AP+",
    "fs": "FS",
    "fsp": "FS+",
    "fs+": "FS+",
    "fsd": "FDX",
    "fdx": "FDX",
    "fsdp": "FDX+",
    "fdx+": "FDX+",
    "sync": "SYNC",
}


def _lerp_color(c1: tuple[int, ...], c2: tuple[int, ...], t: float) -> tuple[int, ...]:
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(c1, c2))


def _h_gradient(width: int, height: int, c1: tuple[int, ...], c2: tuple[int, ...]) -> Image.Image:
    mode = "RGBA" if len(c1) == 4 else "RGB"
    strip = Image.new(mode, (max(1, width), 1))
    px = strip.load()
    denom = max(1, width - 1)
    for x in range(width):
        px[x, 0] = _lerp_color(c1, c2, x / denom)
    return strip.resize((max(1, width), max(1, height)), Image.Resampling.NEAREST)


def _fallback_acid_bg(width: int, height: int) -> Image.Image:
    """资产缺失时的程序化 Y2K 粉彩酸核网格背景。"""
    strip = Image.new("RGB", (1, max(1, height)))
    px = strip.load()
    stops = ((238, 214, 252), (214, 242, 255), (252, 222, 246), (222, 236, 255))
    denom = max(1, height - 1)
    for y in range(height):
        pos = (y / denom) * (len(stops) - 1)
        idx = min(len(stops) - 2, int(pos))
        px[0, y] = _lerp_color(stops[idx], stops[idx + 1], pos - idx)
    bg = strip.resize((width, height), Image.Resampling.NEAREST)
    draw = ImageDraw.Draw(bg)
    grid_color = (196, 186, 226)
    for x in range(0, width, 36):
        draw.line([(x, 0), (x, height)], fill=grid_color, width=1)
    for y in range(0, height, 36):
        draw.line([(0, y), (width, y)], fill=grid_color, width=1)
    return bg


def _build_background(width: int, height: int, bg_filename: str) -> Image.Image:
    path = _ASSETS_DIR / bg_filename
    if not path.exists():
        return _fallback_acid_bg(width, height)
    try:
        with Image.open(path) as src:
            tile = src.convert("RGB")
            scaled_h = max(1, round(tile.height * (width / tile.width)))
            tile = tile.resize((width, scaled_h), Image.Resampling.LANCZOS)
    except (OSError, ValueError, Image.DecompressionBombError):
        return _fallback_acid_bg(width, height)

    if height <= tile.height:
        return tile.crop((0, 0, width, height))

    canvas = Image.new("RGB", (width, height))
    flipped = ImageOps.flip(tile)
    y = 0
    idx = 0
    while y < height:
        chunk = tile if idx % 2 == 0 else flipped
        canvas.paste(chunk, (0, y))
        y += chunk.height
        idx += 1
    return canvas


class _Card:
    """Draw in logical coordinates on a natively rendered physical canvas."""

    def __init__(self, width: int, height: int, bg_filename: str = "bg_chuni.jpg", scale: float = 1.0) -> None:
        self.scale = max(1.0, float(scale))
        self.logical_w = width
        self.logical_h = height
        self.image = _build_background(self.s(width), self.s(height), bg_filename).convert("RGBA")
        self.draw = ImageDraw.Draw(self.image)
        self.fonts: dict[tuple[int, bool, str], object] = {}

    def s(self, v: float) -> int:
        return round(self.sf(v))

    def sf(self, v: float) -> float:
        return v * self.scale

    def sbox(self, box: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
        x0, y0, x1, y1 = box
        return self.s(x0), self.s(y0), self.s(x1), self.s(y1)

    def sw(self, w: float) -> int:
        return max(1, self.s(w))

    def _font(self, size: int, bold: bool = False, role: str = "cjk"):
        from .render import _get_font

        px_size = self.sw(size)
        key = (px_size, bold, role)
        if key not in self.fonts:
            self.fonts[key] = _get_font(px_size, bold, role=role)
        return self.fonts[key]

    def _role_fonts(self, size: int, bold: bool, role: str):
        font = self._font(size, bold, role)
        fallback = self._font(size, bold, "cjk") if role != "cjk" else None
        ascii_font = self._font(size, bold, "tech") if role == "cjk" else None
        return font, fallback, ascii_font

    @staticmethod
    def _single_line(value) -> str:
        return " ".join(str(value).split())

    def _text_bbox_px(self, value, fonts, bold):
        from .render import _is_bold_face, _split_font_runs, _text_width

        font, fallback, ascii_font = fonts
        bounds = []
        x = 0.0
        for text, face in _split_font_runs(value, font, fallback, ascii_font=ascii_font):
            y = 0
            if face is not font and hasattr(font, "getmetrics") and hasattr(face, "getmetrics"):
                y = font.getmetrics()[0] - face.getmetrics()[0]
            # Match the synthetic bold stroke used by _draw_mixed_text.
            stroke = int(bold and not _is_bold_face(face) and getattr(face, "size", 0) >= 24)
            bounds.append(self.draw.textbbox((x, y), text, font=face, stroke_width=stroke))
            x += _text_width(face, text)
        if not bounds:
            return (0, 0, 0, 0)
        return (min(b[0] for b in bounds), min(b[1] for b in bounds),
                max(b[2] for b in bounds), max(b[3] for b in bounds))

    def _draw_text_px(self, x, y, value, fonts, color, bold):
        from .render import _draw_mixed_text

        font, fallback, ascii_font = fonts
        _draw_mixed_text(self.draw, (x, y), value, font, color, bold=bold,
                         fallback_font=fallback, ascii_font=ascii_font)

    def text(
        self,
        x: float,
        y: float,
        value,
        size: int,
        *,
        color=_INK,
        bold: bool = False,
        width: float | None = None,
        role: str = "cjk",
        align_right: bool = False,
        center_y: bool = False,
    ):
        from .render import _truncate_text

        fonts = self._role_fonts(size, bold, role)
        font, fallback, ascii_font = fonts
        x, y = self.sf(x), self.sf(y)
        width = self.sf(width) if width is not None else None
        value = self._single_line(value)
        for text in (value, value.encode("ascii", "replace").decode("ascii")):
            try:
                if width is not None:
                    text = _truncate_text(text, font, width, fallback, ascii_font=ascii_font)
                dx = dy = 0
                if align_right or center_y:
                    _, top, right, bottom = self._text_bbox_px(text, fonts, bold)
                    dx = right if align_right else 0
                    dy = (top + bottom) / 2 if center_y else 0
                self._draw_text_px(x - dx, y - dy, text, fonts, color, bold)
                return
            except UnicodeEncodeError:
                continue

    def centered_text(
        self,
        box: tuple[float, float, float, float],
        value,
        size: int,
        *,
        color=_INK,
        bold: bool = False,
        role: str = "cjk",
    ):
        fonts = self._role_fonts(size, bold, role)
        value = self._single_line(value)
        x0, y0, x1, y1 = self.sbox(box)
        for text in (value, value.encode("ascii", "replace").decode("ascii")):
            try:
                left, top, right, bottom = self._text_bbox_px(text, fonts, bold)
                self._draw_text_px((x0 + x1 - left - right) / 2, (y0 + y1 - top - bottom) / 2,
                                   text, fonts, color, bold)
                return
            except UnicodeEncodeError:
                continue

    def text_width(self, value: str, size: int, bold: bool = False, role: str = "cjk") -> float:
        from .render import _text_width

        font, fallback, ascii_font = self._role_fonts(size, bold, role)
        return _text_width(font, self._single_line(value), fallback, ascii_font=ascii_font) / self.scale

    def text_bbox_height(self, value: str, size: int, bold: bool = False, role: str = "cjk") -> float:
        _, top, _, bottom = self._text_bbox_px(self._single_line(value), self._role_fonts(size, bold, role), bold)
        return (bottom - top) / self.scale

    def rect(self, box, fill=None, outline=None, width=1):
        self.draw.rectangle(self.sbox(box), fill=fill, outline=outline, width=self.sw(width))

    def line(self, pts, fill=None, width=1):
        self.draw.line([(self.s(x), self.s(y)) for x, y in pts], fill=fill, width=self.sw(width))

    def rounded(self, box, radius: int, fill, outline=None, width: int = 1):
        self.draw.rounded_rectangle(self.sbox(box), self.s(radius), fill=fill, outline=outline, width=self.sw(width))

    def paste_image(self, img, box, *, mask=None, resample=Image.Resampling.LANCZOS):
        """Paste into a half-open logical box, rounding its endpoints independently."""
        x0, y0, x1, y1 = self.sbox(box)
        size = (x1 - x0, y1 - y0)
        if min(size) <= 0:
            return
        if img.size != size:
            img = img.resize(size, resample)
        if mask is not None and mask.size != size:
            mask = mask.resize(size, resample)
        self.image.paste(img, (x0, y0), mask)

    def paste_cover(self, img, box, *, dim=False):
        x0, y0, x1, y1 = self.sbox(box)
        cover = ImageOps.fit(img.convert("RGB"), (x1 - x0, y1 - y0), Image.Resampling.LANCZOS)
        if dim:
            cover = ImageOps.grayscale(cover).convert("RGB")
            cover = Image.blend(cover, Image.new("RGB", cover.size, (235, 232, 244)), 0.35)
        self.paste_image(cover, box)

    def h_gradient_box(self, box, c1, c2, *, radius=0, alpha=False):
        x0, y0, x1, y1 = self.sbox(box)
        w, h = x1 - x0, y1 - y0
        if w <= 0 or h <= 0:
            return
        grad = _h_gradient(w, h, c1, c2)
        mask = None
        if radius:
            mask = Image.new("L", (w, h))
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), self.s(radius), fill=255)
        if alpha:
            grad = grad.convert("RGBA")
            if mask is not None:
                grad.putalpha(ImageChops.multiply(grad.getchannel("A"), mask))
            self.image.alpha_composite(grad, (x0, y0))
        else:
            self.image.paste(grad, (x0, y0), mask)

    def shadow(self, box: tuple[int, int, int, int], offset: int = 4, radius: int = 0):
        x0, y0, x1, y1 = self.sbox(tuple(v + offset for v in box))
        overlay = Image.new("RGBA", (x1 - x0 + 1, y1 - y0 + 1), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        if radius > 0:
            od.rounded_rectangle((0, 0, x1 - x0, y1 - y0), self.s(radius), fill=_SHADOW_RGBA)
        else:
            od.rectangle((0, 0, x1 - x0, y1 - y0), fill=_SHADOW_RGBA)
        self.image.alpha_composite(overlay, (x0, y0))

    def win_controls(self, right_x: int, top_y: int, btn_size: int = 13):
        gap = 2
        total_w = btn_size * 3 + gap * 2
        bx = right_x - total_w
        for idx, kind in enumerate(("_", "sq", "x")):
            x0 = bx + idx * (btn_size + gap)
            y0 = top_y
            x1, y1 = x0 + btn_size - 1, y0 + btn_size - 1
            self.rect((x0, y0, x1, y1), fill=_WIN_BTN_BG)
            self.line([(x0, y0), (x1, y0)], fill=_WIN_LIGHT, width=1)
            self.line([(x0, y0), (x0, y1)], fill=_WIN_LIGHT, width=1)
            self.line([(x0, y1), (x1, y1)], fill=_WIN_BORDER, width=1)
            self.line([(x1, y0), (x1, y1)], fill=_WIN_BORDER, width=1)
            if kind == "_":
                self.line([(x0 + 3, y1 - 3), (x1 - 3, y1 - 3)], fill=_INK, width=1)
            elif kind == "sq":
                self.rect((x0 + 3, y0 + 3, x1 - 3, y1 - 3), outline=_INK, width=1)
                self.line([(x0 + 3, y0 + 3), (x1 - 3, y0 + 3)], fill=_INK, width=2)
            else:
                self.line([(x0 + 3, y0 + 3), (x1 - 3, y1 - 3)], fill=_INK, width=1)
                self.line([(x1 - 3, y0 + 3), (x0 + 3, y1 - 3)], fill=_INK, width=1)

    def win_window(
        self,
        box: tuple[int, int, int, int],
        title: str,
        grad_colors: tuple[tuple[int, int, int], tuple[int, int, int]],
        title_h: int = 24,
        body_fill: tuple[int, int, int] = (255, 255, 255),
        shadow_offset: int = 4,
        title_size: int = 13,
        btn_size: int = 14,
        title_role: str = "tech",
    ):
        x0, y0, x1, y1 = box
        self.shadow(box, offset=shadow_offset)
        self.rect(box, fill=body_fill, outline=_WIN_BORDER, width=1)
        # 内侧经典 Win95 凸起高光/阴影
        self.line([(x0 + 1, y0 + 1), (x1 - 1, y0 + 1)], fill=_WIN_LIGHT, width=1)
        self.line([(x0 + 1, y0 + 1), (x0 + 1, y1 - 1)], fill=_WIN_LIGHT, width=1)
        self.line([(x0 + 1, y1 - 1), (x1 - 1, y1 - 1)], fill=_WIN_SHADE, width=1)
        self.line([(x1 - 1, y0 + 1), (x1 - 1, y1 - 1)], fill=_WIN_SHADE, width=1)

        bar_x0, bar_y0 = x0 + 2, y0 + 2
        bar_x1 = x1 - 1
        self.h_gradient_box((bar_x0, bar_y0, bar_x1, bar_y0 + title_h), *grad_colors)
        btn_y = bar_y0 + (title_h - btn_size) // 2
        self.win_controls(bar_x1 - 4, btn_y, btn_size=btn_size)
        max_tw = (bar_x1 - bar_x0) - (btn_size * 3 + 16)
        self.text(bar_x0 + 7, bar_y0 + (title_h - title_size) // 2 - 1, title, title_size, color=(255, 255, 255), bold=True, width=max_tw, role=title_role)

    def sparkle(self, cx: int, cy: int, r: int, color=(255, 255, 255)):
        ir = max(2, r // 4)
        pts = [
            (cx, cy - r), (cx + ir, cy - ir),
            (cx + r, cy), (cx + ir, cy + ir),
            (cx, cy + r), (cx - ir, cy + ir),
            (cx - r, cy), (cx - ir, cy - ir),
        ]
        self.draw.polygon([(self.s(x), self.s(y)) for x, y in pts], fill=color)

    def save(self, out_dir: Path, slug: str) -> Path:
        with self.image.convert("RGB") as rgb:
            return _save_png(rgb, out_dir, slug)


def _save_png(image: Image.Image, out_dir: Path, slug: str) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{slug}_{time_ns()}_{uuid4().hex[:8]}.png"
    try:
        image.save(path, format="PNG")
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return path


def _source_lines(data: dict, game: str) -> tuple[str, str]:
    if game == "ongeki":
        return "RinNET", ""
    mode = data.get("source_mode", "all")
    sources = data.get("sources") or []
    errors = data.get("source_errors") or {}
    if mode != "all":
        label = _SOURCE.get(str(mode).upper(), str(mode))
    elif len(sources) == 1:
        label = _SOURCE.get(sources[0], sources[0])
    else:
        prefix = "三服汇总" if len(sources) == 3 else "多服汇总"
        label = f"{prefix} ({'/'.join(sources)})" if sources else "多服汇总"
    unavailable = " / ".join(_SOURCE.get(source, source) for source in errors)
    return label, f"降级显示：{unavailable} 查询失败，仅展示已取得的成绩" if errors else ""


def _difficulty(game: str, row: dict):
    diff = row.get("difficulty")
    bars = _DIFF_BARS[game]
    if diff == 4 or (game == "ongeki" and row.get("is_lunatic")):
        return bars[4]
    if isinstance(diff, int) and 0 <= diff < 4:
        return bars[diff]
    accent = _GAMES[game]["accent"]
    return "UNKNOWN", accent, accent


def _marks(game: str, row: dict) -> tuple[str, ...]:
    if game == "maimai":
        out: list[str] = []
        for key in ("fc", "fs"):
            raw = str(row.get(key) or "").strip()
            if not raw or raw.lower() in ("none", "0"):
                continue
            out.append(_MAIMAI_MARK_ALIASES.get(raw.lower(), raw.upper()))
        return tuple(out)
    if game == "chunithm":
        combo = str(row.get("full_combo") or row.get("fc") or "").strip().lower()
        mark = {
            "1": "FC", "2": "AJ", "3": "AJC",
            "fullcombo": "FC", "alljustice": "AJ", "alljusticecritical": "AJC",
            "fc": "FC", "aj": "AJ", "ajc": "AJC",
        }.get(combo)
        return (mark,) if mark else ()
    marks = row.get("marks") or []
    combo = next((label for label, flag in (("AB+", "is_ab_plus"), ("AB", "is_ab"), ("FC", "is_fc"))
                  if row.get(flag) or label in marks), "")
    fb = "FB" if row.get("is_fb") or "FB" in marks else ""
    return tuple(m for m in (combo, fb) if m)


def _calc_rank(game: str, row: dict, platinum: bool = False) -> str:
    if platinum:
        return ""
    explicit = str(row.get("rank") or "").strip().upper()
    if explicit:
        return explicit
    if game == "maimai":
        val = safe_num(row.get("achievements"))
        for th, lbl in ((100.5, "SSS+"), (100.0, "SSS"), (99.5, "SS+"), (99.0, "SS"),
                        (98.0, "S+"), (97.0, "S"), (94.0, "AAA"), (90.0, "AA"), (80.0, "A")):
            if val >= th:
                return lbl
        return "B"
    if game == "ongeki":
        val = safe_num(row.get("tech_score"))
        for th, lbl in ((1007500, "SSS+"), (1000000, "SSS"), (990000, "SS"),
                        (970000, "S"), (940000, "AAA"), (900000, "AA"), (850000, "A")):
            if val >= th:
                return lbl
        return "B"
    val = safe_num(row.get("score"))
    for th, lbl in ((1009000, "SSS+"), (1007500, "SSS"), (1005000, "SS+"), (1000000, "SS"),
                    (990000, "S+"), (975000, "S"), (950000, "AAA"), (925000, "AA"), (900000, "A")):
        if val >= th:
            return lbl
    return "B"


def _draw_cover(card: _Card, game: str, row: dict, x: int, y: int, accent: tuple[int, int, int], cache_dir: Path, catalog: dict | None, dim: bool = False):
    box = (x, y, x + _COVER, y + _COVER)
    try:
        path = resolve_jacket_path(cache_dir, game, image_name=row.get("image_name", ""),
                                   song_id=row.get("song_id"), catalog=catalog)
        if path is not None:
            with Image.open(path) as src:
                card.paste_cover(src, (x, y, x + _COVER, y + _COVER), dim=dim)
            card.rect(box, outline=_WIN_BORDER if not dim else (150, 145, 168), width=1)
            return
    except (OSError, ValueError, Image.DecompressionBombError):
        pass
    fill = (196, 192, 210) if dim else accent
    card.rect(box, fill=fill, outline=_WIN_BORDER, width=1)
    card.centered_text(box, _GAMES[game]["short"], 17, color=(255, 255, 255), bold=True)


def _draw_pill(card: _Card, x: int, y: int, text: str, bg: tuple[int, int, int], fg: tuple[int, int, int], w: int | None = None, h: int = 17, size: int = 10, role: str = "tech") -> int:
    pw = w if w is not None else max(26, int(card.text_width(text, size, bold=True, role=role)) + 10)
    box = (x, y, x + pw, y + h)
    card.rounded(box, 4, bg)
    card.centered_text(box, text, size, color=fg, bold=True, role=role)
    return pw


def _draw_header(card: _Card, game: str, player_name: str, rating_text: str, breakdown: str, source_label: str, warning: str, right_tag: str = "SYS.READY", subtitle_override: str | None = None):
    spec = _GAMES[game]
    # Left Win95 USER INFORMATION window (~54%)
    left_box = (_PAD, 16, _HEADER_SPLIT_X, _HEADER_H - 14)
    card.win_window(left_box, "USER INFORMATION", _HEADER_GRAD, title_h=24, body_fill=(252, 251, 255), shadow_offset=5, title_size=12, btn_size=14, title_role="pixel")

    # Subtle 4-point decorative star on left of body
    card.sparkle(60, 88, 18, color=(216, 206, 242))
    card.sparkle(60, 88, 11, color=(255, 255, 255))

    ix = 94
    max_w = _HEADER_SPLIT_X - ix - 16
    card.text(ix, 52, player_name or "未知玩家", 28, color=_INK, bold=True, width=max_w, role="cjk")
    card.text(ix, 90, rating_text, 27, color=(158, 36, 182), bold=True, width=max_w, role="display")
    card.text(ix, 126, breakdown, 15, color=_SOFT, bold=True, width=max_w, role="tech")

    # Source pill + optional warning
    src_text = f"SRC // {source_label}"
    sw = _draw_pill(card, ix, 156, src_text, (236, 230, 252), (96, 56, 168), h=22, size=12, role="tech")
    if warning:
        warn_x = ix + sw + 8
        warn_w = _HEADER_SPLIT_X - warn_x - 12
        if warn_w > 60:
            card.rounded((warn_x, 156, _HEADER_SPLIT_X - 12, 178), 4, (255, 236, 218), outline=(228, 148, 86))
            card.text(warn_x + 6, 160, warning, 12, color=(168, 72, 12), bold=True, width=warn_w - 12, role="cjk")

    # Right iridescent glass banner (~44%)
    rx0, ry0, rx1, ry1 = _HEADER_SPLIT_X + 16, 16, _WIDTH - _PAD, _HEADER_H - 14
    card.shadow((rx0, ry0, rx1, ry1), offset=5)
    card.h_gradient_box((rx0, ry0, rx1, ry1), *spec["banner"], alpha=True)
    card.rect((rx0, ry0, rx1, ry1), outline=(255, 255, 255), width=2)
    card.rect((rx0 + 3, ry0 + 3, rx1 - 3, ry1 - 3), outline=(196, 184, 232), width=1)

    # Decorative sparkles & cyber crosses inside banner
    card.sparkle(rx0 + 36, ry0 + 36, 12, color=(255, 255, 255))
    card.sparkle(rx1 - 42, ry1 - 36, 15, color=(255, 255, 255))
    card.sparkle(rx1 - 84, ry0 + 32, 8, color=(255, 232, 252))
    card.text(rx0 + 24, ry0 + 18, f"OS // {right_tag}", 11, color=(112, 92, 156), bold=True, role="pixel")
    card.text(rx0 + 24, ry0 + 48, spec["title"], 38, color=_INK, bold=True, width=rx1 - rx0 - 48, role="display")
    card.text(rx0 + 26, ry0 + 102, subtitle_override or spec["subtitle"], 16, color=(92, 74, 142), bold=True, width=rx1 - rx0 - 52, role="tech")
    card.text(rx0 + 26, ry0 + 136, "ACID DREAMCORE EDITION  //  VER 2.0", 10, color=(132, 116, 174), bold=True, role="pixel")


def _draw_section_divider(card: _Card, y: int, idx: int, pill_title: str, pill_value: str, pill_colors: tuple[tuple[int, int, int], tuple[int, int, int]]):
    # Left pixel-dot ornament + .:01
    ox, oy = _PAD, y + 10
    for dx, dy in ((4, 0), (0, 4), (4, 4), (8, 4), (4, 8)):
        card.rect((ox + dx, oy + dy, ox + dx + 2, oy + dy + 2), fill=(138, 68, 224))
    num_text = f".:{idx:02d}"
    card.text(ox + 16, y + 5, num_text, 22, color=_INK, bold=True, role="pixel")

    # Right neon gradient rounded pill
    label = f"{pill_title}" + (f"   {pill_value}" if pill_value else "")
    pw = max(220, int(card.text_width(label, 15, bold=True, role="display")) + 52)
    px1 = _WIDTH - _PAD
    px0 = px1 - pw
    py0, py1 = y + 6, y + 34

    # Cyber connector line
    line_x0 = ox + 104
    if px0 - line_x0 > 20:
        card.line([(line_x0, y + 20), (px0 - 12, y + 20)], fill=(176, 162, 218), width=2)

    card.shadow((px0, py0, px1, py1), offset=3, radius=14)
    card.h_gradient_box((px0, py0, px1, py1), *pill_colors, radius=14)
    card.rounded((px0, py0, px1, py1), 14, None, outline=(255, 255, 255), width=2)
    card.sparkle(px0 + 18, (py0 + py1) // 2, 7, color=(255, 255, 255))
    card.centered_text((px0 + 22, py0, px1 - 6, py1), label, 15, color=(255, 255, 255), bold=True, role="display")


def _draw_song_card(card: _Card, game: str, row: dict, rank_idx: int, x: int, y: int, cache_dir: Path, catalog: dict | None, platinum: bool):
    diff_name, c_left, c_right = _difficulty(game, row)
    card_h = _CHU_CARD_H if game == "chunithm" else _CARD_H
    box = (x, y, x + _CARD_W - 1, y + card_h - 1)
    short_diff = "Re:MAS" if (game == "maimai" and diff_name == "Re:MASTER") else diff_name
    title_label = f"#{rank_idx} · {short_diff}" + ((" · DX" if row.get("chart_type") == "dx" else " · SD") if game == "maimai" else "")
    card.win_window(box, title_label, (c_left, c_right), title_h=_TITLE_H, body_fill=(255, 255, 255), shadow_offset=3, title_size=13, btn_size=14)

    body_top = y + 2 + _TITLE_H
    body_bottom = y + card_h - (28 if game == "chunithm" else 2)
    cover_x = x + 8
    cover_y = body_top + (body_bottom - body_top - _COVER) // 2
    _draw_cover(card, game, row, cover_x, cover_y, c_left, cache_dir, catalog)

    tx = cover_x + _COVER + 8
    rx = x + _CARD_W - 8
    tw = rx - tx

    # Row 1: Full-width song title
    title = row.get("title") or (f"ID {row['song_id']}" if row.get("song_id") else "未知曲目")
    card.text(tx, cover_y + 1, title, 16, color=_INK, bold=True, width=tw, role="cjk")

    const = safe_num(row.get("chart_const"))
    const_label = f"{const:.1f}" if const > 0 else "—"
    rating = safe_num(row.get("rating"))
    if game == "maimai":
        score_str = f"{safe_num(row.get('achievements')):.4f}%"
        const_ra_str = f"{const_label} → {floor_int(rating)}"
        score_size = 22
    elif game == "chunithm":
        score_str = f"{int(safe_num(row.get('score'))):,}"
        const_ra_str = f"{const_label} → {rating:.2f}"
        score_size = 23
    elif platinum:
        stars = int(safe_num(row.get("platinum_stars", row.get("stars"))))
        score_str = f"★{stars} · {int(safe_num(row.get('platinum_score'))):,}"
        const_ra_str = f"{const_label} → {safe_num(row.get('plat_rating')):.3f}"
        score_size = 21
    else:
        score_str = f"{int(safe_num(row.get('tech_score'))):,}"
        const_ra_str = f"{const_label} → {safe_num(row.get('tech_rating', rating)):.3f}"
        score_size = 23

    # Row 2: Score (left) + Grade (right) on the same typographic baseline
    row2_y = cover_y + 29
    rank_str = _calc_rank(game, row, platinum=platinum)
    grade_size = 18
    grade_w = card.text_width(rank_str, grade_size, bold=True, role="display") if rank_str else 0
    score_max_w = tw - (grade_w + 6 if rank_str else 0)
    min_score_size = max(16, score_size - 3)
    while score_size > min_score_size and card.text_width(score_str, score_size, bold=True, role="display") > score_max_w:
        score_size -= 1
    card.text(tx, row2_y, score_str, score_size, color=(154, 92, 0) if platinum else _INK, bold=True, width=score_max_w, role="display")
    if rank_str:
        r_color = _RANK_COLORS.get(rank_str, _SOFT)
        score_font = card._font(score_size, True, role="display")
        grade_font = card._font(grade_size, True, role="display")
        try:
            ascent_s, _ = score_font.getmetrics()
            ascent_g, _ = grade_font.getmetrics()
            grade_y = row2_y + (ascent_s - ascent_g)
        except Exception:
            grade_y = row2_y + 3
        card.text(rx - grade_w, grade_y, rank_str, grade_size, color=r_color, bold=True, role="display")

    # Row 3: Constant -> Rating (left) + compact lamp/source pills (right)
    lamps = list(_marks(game, row)) if not platinum else []
    source = str(row.get("source") or ("RIN" if game == "ongeki" else "")).strip().upper()
    marks = (lamps + ([source] if source else []))[:3]

    pill_h = 20
    pill_y = cover_y + _COVER - pill_h - 1
    const_ra_size = 14 if (len(const_ra_str) >= 12 or len(marks) >= 3) else 15
    pill_pad = 6 if len(marks) >= 3 else 8

    def _pill_widths(items: list[str], pad: int) -> list[int]:
        return [max(18, int(card.text_width(m, 10, bold=True, role="tech")) + pad) for m in items]

    def _pills_total(widths: list[int]) -> int:
        return sum(widths) + max(0, len(widths) - 1) * 2

    p_widths = _pill_widths(marks, pill_pad)
    const_ra_w = card.text_width(const_ra_str, const_ra_size, bold=True, role="tech")
    if marks and const_ra_w + 4 + _pills_total(p_widths) > tw:
        pill_pad = min(pill_pad, 5)
        p_widths = _pill_widths(marks, pill_pad)
    while marks and const_ra_size > 13 and const_ra_w + 4 + _pills_total(p_widths) > tw:
        const_ra_size -= 1
        const_ra_w = card.text_width(const_ra_str, const_ra_size, bold=True, role="tech")
    if source and marks and marks[-1] == source and const_ra_w + 4 + _pills_total(p_widths) > tw:
        marks.pop()
        p_widths.pop()

    px = rx
    for m, pw in reversed(list(zip(marks, p_widths))):
        bg, fg = _LAMP_STYLES.get(m, ((234, 230, 246), (72, 62, 112)))
        if px - pw < tx + const_ra_w + 4:
            break
        px -= pw
        _draw_pill(card, px, pill_y, m, bg, fg, w=pw, h=pill_h, size=10, role="tech")
        px -= 2
    card.text(tx, pill_y + pill_h / 2, const_ra_str, const_ra_size, color=(56, 40, 112),
              bold=True, width=max(40, px - tx - 2), role="tech", center_y=True)

    # Win95 bottom Status Bar for CHUNITHM B30 global SSS / SSS+ rates
    if game == "chunithm":
        sb_x0, sb_x1 = x + 2, x + _CARD_W - 3
        sb_y0, sb_y1 = y + card_h - 28, y + card_h - 3
        card.rect((sb_x0, sb_y0, sb_x1, sb_y1), fill=(245, 242, 252))
        card.line([(sb_x0, sb_y0), (sb_x1, sb_y0)], fill=(216, 210, 234), width=1)
        card.line([(sb_x0, sb_y0 + 1), (sb_x1, sb_y0 + 1)], fill=_WIN_LIGHT, width=1)
        rate_parts = []
        sss_pct = row.get("sss_pct")
        sss_plus_pct = row.get("sss_plus_pct")
        if sss_pct is not None:
            rate_parts.append(f"日服鸟率 {safe_num(sss_pct):.1f}%")
        if sss_plus_pct is not None:
            rate_parts.append(f"鸟加率 {safe_num(sss_plus_pct):.1f}%")
        if rate_parts:
            card.centered_text((sb_x0 + 6, sb_y0 + 1, sb_x1 - 6, sb_y1), "  ·  ".join(rate_parts), 12, color=(104, 58, 168), bold=True, role="cjk")


def _render_board(game: str, data: dict, rating_text: str, breakdown: str, sections, out_dir: Path, cache_dir: Path, catalog: dict | None, *, subtitle: str | None = None) -> Path:
    spec = _GAMES[game]
    card_h = _CHU_CARD_H if game == "chunithm" else _CARD_H
    height = _HEADER_H + sum(
        _SECTION_H + max(1, (len(items) + _COLS - 1) // _COLS) * (card_h + _GAP)
        for _, _, items, _ in sections
    ) + _FOOTER_H
    card = _Card(_WIDTH, height, spec["bg"], scale=1.5 if game == "ongeki" else 2.0)
    profile = data.get("profile") or {}
    label, warning = _source_lines(data, game)
    _draw_header(card, game, profile.get("name") or "未知玩家", rating_text, breakdown, label, warning,
                 subtitle_override=subtitle)

    y = _HEADER_H
    for idx, (pill_title, pill_val, items, platinum) in enumerate(sections, 1):
        _draw_section_divider(card, y, idx, pill_title, pill_val, spec["pill"])
        y += _SECTION_H
        for i, row in enumerate(items):
            cx = _PAD + (i % _COLS) * (_CARD_W + _GAP)
            cy = y + (i // _COLS) * (card_h + _GAP)
            _draw_song_card(card, game, row, i + 1, cx, cy, cache_dir, catalog, platinum)
        if not items:
            empty_box = (_PAD, y, _WIDTH - _PAD, y + card_h - 1)
            card.win_window(empty_box, "EMPTY", ((150, 142, 182), (186, 178, 214)), title_h=20, body_fill=(255, 255, 255), shadow_offset=3, title_size=11, btn_size=12)
            empty_text = "暂无新歌上榜成绩" if game == "chunithm" and pill_title == "NEW 20" else "暂无上榜成绩"
            card.text(_PAD + 20, y + 54, empty_text, 20, color=_SOFT, bold=True)
        y += max(1, (len(items) + _COLS - 1) // _COLS) * (card_h + _GAP)

    footer = "Generated by 奶汐 × OTOGE STATS  //  Y2K ACID.OS"
    card.centered_text((_PAD, height - _FOOTER_H + 4, _WIDTH - _PAD, height - 6), footer, 12, color=_SOFT, role="tech")
    return card.save(out_dir, game)


def render_maimai_b50_card(board_data: dict, out_dir: Path, cache_dir: Path, catalog: dict | None = None) -> Path:
    b35, b15, total = (floor_int(board_data.get(k)) for k in ("b35_total", "b15_total", "total_rating"))
    rating_text = f"RATING  {total}"
    breakdown = f"B35 {b35} + B15 {b15} = Total {total}"
    sections = [
        ("BEST 35", f"{b35}", rows(board_data.get("b35"))[:35], False),
        ("BEST 15", f"{b15}", rows(board_data.get("b15"))[:15], False),
    ]
    return _render_board("maimai", board_data, rating_text, breakdown, sections, out_dir, cache_dir, catalog)


def render_chuni_b30_card(board_data: dict, out_dir: Path, cache_dir: Path, catalog: dict | None = None) -> Path:
    avg = safe_num(board_data.get("b30_avg"))
    b30 = rows(board_data.get("b30"))[:30]
    if board_data.get("has_n20"):
        total = safe_num(board_data.get("total_rating"))
        n20_avg = safe_num(board_data.get("n20_avg"))
        n20 = rows(board_data.get("n20"))[:20]
        region = board_data.get("region_label") or "—"
        rating_text = f"RATING {total:.2f}"
        breakdown = f"旧曲均分 {avg:.2f}  ·  新歌均分 {n20_avg:.2f}（{len(n20)}/20）  ·  口径：{region}"
        subtitle = "BEST 30 + NEW 20"
        sections = [("BEST 30", f"旧曲榜 {avg:.2f}", b30, False),
                    ("NEW 20", f"新歌榜 {n20_avg:.2f} · {len(n20)}/20", n20, False)]
    else:
        rating_text = f"RATING {avg:.2f}"
        breakdown = subtitle = f"B30 均分 {avg:.2f}  ·  全曲 Top 30（不计新歌榜）"
        sections = [("BEST 30", f"{avg:.2f}", b30, False)]
    return _render_board("chunithm", board_data, rating_text, breakdown, sections, out_dir, cache_dir, catalog,
                         subtitle=subtitle)


def render_ongeki_b110_card(board_data: dict, out_dir: Path, cache_dir: Path, catalog: dict | None = None) -> Path:
    b50, n10, p50, total = (safe_num(board_data.get(k)) for k in ("b50_part", "n10_part", "p50_part", "total_rating"))
    rating_text = f"RATING  {total:.3f}"
    breakdown = f"B50 {b50:.3f} + N10 {n10:.3f} + P50 {p50:.3f} = Total {total:.3f}"
    sections = [
        ("NEW 10", f"{n10:.3f}", rows(board_data.get("n10"))[:10], False),
        ("BEST 50", f"{b50:.3f}", rows(board_data.get("b50"))[:50], False),
        ("PLATINUM 50", f"{p50:.3f}", rows(board_data.get("p50"))[:50], True),
    ]
    return _render_board("ongeki", board_data, rating_text, breakdown, sections, out_dir, cache_dir, catalog)


_RANK_DIFF_INDEX = {"BAS": 0, "BASIC": 0, "ADV": 1, "ADVANCED": 1, "EXP": 2, "EXPERT": 2, "MAS": 3, "MASTER": 3, "ULT": 4, "ULTIMA": 4}
_RANK_ROW_H = 104
_RANK_ROW_GAP = 10
_RANK_COVER = 68


def _resolve_rank_jacket(
    item: dict,
    jacket_map: dict[int | str, Path] | None,
    cache_dir: Path | None,
    catalog: dict | None,
) -> Path | None:
    sid = item.get("song_id")
    img_name = item.get("image_name") or ""
    if jacket_map:
        for key in (img_name, sid, str(sid) if sid is not None else ""):
            if key in jacket_map and jacket_map[key] is not None:
                cand = Path(jacket_map[key])
                if cand.exists():
                    return cand
    if cache_dir is not None:
        return resolve_jacket_path(cache_dir, "chunithm", image_name=img_name, song_id=sid, catalog=catalog)
    return None


def _draw_rank_cover(
    card: _Card,
    item: dict,
    x: int,
    y: int,
    accent: tuple[int, int, int],
    jacket_map: dict[int | str, Path] | None,
    cache_dir: Path | None,
    catalog: dict | None,
):
    box = (x, y, x + _RANK_COVER, y + _RANK_COVER)
    path = _resolve_rank_jacket(item, jacket_map, cache_dir, catalog)
    if path is not None:
        try:
            with Image.open(path) as src:
                card.paste_cover(src, (x, y, x + _RANK_COVER, y + _RANK_COVER))
            card.rect(box, outline=_WIN_BORDER, width=1)
            return
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
    card.rect(box, fill=accent, outline=_WIN_BORDER, width=1)
    card.centered_text(box, "CHU", 15, color=(255, 255, 255), bold=True)


def _rank_verdict_pill(verdict: str) -> tuple[str, tuple[int, int, int], tuple[int, int, int]]:
    v = str(verdict or "").strip()
    if "雅迪" in v or "偏易" in v:
        return "偏易/分奴雅迪", (216, 246, 232), (20, 124, 78)
    if "诈称" in v or "偏难" in v:
        return "偏难/疑似诈称", (255, 224, 238), (176, 36, 98)
    return "符合定数", (236, 232, 248), (82, 68, 134)


def render_chuni_rank_card(
    rank_data: dict,
    out_dir: str | Path | None = None,
    jacket_map: dict[int | str, Path] | None = None,
    cache_dir: str | Path | None = None,
    catalog: dict | None = None,
) -> Path:
    """使用 Y2K Retro OS (Win95 + Acid Dreamcore) 风格渲染中二日服鸟率/鸟加率排行榜长图。"""
    spec = _GAMES["chunithm"]
    const_label = str(rank_data.get("constant_label") or "-")
    metric = str(rank_data.get("metric") or "sss_plus")
    metric_label = str(rank_data.get("metric_label") or ("鸟加率" if metric == "sss_plus" else "鸟率"))
    metric_short = "SSS+" if metric == "sss_plus" else "SSS"
    other_short = "SSS" if metric == "sss_plus" else "SSS+"
    order = str(rank_data.get("order") or "desc")
    order_label = "最高" if order == "desc" else "最低"
    order_full = str(rank_data.get("order_label") or ("从高到低 · 雅迪向" if order == "desc" else "从低到高 · 诈称向"))
    diff_filter = str(rank_data.get("difficulty") or "").strip()
    total_count = int(rank_data.get("total_count") or 0)
    shown_count = int(rank_data.get("shown_count") or len(rank_data.get("items") or []))
    top_rate = rank_data.get("top_rate")
    median_rate = rank_data.get("median_rate")
    items = list(rank_data.get("items") or [])

    rows_h = len(items) * (_RANK_ROW_H + _RANK_ROW_GAP) if items else (_CARD_H + _GAP)
    height = _HEADER_H + _SECTION_H + rows_h + _FOOTER_H
    card = _Card(_WIDTH, height, spec["bg"], scale=2.0)

    # 1. Top Header: Left Win95 Window + Right Iridescent Y2K Glass Banner
    left_box = (_PAD, 16, _HEADER_SPLIT_X, _HEADER_H - 14)
    card.win_window(left_box, "CHUNITHM // RATE RANK", _HEADER_GRAD, title_h=24, body_fill=(252, 251, 255), shadow_offset=5, title_size=12, btn_size=14, title_role="pixel")
    card.sparkle(60, 88, 18, color=(216, 206, 242))
    card.sparkle(60, 88, 11, color=(255, 255, 255))

    ix = 94
    max_w = _HEADER_SPLIT_X - ix - 16
    diff_tag = f" · 仅 {diff_filter}" if diff_filter else ""
    title_str = f"定数 {const_label}  {metric_label}排行{diff_tag}"
    card.text(ix, 52, title_str, 27, color=_INK, bold=True, width=max_w, role="cjk")

    top_val = f"{float(top_rate):.2f}%" if top_rate is not None else "-"
    med_val = f"{float(median_rate):.2f}%" if median_rate is not None else "-"
    card.text(ix, 90, f"指标：{metric_label} ({metric_short})  ·  排序：{order_label} ({order_full})", 16, color=(158, 36, 182), bold=True, width=max_w, role="cjk")
    card.text(ix, 122, f"样本：{total_count} 谱 (展示 Top {shown_count})  ·  榜首 {top_val}  ·  中位数 {med_val}", 14, color=_SOFT, bold=True, width=max_w, role="cjk")
    _draw_pill(card, ix, 154, "SRC // chunirec 日服统计 · 每日 05:00 JST", (236, 230, 252), (96, 56, 168), h=22, size=12, role="tech")

    rx0, ry0, rx1, ry1 = _HEADER_SPLIT_X + 16, 16, _WIDTH - _PAD, _HEADER_H - 14
    card.shadow((rx0, ry0, rx1, ry1), offset=5)
    card.h_gradient_box((rx0, ry0, rx1, ry1), *spec["banner"], alpha=True)
    card.rect((rx0, ry0, rx1, ry1), outline=(255, 255, 255), width=2)
    card.rect((rx0 + 3, ry0 + 3, rx1 - 3, ry1 - 3), outline=(196, 184, 232), width=1)
    card.sparkle(rx0 + 36, ry0 + 36, 12, color=(255, 255, 255))
    card.sparkle(rx1 - 42, ry1 - 36, 15, color=(255, 255, 255))
    card.sparkle(rx1 - 84, ry0 + 32, 8, color=(255, 232, 252))
    card.text(rx0 + 24, ry0 + 18, "OS // RANK.EXE", 11, color=(112, 92, 156), bold=True, role="pixel")
    card.text(rx0 + 24, ry0 + 48, "CHUNITHM", 38, color=_INK, bold=True, width=rx1 - rx0 - 48, role="display")
    card.text(rx0 + 26, ry0 + 102, f"{metric_short} RATE RANKING · {const_label}", 16, color=(92, 74, 142), bold=True, width=rx1 - rx0 - 52, role="tech")
    card.text(rx0 + 26, ry0 + 136, "ACID DREAMCORE EDITION  //  VER 2.0", 10, color=(132, 116, 174), bold=True, role="pixel")

    # 2. Section Bar
    _draw_section_divider(card, _HEADER_H, 1, "SSS / SSS+ RATE RANKING", f"{const_label} · Top {shown_count}", spec["pill"])

    # 3. Ranked Horizontal Mini Win95 Windows
    y = _HEADER_H + _SECTION_H
    resolved_cache = Path(cache_dir) if cache_dir is not None else None
    if not items:
        empty_box = (_PAD, y, _WIDTH - _PAD, y + _CARD_H - 1)
        card.win_window(empty_box, "EMPTY", ((150, 142, 182), (186, 178, 214)), title_h=20, body_fill=(255, 255, 255), shadow_offset=3, title_size=11, btn_size=12)
        card.text(_PAD + 24, y + 54, "该定数区间暂无符合条件的 chunirec 日服统计数据", 18, color=_SOFT, bold=True)
    else:
        for idx, it in enumerate(items):
            cy = y + idx * (_RANK_ROW_H + _RANK_ROW_GAP)
            diff_key = str(it.get("diff") or "MAS").strip().upper()
            d_idx = _RANK_DIFF_INDEX.get(diff_key, 3)
            full_diff, c_left, c_right = _DIFF_BARS["chunithm"][d_idx]
            rank_num = int(it.get("rank") or (idx + 1))

            box = (_PAD, cy, _WIDTH - _PAD, cy + _RANK_ROW_H - 1)
            card.win_window(box, f"{full_diff}  //  RANK #{rank_num}", (c_left, c_right), title_h=_TITLE_H, body_fill=(255, 255, 255), shadow_offset=3, title_size=13, btn_size=14)

            body_y = cy + _TITLE_H
            # Rank badge
            rk_box = (_PAD + 12, body_y + 20, _PAD + 60, body_y + 58)
            if rank_num == 1:
                rk_bg, rk_fg = (255, 224, 118), (132, 72, 0)
            elif rank_num == 2:
                rk_bg, rk_fg = (224, 232, 248), (64, 78, 128)
            elif rank_num == 3:
                rk_bg, rk_fg = (246, 212, 186), (138, 66, 24)
            else:
                rk_bg, rk_fg = (238, 234, 250), (74, 62, 118)
            card.rounded(rk_box, 8, rk_bg, outline=_WIN_SHADE, width=1)
            card.centered_text(rk_box, f"#{rank_num}", 16, color=rk_fg, bold=True, role="display")

            # Square jacket cover
            _draw_rank_cover(card, it, _PAD + 72, body_y + 8, c_left, jacket_map, resolved_cache, catalog)

            # Song title, artist & badges
            tx = _PAD + 154
            info_w = 580
            title = str(it.get("title") or (f"ID {it['song_id']}" if it.get("song_id") else "未知曲目"))
            card.text(tx, body_y + 6, title, 18, color=_INK, bold=True, width=info_w, role="cjk")

            artist = str(it.get("artist") or "未知曲师").strip()
            extra_meta = []
            if it.get("bpm"):
                extra_meta.append(f"BPM {it['bpm']}")
            if it.get("combo"):
                extra_meta.append(f"{it['combo']} notes")
            meta_line = artist if not extra_meta else f"{artist}  ·  {' · '.join(extra_meta)}"
            card.text(tx, body_y + 31, meta_line, 12, color=_SOFT, width=info_w, role="cjk")

            ds_val = it.get("ds")
            ds_txt = f"CONST {float(ds_val):.1f}" if ds_val is not None else "CONST —"
            cw = _draw_pill(card, tx, body_y + 54, ds_txt, (236, 230, 252), (92, 52, 168), h=20, size=11, role="tech")
            v_txt, v_bg, v_fg = _rank_verdict_pill(it.get("verdict", ""))
            _draw_pill(card, tx + cw + 8, body_y + 54, v_txt, v_bg, v_fg, h=20, size=11, role="cjk")

            # Primary rate % + pastel-neon horizontal progress bar
            px0 = tx + info_w + 22
            bar_w = 400
            p_rate = it.get("sss_plus_rate") if metric == "sss_plus" else it.get("sss_rate")
            s_rate = it.get("sss_rate") if metric == "sss_plus" else it.get("sss_plus_rate")
            p_num = float(p_rate) if p_rate is not None else 0.0
            p_str = f"{metric_short}  {p_num:.2f}%" if p_rate is not None else f"{metric_short}  —"
            card.text(px0, body_y + 11, p_str, 22, color=c_left, bold=True, width=bar_w, role="display")

            bar_y0, bar_y1 = body_y + 48, body_y + 62
            card.rounded((px0, bar_y0, px0 + bar_w, bar_y1), 7, (236, 232, 248), outline=(200, 192, 226), width=1)
            fill_w = max(12, int(round(bar_w * max(0.0, min(1.0, p_num / 100.0))))) if p_num > 0 else 0
            if fill_w > 0:
                card.h_gradient_box((px0, bar_y0, px0 + fill_w, bar_y1), c_left, c_right, radius=7)

            # Secondary metrics on the right
            sx = px0 + bar_w + 26
            sw = _WIDTH - _PAD - sx - 14
            s_str = f"{other_short}  {float(s_rate):.2f}%" if s_rate is not None else f"{other_short}  —"
            card.text(sx, body_y + 10, s_str, 15, color=_INK, bold=True, width=sw, role="tech")

            fc_str = f"FC {float(it['fc_rate']):.1f}%" if it.get("fc_rate") is not None else "FC —"
            aj_str = f"AJ {float(it['aj_rate']):.1f}%" if it.get("aj_rate") is not None else "AJ —"
            card.text(sx, body_y + 34, f"{fc_str}  ·  {aj_str}", 13, color=_SOFT, bold=True, width=sw, role="tech")

            players = int(it.get("players") or 0)
            card.text(sx, body_y + 56, f"{players:,} players", 12, color=_SOFT, width=sw, role="tech")

    # 4. Compact Footer
    footer = "Generated by 奶汐 × OTOGE STATS  //  chunirec 日服统计  //  Y2K ACID.OS"
    card.centered_text((_PAD, height - _FOOTER_H + 4, _WIDTH - _PAD, height - 6), footer, 12, color=_SOFT, role="tech")
    target_dir = Path(out_dir) if out_dir else (_PLUGIN_DIR / "tmp_cards")
    return card.save(target_dir, "chuni_rank")


_HELP = (
    ("账号绑定", ((196, 56, 148), (128, 106, 255)), (("/rinbind <卡号>", "绑定 RinNET 卡号 / ExtId；不带参数查看脱敏绑定状态"),)),
    ("舞萌 DX", ((18, 130, 182), (146, 98, 242)), (
        ("/mai", "三服汇总：同谱取最高成绩，B35 旧曲 + B15 新曲"),
        ("/mai lx · /mai df · /mai rin", "依次为落雪、水鱼、RinNET 单服查询"),
        ("/maiinfo <曲名/别名/ID>", "生成舞萌单曲定数、物量与谱师信息卡"),
    )),
    ("中二节奏", ((108, 99, 255), (235, 92, 210)), (
        ("/chu", "三服汇总全曲 Top 30（不计新歌榜）"),
        ("/chu lx · /chu df · /chu rin", "落雪、水鱼、RinNET 单服：旧曲榜（B30）＋新歌榜（N20）"),
        ("/chuinfo <曲名/别名/ID>", "生成中二单曲定数、鸟率/鸟加率与物量信息卡"),
        ("/鸟率 <定数> [最高|最低] [数量]", "中二日服鸟率（SSS）排行，支持 14.7 / 14+ / 14.7-14.9"),
        ("/鸟加率 <定数> [最高|最低] [数量]", "中二日服鸟加率（SSS+）排行，支持难度过滤 exp/mas/ult"),
        ("/churank <定数> [sss|sss+] [高|低] [数量]", "中二日服鸟率/鸟加率排行英文别名"),
    )),
    ("音击 O.N.G.E.K.I.", ((214, 52, 118), (148, 86, 232)), (
        ("/geki", "RinNET Re:Fresh B110：B50 + N10 + P50"),
        ("/gekiinfo <曲名/别名/ID>", "生成音击单曲定数、物量与 BELL 信息卡"),
    )),
    ("更多街机音游 · 单曲查询", ((36, 111, 193), (192, 48, 143)), (
        ("/sdvxinfo <曲名/别名/ID>", "Sound Voltex：谱面等级、收录地区"),
        ("/jbinfo <曲名/别名/ID>", "jubeat：区分 STD 与 [2] 谱面"),
        ("/gcinfo <曲名/别名/ID>", "Groove Coaster：谱面等级与收录版本"),
        ("/taikoinfo <曲名/别名/ID>", "太鼓达人：星级、最大连击、最大密度与分歧"),
        ("/iidxinfo <曲名/别名/ID>", "beatmania IIDX：SP / DP 等级、物量与定级"),
    )),
    ("帮助与管理", ((62, 128, 218), (132, 82, 224)), (
        ("/音游帮助", "生成音游统计信息指令帮助图"),
        ("/refresh", "管理员刷新曲库与全量曲绘（曲绘同步开启时）"),
    )),
    ("AI 聊天查询", ((168, 56, 210), (242, 92, 178)), (("直接跟奶汐对话", "问奶汐「XX是什么歌」直出查歌卡；未指定时查八游，命中多款则合为一张图"),)),
)


def render_help_card(out_dir: Path) -> Path:
    width = _WIDTH
    header_h = 118
    height = header_h + sum(62 + 38 * len(entries) for _, _, entries in _HELP) + 52
    card = _Card(width, height, "bg_chuni.jpg", scale=2.0)

    card.win_window((24, 16, width - 24, header_h - 14), "HELP.EXE — 音游统计信息 · 指令帮助", _HEADER_GRAD, title_h=24, body_fill=(252, 251, 255), shadow_offset=4, title_size=12, btn_size=14, title_role="pixel")
    card.sparkle(52, 70, 12, color=(192, 168, 240))
    card.text(78, 50, "音游统计信息 · 指令手册", 24, color=_INK, bold=True, role="cjk")
    card.text(78, 80, "astrbot_plugin_otoge_stats  |  八游查歌 · 三游查分", 14, color=_SOFT, bold=True, role="tech")

    y = header_h
    for title, grad_colors, entries in _HELP:
        group_h = 48 + 38 * len(entries)
        card.win_window((24, y, width - 24, y + group_h), title, grad_colors, title_h=22, body_fill=(255, 255, 255), shadow_offset=3, title_size=12, btn_size=13, title_role="cjk")
        for i, (command, description) in enumerate(entries):
            ty = y + 34 + i * 38
            _draw_pill(card, 40, ty - 2, command, (238, 232, 252), (92, 48, 162), w=366, h=26, size=13, role="tech")
            card.text(424, ty + 2, description, 16, color=_INK, width=width - 464, role="cjk")
        y += group_h + 14

    card.centered_text((24, height - 38, width - 24, height - 10), "落雪 / 水鱼按 QQ 自动匹配，RinNET 需先 /rinbind 绑定  //  Y2K ACID.OS", 13, color=_SOFT, role="tech")
    return card.save(out_dir, "help")
