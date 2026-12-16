# -*- coding: utf-8 -*-
"""core.render 中二排行榜长图渲染与通用渲染工具单元测试。"""

from __future__ import annotations

import math
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from PIL import Image, ImageChops, ImageFont

from core import board_render
from core.render import (
    _CHUNI_DIFF_THEMES,
    _DIFF_THEMES,
    _FULL_PAD,
    _FULL_WIDTH,
    _RISO_INK,
    _RISO_PAPER,
    _chuni_diff_pill_color,
    _chuni_diff_theme,
    _diff_theme,
    _get_font,
    _text_width,
    _truncate_text,
    render_chuni_rank_card,
)


class TestRender(unittest.TestCase):
    def test_card_hidpi_primitives_at_fractional_scale(self):
        white = (255, 255, 255, 255)
        with patch.object(board_render, "_build_background", side_effect=lambda w, h, _: Image.new("RGBA", (w, h), white)) as bg:
            card = board_render._Card(101, 51, scale=1.5)
            bg.assert_called_once_with(152, 76, "bg_chuni.jpg")
            self.assertEqual((card.logical_w, card.logical_h, card.image.size), (101, 51, (152, 76)))
            self.assertEqual(board_render._Card(10, 10, scale=0.5).scale, 1.0)

        font = card._font(20, role="display")
        self.assertIsInstance(font, ImageFont.FreeTypeFont)
        self.assertEqual(font.size, 30)
        self.assertAlmostEqual(card.text_width("123", 20, role="display"), font.getlength("123") / 1.5)
        self.assertAlmostEqual(card.text_bbox_height("123", 20, role="display"),
                               (font.getbbox("123")[3] - font.getbbox("123")[1]) / 1.5)
        card.centered_text((20, 0, 80, 30), "123", 20, color=(0, 0, 0), role="display")
        ink = ImageChops.difference(card.image.convert("RGB"), Image.new("RGB", card.image.size, "white"))
        x0, y0, x1, y1 = ink.getbbox()
        self.assertAlmostEqual((x0 + x1) / 2, 75, delta=2)
        self.assertAlmostEqual((y0 + y1) / 2, 22.5, delta=2)

        box = (1, 31, 10, 40)
        px0, py0, px1, py1 = card.sbox(box)
        card.paste_image(Image.new("RGB", (4, 6), "red"), box, mask=Image.new("L", (2, 3), 255))
        self.assertEqual(card.image.getpixel((px0, py0)), (255, 0, 0, 255))
        self.assertEqual(card.image.getpixel((px1 - 1, py1 - 1)), (255, 0, 0, 255))
        self.assertEqual(card.image.getpixel((px1, py0)), white)
        card.line([(20, 40), (30, 40)], fill="black", width=2)
        self.assertEqual(sum(card.image.getpixel((35, y)) != white for y in range(57, 64)), 3)

    def test_truncate_text_never_cuts_when_fits(self) -> None:
        font = _get_font(20)
        long_text = "这是一段用于测试截断的曲名" * 4
        width = _text_width(font, long_text) + 20
        self.assertEqual(_truncate_text(long_text, font, width), long_text)
        self.assertNotIn("…", _truncate_text(long_text, font, width))

    def test_truncate_text_adds_ellipsis_when_too_wide(self) -> None:
        font = _get_font(20)
        long_text = "超长曲名" * 30
        cut = _truncate_text(long_text, font, 120)
        self.assertTrue(cut.endswith("…"))
        self.assertLessEqual(_text_width(font, cut), 120)

    def test_text_width_matches_font_metrics(self) -> None:
        font = _get_font(18, bold=True)
        self.assertGreater(_text_width(font, "PANDORA PARADOXXX"), 0)
        self.assertGreater(_text_width(font, "chunithm"), _text_width(font, "ch"))

    def test_chuni_diff_themes_and_rank_card_colors(self) -> None:
        aliases = [
            ("REM", "REM"),
            ("Re:MASTER", "REM"),
            ("Re:Master", "REM"),
            ("ReMASTER", "REM"),
            ("Re:MASTER 14.7", "REM"),
            ("ULT", "ULT"),
            ("ULTIMA", "ULT"),
            ("ultima", "ULT"),
            ("ULT 14.8", "ULT"),
            ("MAS", "MAS"),
            ("MASTER", "MAS"),
            ("Master 14.5", "MAS"),
            ("EXP", "EXP"),
            ("EXPERT", "EXP"),
            ("Expert 13.5", "EXP"),
            ("ADV", "ADV"),
            ("ADVANCED", "ADV"),
            ("BAS", "BAS"),
            ("BASIC", "BAS"),
            ("UNKNOWN", "MAS"),
            ("", "MAS"),
        ]
        for raw, expected in aliases:
            theme = _diff_theme(raw)
            self.assertEqual(theme, _DIFF_THEMES[expected])
            self.assertEqual(_chuni_diff_theme(raw), _CHUNI_DIFF_THEMES[expected])
            self.assertEqual(_chuni_diff_pill_color(raw), _DIFF_THEMES[expected]["pill"])

        self.assertEqual(_diff_theme("REM")["pill_text"], (98, 66, 146))
        self.assertEqual(_diff_theme("ADV")["pill_text"], _RISO_INK)
        for key in ("ULT", "MAS", "EXP", "BAS"):
            self.assertEqual(_diff_theme(key)["pill_text"], (255, 255, 255))

        diffs = ["REM", "ULT", "MAS", "EXP", "ADV", "BAS"]
        items = [
            {
                "rank": i + 1,
                "song_id": 2000 + i,
                "title": f"Song {d}",
                "artist": "Tester",
                "bpm": 180,
                "diff": d,
                "ds": 13.0 + i * 0.4,
                "combo": 1000 + i * 100,
                "players": 5000,
                "sss_plus_rate": 30.0 - i,
                "sss_rate": 60.0 - i,
                "aj_rate": 5.0,
                "fc_rate": 15.0,
                "verdict": "雅迪" if i % 2 == 0 else "诈称",
            }
            for i, d in enumerate(diffs)
        ]
        rank_data = {
            "constant_label": "13.0–15.0",
            "metric": "sss_plus",
            "metric_label": "鸟加率",
            "order": "desc",
            "order_label": "从高到低 · 雅迪向",
            "difficulty": "",
            "total_count": 6,
            "shown_count": 6,
            "top_rate": 30.0,
            "median_rate": 28.0,
            "items": items,
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = render_chuni_rank_card(rank_data, out_dir=Path(tmpdir))
            self.assertTrue(out_path.exists())
            with Image.open(out_path) as img:
                self.assertEqual(img.size, (3120, 2 * (302 + 6 * 114)))
                self.assertEqual(img.format, "PNG")

    def test_render_chuni_rank_card_y2k(self) -> None:
        from unittest.mock import patch
        from core import board_render
        from core.jackets import arcade_jacket_path

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            jacket = tmp / "1001.png"
            Image.new("RGB", (128, 128), (255, 72, 176)).save(jacket, format="PNG")
            cache_dir = tmp / "cache"
            arcade_cov = arcade_jacket_path(cache_dir, "chunithm", "1002.png")
            arcade_cov.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (128, 128), (36, 210, 198)).save(arcade_cov, format="PNG")
            catalog = {"chunithm": [{"id": 9999, "image_name": "1002.png"}]}

            for order, metric in (("desc", "sss_plus"), ("asc", "sss")):
                rank_data = {
                    "constant_label": "14.5–14.9",
                    "metric": metric,
                    "metric_label": "鸟加率" if metric == "sss_plus" else "鸟率",
                    "order": order,
                    "order_label": "从高到低 · 雅迪向" if order == "desc" else "从低到高 · 诈称向",
                    "difficulty": "",
                    "total_count": 42,
                    "shown_count": 2,
                    "top_rate": 48.20,
                    "median_rate": 24.50,
                    "items": [
                        {
                            "rank": 1,
                            "song_id": 1001,
                            "title": "Sample Yadi Song",
                            "artist": "ComposerA",
                            "bpm": 185,
                            "diff": "MAS",
                            "ds": 14.7,
                            "combo": 1350,
                            "players": 6500,
                            "sss_plus_rate": 48.20,
                            "sss_rate": 75.30,
                            "aj_rate": 9.4,
                            "fc_rate": 22.1,
                            "verdict": "雅迪",
                        },
                        {
                            "rank": 2,
                            "song_id": 9999,
                            "title": "Sample Zhacheng Song",
                            "artist": "ComposerB",
                            "bpm": 210,
                            "diff": "ULT",
                            "ds": 14.9,
                            "combo": 1720,
                            "players": 3100,
                            "sss_plus_rate": 11.40,
                            "sss_rate": 36.80,
                            "aj_rate": 0.9,
                            "fc_rate": 3.8,
                            "verdict": "诈称",
                        },
                    ],
                }
                out_path = render_chuni_rank_card(
                    rank_data, out_dir=tmp, jacket_map={1001: jacket}, cache_dir=cache_dir, catalog=catalog
                )
                self.assertTrue(out_path.exists())
                self.assertTrue(out_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
                with Image.open(out_path) as img:
                    w, h = img.size
                    self.assertEqual(w, 3120)
                    self.assertEqual(h, 1060)

            # 缺失 bg_chuni.jpg 时程序化酸核网格背景回退仍可正常渲染
            with patch.object(board_render, "_ASSETS_DIR", tmp / "missing_assets"):
                empty_path = render_chuni_rank_card(
                    {"constant_label": "14.9", "metric": "sss", "order": "desc", "items": []},
                    out_dir=tmp,
                )
                self.assertTrue(empty_path.exists())
                with Image.open(empty_path) as img:
                    self.assertEqual(img.size, (3120, 928))

    def test_rank_card_pill_no_false_ellipsis(self) -> None:
        f_rev_pill = _get_font(22, bold=True)
        inner = _FULL_WIDTH - _FULL_PAD * 2
        for title in ("中二节奏 B30+N20 排行", "鸟加率 14.5–14.9 排行榜"):
            rp_txt_w = _text_width(f_rev_pill, title)
            rp_pill_w = min(inner - 40, math.ceil(rp_txt_w) + 40)
            self.assertLessEqual(rp_txt_w, rp_pill_w - 32)
            drawn = (
                _truncate_text(title, f_rev_pill, rp_pill_w - 32)
                if rp_txt_w > rp_pill_w - 32
                else title
            )
            self.assertEqual(drawn, title)
            self.assertNotIn("…", drawn)

    def test_multirole_fonts_and_cmap_fallback(self) -> None:
        from core.render import _font_codepoints, _split_font_runs

        f_disp = _get_font(20, bold=True, role="display")
        f_pix = _get_font(12, bold=True, role="pixel")
        f_tech = _get_font(12, bold=True, role="tech")
        f_cjk = _get_font(14, bold=True, role="cjk")
        for f in (f_disp, f_pix, f_tech, f_cjk):
            self.assertIsNotNone(f)
        cps_cjk = _font_codepoints(f_cjk)
        if cps_cjk is not None:
            for ch in "業儚燿弐→★·♪":
                self.assertIn(ord(ch), cps_cjk)
        runs = _split_font_runs("13.8 → 310 儚きもの", f_disp, f_cjk)
        self.assertGreaterEqual(len(runs), 2)

        # cjk 混排路由：ASCII/拉丁字母与空格整段走 Inter，不逐字拆分
        self.assertEqual(Path(str(getattr(f_tech, "path", ""))).name, "Inter-Bold.ttf")
        ascii_runs = _split_font_runs("Everlasting Liberty", f_cjk, ascii_font=f_tech)
        self.assertEqual(len(ascii_runs), 1)
        self.assertEqual(ascii_runs[0][0], "Everlasting Liberty")
        self.assertIs(ascii_runs[0][1], f_tech)

        mixed_runs = _split_font_runs("無敵We are one!!", f_cjk, ascii_font=f_tech)
        self.assertEqual([(t, Path(str(getattr(f, "path", ""))).name) for t, f in mixed_runs], [
            ("無敵", "LXGWNeoXiHeiPlus.ttf"),
            ("We are one!!", "Inter-Bold.ttf"),
        ])

        # 单 run 纯 ASCII 同样应用 primary_ascent - run_ascent 基线补偿
        from unittest.mock import patch
        from PIL import Image, ImageDraw
        from core import render as cr
        f16_cjk = _get_font(16, bold=True, role="cjk")
        f16_tech = _get_font(16, bold=True, role="tech")
        expected_y = 10 + (f16_cjk.getmetrics()[0] - f16_tech.getmetrics()[0])
        dummy_draw = ImageDraw.Draw(Image.new("RGB", (200, 40)))
        with patch.object(cr, "_draw_text") as mock_draw:
            cr._draw_mixed_text(dummy_draw, (10, 10), "IMAWANOKIWA", f16_cjk, (0, 0, 0), bold=True, ascii_font=f16_tech)
            mock_draw.assert_called_once()
            self.assertEqual(mock_draw.call_args.args[1], (10, expected_y))

    def test_variable_font_failure_falls_back_and_malformed_cmap_safe(self) -> None:
        import struct
        from unittest.mock import patch
        from core import render as cr

        # 1. 变体轴设置失败时必须拒绝可变字体并回落到静态候选
        cr._load_font.cache_clear()
        with patch.object(cr, "_ROLE_CANDIDATES", {
            ("display", True): [
                (str(cr._FONTS_DIR / "Oxanium-Bold.ttf"), 700),
                (str(cr._FONTS_DIR / "Inter-Bold.ttf"), None),
            ],
        }), patch("PIL.ImageFont.FreeTypeFont.set_variation_by_axes", side_effect=OSError("no var")):
            f = cr._get_font(20, bold=True, role="display")
            self.assertEqual(Path(str(getattr(f, "path", ""))).name, "Inter-Bold.ttf")
        cr._load_font.cache_clear()

        # 2. 畸形/越界 format 12 cmap 不崩溃且不爆内存
        with tempfile.TemporaryDirectory() as tmp:
            bad_ttf = Path(tmp) / "bad_cmap.ttf"
            # 1 table: cmap at offset 28
            header = struct.pack(">IHHHH", 0x00010000, 1, 16, 0, 0)
            cmap_sub = struct.pack(">HH", 0, 1) + struct.pack(">HHI", 3, 10, 12) + struct.pack(">HHIIIIII", 12, 0, 28, 0, 1, 0, 0xFFFFFFFF, 1)
            rec = b"cmap" + struct.pack(">III", 0, 28, len(cmap_sub))
            bad_ttf.write_bytes(header + rec + cmap_sub)
            cps = cr._parse_ttf_cmap(str(bad_ttf), 0)
            self.assertIsNotNone(cps)
            self.assertLessEqual(len(cps), cr._MAX_CMAP_CODEPOINTS)
            self.assertNotIn(0x110000, cps)

            # 3. sub_len 过短的 format 12 / 4 子表与 cmap_len < 4 必须被跳过或返回 None
            short_cmap = Path(tmp) / "short_cmap.ttf"
            rec_short = b"cmap" + struct.pack(">III", 0, 28, 3)
            short_cmap.write_bytes(header + rec_short + b"\x00\x00\x00")
            self.assertIsNone(cr._parse_ttf_cmap(str(short_cmap), 0))


if __name__ == "__main__":
    unittest.main()
