# -*- coding: utf-8 -*-
"""三游 Y2K 单曲查歌卡片、解析器与指令/自然语言触发单元测试。"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from PIL import Image

from core import board_render, render, song_info_render
from core.jackets import arcade_jacket_path
from core.song_info import parse_what_song_query, resolve_song_info_cards
from core.song_info_render import render_song_info_card, render_song_info_composite
if __package__:
    from .test_main import _StubEvent, _load_plugin_main
else:
    from test_main import _StubEvent, _load_plugin_main

_PNG = b"\x89PNG\r\n\x1a\n"


def _sample_catalog() -> dict:
    return {
        "maimai": [
            {
                "game": "maimai",
                "id": 834,
                "arcade_id": "834",
                "title": "PANDORA PARADOXXX",
                "norm_title": "pandoraparadoxxx",
                "artist": "削除",
                "category": "maimai",
                "version": "FESTiVAL",
                "bpm": 150.0,
                "release_date": "2018-09-18",
                "image_name": "pandora.png",
                "aliases": ["潘多拉", "白潘", "潘"],
                "jp_only": False,
                "charts": [
                    {
                        "type": "standard",
                        "difficulty": 0,
                        "difficulty_name": "BASIC",
                        "level": "6",
                        "level_value": 6.0,
                        "jp_constant": 6.0,
                        "note_designer": "-",
                        "notes": {"total": 200, "tap": 150, "hold": 20, "slide": 20, "touch": 0, "break": 10},
                    },
                    {
                        "type": "standard",
                        "difficulty": 3,
                        "difficulty_name": "MASTER",
                        "level": "14",
                        "level_value": 14.3,
                        "jp_constant": 14.4,
                        "note_designer": "mai-Star",
                        "notes": {"total": 1050, "tap": 720, "hold": 80, "slide": 190, "touch": 0, "break": 60},
                    },
                    {
                        "type": "standard",
                        "difficulty": 4,
                        "difficulty_name": "Re:MASTER",
                        "level": "15",
                        "level_value": 15.0,
                        "jp_constant": 15.0,
                        "note_designer": "合作",
                        "notes": {"total": 1358, "tap": 888, "hold": 120, "slide": 240, "touch": 0, "break": 110},
                    },
                ],
            },
            {
                "game": "maimai",
                "id": 11451,
                "arcade_id": "11451",
                "title": "Dual Chart Song",
                "norm_title": "dualchartsong",
                "artist": "Test Artist",
                "category": "POPS&アニメ",
                "version": "PRiSM",
                "bpm": 180,
                "release_date": "2024-01-01",
                "image_name": "dual.png",
                "aliases": ["双谱测试"],
                "jp_only": False,
                "charts": [
                    {
                        "type": "dx",
                        "difficulty": 3,
                        "difficulty_name": "MASTER",
                        "level": "13+",
                        "level_value": 13.8,
                        "jp_constant": 13.7,
                        "note_designer": "DX谱师",
                        "notes": {"total": 820, "tap": 500, "hold": 80, "slide": 120, "touch": 90, "break": 30},
                    },
                    {
                        "type": "standard",
                        "difficulty": 3,
                        "difficulty_name": "MASTER",
                        "level": "13",
                        "level_value": 13.5,
                        "jp_constant": 13.5,
                        "note_designer": "SD谱师",
                        "notes": {"total": 750, "tap": 520, "hold": 70, "slide": 130, "touch": 0, "break": 30},
                    },
                ],
            },
        ],
        "chunithm": [
            {
                "game": "chunithm",
                "id": 188,
                "arcade_id": "188",
                "title": "Genesis",
                "norm_title": "genesis",
                "artist": "Morrigan feat.Lily",
                "category": "ORIGINAL",
                "version": "PLUS",
                "bpm": 150.0,
                "release_date": "2016-03-03",
                "image_name": "genesis.png",
                "aliases": ["创世纪", "吉他姐"],
                "jp_only": False,
                "charts": [
                    {
                        "difficulty": 0,
                        "difficulty_name": "BASIC",
                        "level": "3",
                        "level_value": 3.0,
                        "jp_constant": 3.0,
                        "note_designer": "",
                        "notes": {"total": 342, "tap": 139, "hold": 73, "slide": 48, "air": 82, "flick": None},
                    },
                    {
                        "difficulty": 1,
                        "difficulty_name": "ADVANCED",
                        "level": "5",
                        "level_value": 5.0,
                        "jp_constant": 5.0,
                        "note_designer": "",
                        "notes": {"total": 671, "tap": 213, "hold": 99, "slide": 171, "air": 188, "flick": None},
                    },
                    {
                        "difficulty": 2,
                        "difficulty_name": "EXPERT",
                        "level": "10",
                        "level_value": 10.0,
                        "jp_constant": 10.0,
                        "note_designer": "Revo@LC",
                        "notes": {"total": 1045, "tap": 336, "hold": 120, "slide": 304, "air": 285, "flick": None},
                    },
                    {
                        "difficulty": 3,
                        "difficulty_name": "MASTER",
                        "level": "14+",
                        "level_value": 14.5,
                        "jp_constant": 14.5,
                        "note_designer": "Jack",
                        "notes": {"total": 1393, "tap": 912, "hold": 161, "slide": 64, "air": 228, "flick": 28},
                        "chunirec": {"sss_pct": 59.8, "sss_plus_pct": 41.9, "aj_pct": 12.1, "fc_pct": 20.5, "players": 1200},
                    },
                ],
            },
            {
                "game": "chunithm",
                "id": 999,
                "arcade_id": "999",
                "title": "LAMIA",
                "norm_title": "lamia",
                "artist": "BlackY",
                "category": "ORIGINAL",
                "version": "SUN",
                "bpm": 200,
                "release_date": "2023-05-01",
                "image_name": "lamia_chu.png",
                "aliases": ["拉米亚"],
                "jp_only": False,
                "charts": [
                    {
                        "difficulty": 3,
                        "difficulty_name": "MASTER",
                        "level": "15",
                        "level_value": 15.2,
                        "jp_constant": 15.3,
                        "note_designer": "Jack",
                        "notes": {"total": 2000, "tap": 1100, "hold": 200, "slide": 300, "air": 300, "flick": 100},
                    },
                    {
                        "difficulty": 4,
                        "difficulty_name": "ULTIMA",
                        "level": "15+",
                        "level_value": 15.5,
                        "jp_constant": 15.5,
                        "note_designer": "ULT",
                        "notes": {"total": 2400, "tap": 1300, "hold": 250, "slide": 350, "air": 350, "flick": 150},
                    },
                ],
            },
        ],
        "ongeki": [
            {
                "game": "ongeki",
                "id": 501,
                "arcade_id": "501",
                "title": "LAMIA",
                "norm_title": "lamia",
                "artist": "BlackY",
                "category": "ORIGINAL",
                "version": "bright",
                "bpm": 200,
                "release_date": "2021-10-21",
                "image_name": "lamia_geki.png",
                "aliases": ["拉米亚"],
                "jp_only": True,
                "charts": [
                    {"difficulty": 0, "difficulty_name": "BASIC", "level": "4", "jp_constant": 4.0, "note_designer": "-", "notes": {"total": 210}, "bells": 50},
                    {"difficulty": 1, "difficulty_name": "ADVANCED", "level": "8", "jp_constant": 8.0, "note_designer": "-", "notes": {"total": 430}, "bells": 75},
                    {"difficulty": 2, "difficulty_name": "EXPERT", "level": "12", "jp_constant": 12.2, "note_designer": "谱师A", "notes": {"total": 860}, "bells": 100},
                    {"difficulty": 3, "difficulty_name": "MASTER", "level": "14+", "jp_constant": 14.9, "note_designer": "谱师B", "notes": {"total": 1420}, "bells": 120},
                ],
            },
            {
                "game": "ongeki",
                "id": 502,
                "arcade_id": "502",
                "title": "(LUN) LAMIA",
                "norm_title": "lunlamia",
                "artist": "BlackY",
                "category": "ORIGINAL",
                "version": "bright MEMORY",
                "bpm": 200,
                "release_date": "2022-03-03",
                "image_name": "lamia_geki.png",
                "aliases": [],
                "jp_only": True,
                "charts": [
                    {"difficulty": 4, "difficulty_name": "LUNATIC", "level": "15+", "jp_constant": 15.4, "note_designer": "LUN谱师", "notes": {"total": 1950}, "bells": 150, "is_lunatic": True},
                ],
            },
            {
                "game": "ongeki",
                "id": 777,
                "arcade_id": "777",
                "title": "April Fool Song",
                "norm_title": "aprilfoolsong",
                "artist": "Fool",
                "category": "VARIETY",
                "version": "Re:Fresh",
                "bpm": 120,
                "release_date": "2025-04-01",
                "image_name": "",
                "aliases": [],
                "jp_only": True,
                "charts": [
                    {"difficulty": 4, "difficulty_name": "LUNATIC", "level": "0", "jp_constant": 0.0, "note_designer": "愚人节", "notes": {"total": 100}, "bells": 0, "is_lunatic": True},
                ],
            },
        ],
    }


class TestSongInfoParser(unittest.TestCase):
    def test_parse_basic_and_polite_prefixes(self):
        self.assertEqual(parse_what_song_query("提亚马特是什么歌"), ("提亚马特", None))
        self.assertEqual(parse_what_song_query("Genesis是什么歌？"), ("Genesis", None))
        self.assertEqual(parse_what_song_query("拉米亚是啥歌！"), ("拉米亚", None))
        self.assertEqual(parse_what_song_query("潘多拉是哪首歌~"), ("潘多拉", None))
        self.assertEqual(parse_what_song_query("请问一下《Genesis》是什么歌？"), ("Genesis", None))
        self.assertEqual(parse_what_song_query("帮我查下 提亚马特是什么歌呀？"), ("提亚马特", None))

    def test_parse_game_specifiers(self):
        cases = (
            ("舞萌 潘多拉是什么歌", ("潘多拉", "maimai")),
            ("舞萌的潘多拉是什么歌", ("潘多拉", "maimai")),
            ("潘多拉在舞萌是什么歌", ("潘多拉", "maimai")),
            ("maimai 潘多拉是什么歌", ("潘多拉", "maimai")),
            ("mai 潘多拉是什么歌", ("潘多拉", "maimai")),
            ("中二 永恒自由是什么歌", ("永恒自由", "chunithm")),
            ("中二节奏的永恒自由是什么歌", ("永恒自由", "chunithm")),
            ("永恒自由在中二是什么歌", ("永恒自由", "chunithm")),
            ("chuni 永恒自由是什么歌", ("永恒自由", "chunithm")),
            ("chu 永恒自由是什么歌", ("永恒自由", "chunithm")),
            ("音击 拉米亚是什么歌", ("拉米亚", "ongeki")),
            ("音击的拉米亚是什么歌", ("拉米亚", "ongeki")),
            ("拉米亚在音击是什么歌", ("拉米亚", "ongeki")),
            ("ongeki 拉米亚是什么歌", ("拉米亚", "ongeki")),
            ("geki 拉米亚是什么歌", ("拉米亚", "ongeki")),
            ("maiden是什么歌", ("maiden", None)),
            ("中二病是什么歌", ("中二病", None)),
            ("maimaiちゃんのテーマ是什么歌", ("maimaiちゃんのテーマ", None)),
            ("舞萌之歌是什么歌", ("舞萌之歌", None)),
            ("chu♡chu是什么歌", ("chu♡chu", None)),
            ("舞萌 DX 潘多拉是什么歌", ("潘多拉", "maimai")),
            ("舞萌：潘多拉是什么歌", ("潘多拉", "maimai")),
            ("在舞萌里，潘多拉是什么歌", ("潘多拉", "maimai")),
            ("舞萌：的士是什么歌", ("的士", "maimai")),
            ("舞萌 的士是什么歌", ("的士", "maimai")),
            ("中二中心是什么歌", ("中二中心", None)),
            ("PANDORA PARADOXXX是什么歌？（舞萌）", ("PANDORA PARADOXXX", "maimai")),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(parse_what_song_query(text), expected)

    def test_parse_stopwords_and_non_queries(self):
        for bad in (
            "",
            "这",
            "这是什么歌",
            "那是什么歌",
            "它是啥歌",
            "这个是什么歌",
            "那个是什么歌",
            "这首歌是什么歌",
            "bgm是什么歌",
            "BGM是什么歌",
            "背景音乐是什么歌",
            "刚才那个是什么歌",
            "她唱的是什么歌",
            "他唱的是啥歌",
            "上面那个是什么歌",
            "下面那个是什么歌",
            "里面那个是什么歌",
            "什么是什么歌",
            "今天晚饭吃什么",
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(parse_what_song_query(bad))


class TestSongInfoResolver(unittest.TestCase):
    def test_cross_game_hit_order(self):
        cat = _sample_catalog()
        cards = resolve_song_info_cards(cat, "拉米亚", game=None, strict=True)
        self.assertEqual([c["game"] for c in cards], ["chunithm", "ongeki"])
        self.assertTrue(cards[0]["has_ultima"])
        self.assertTrue(cards[1]["has_lunatic"])
        self.assertEqual([ch["difficulty"] for ch in cards[1]["charts"]], [0, 1, 2, 3, 4])

    def test_ongeki_lunatic_reverse_merge(self):
        cat = _sample_catalog()
        cards = resolve_song_info_cards(cat, "(LUN) LAMIA", game="ongeki", strict=False)
        self.assertEqual(len(cards), 1)
        card = cards[0]
        self.assertEqual(card["title"], "LAMIA")
        self.assertEqual(card["id"], 501)
        self.assertEqual([ch["difficulty"] for ch in card["charts"]], [0, 1, 2, 3, 4])

    def test_maimai_dual_chart_sorting_and_fields(self):
        cat = _sample_catalog()
        cards = resolve_song_info_cards(cat, "Dual Chart Song", game="maimai", strict=False)
        self.assertEqual(len(cards), 1)
        card = cards[0]
        self.assertTrue(card["has_sd"] and card["has_dx"])
        self.assertEqual([ch["type"] for ch in card["charts"]], ["standard", "dx"])
        self.assertEqual(card["charts"][1]["cn_const"], 13.8)
        self.assertEqual(card["charts"][1]["jp_const"], 13.7)

    def test_strict_fuzzy_threshold(self):
        cat = _sample_catalog()
        # 短词 <4 字符在 strict=True 下不允许子串模糊命中
        self.assertEqual(resolve_song_info_cards(cat, "Gen", game=None, strict=True), [])
        # >=4 字符且无精确命中时允许高置信度包含匹配
        cards = resolve_song_info_cards(cat, "PANDORA", game="maimai", strict=True)
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["id"], 834)
        # strict=False 时短词允许模糊命中
        cards_loose = resolve_song_info_cards(cat, "Gen", game="chunithm", strict=False)
        self.assertEqual(len(cards_loose), 1)

    def test_maimai_duplicate_chart_dedup(self):
        cat = _sample_catalog()
        cat["maimai"][0]["charts"].append(
            {
                "type": "standard",
                "difficulty": 3,
                "difficulty_name": "MASTER",
                "level": "14",
                "level_value": None,
                "jp_constant": None,
                "note_designer": "",
                "notes": {},
            }
        )
        card = resolve_song_info_cards(cat, "PANDORA PARADOXXX", game="maimai")[0]
        mas_charts = [c for c in card["charts"] if c["type"] == "standard" and c["difficulty"] == 3]
        self.assertEqual(len(mas_charts), 1)
        self.assertEqual(mas_charts[0]["cn_const"], 14.3)

    def test_ongeki_lunatic_artist_disambiguation(self):
        cat = _sample_catalog()
        cat["ongeki"].append(
            {
                "game": "ongeki",
                "id": 503,
                "arcade_id": "503",
                "title": "(LUN) LAMIA",
                "norm_title": "lunlamia",
                "artist": "Black-Y",
                "category": "ORIGINAL",
                "version": "bright MEMORY",
                "bpm": 200,
                "release_date": "2022-03-03",
                "image_name": "",
                "aliases": [],
                "jp_only": True,
                "charts": [
                    {"difficulty": 4, "difficulty_name": "LUNATIC", "level": "15+", "jp_constant": 15.9, "note_designer": "误匹配", "notes": {"total": 2000}, "bells": 100, "is_lunatic": True},
                ],
            }
        )
        # 移除正确 BlackY 的 LUN 条目，验证 Black-Y 不会被误合并到 BlackY 上
        cat["ongeki"] = [s for s in cat["ongeki"] if s["id"] != 502]
        card = resolve_song_info_cards(cat, "LAMIA", game="ongeki")[0]
        self.assertFalse(card["has_lunatic"])
        self.assertEqual([c["difficulty"] for c in card["charts"]], [0, 1, 2, 3])


class TestSongInfoRendering(unittest.TestCase):
    def _check_png(self, path: Path):
        self.assertEqual(path.suffix, ".png")
        self.assertEqual(path.read_bytes()[:8], _PNG)
        with Image.open(path) as img:
            self.assertEqual(img.format, "PNG")
            self.assertEqual(img.size[0], 2880)
            self.assertGreaterEqual(img.size[1], 1000)
            img.verify()

    def test_render_all_three_games_and_help_card(self):
        self.assertIs(render.render_song_info_card, render_song_info_card)
        cat = _sample_catalog()
        with tempfile.TemporaryDirectory() as tmp:
            cache, out = Path(tmp) / "cache", Path(tmp) / "out"
            cover = arcade_jacket_path(cache, "chunithm", "genesis.png")
            cover.parent.mkdir(parents=True)
            Image.new("RGB", (128, 128), (110, 90, 220)).save(cover)

            drawn: list[str] = []
            orig = board_render._Card.text
            orig_centered = board_render._Card.centered_text

            def track(card, x, y, value, *args, **kwargs):
                drawn.append(str(value))
                orig(card, x, y, value, *args, **kwargs)

            def track_centered(card, box, value, *args, **kwargs):
                drawn.append(str(value))
                orig_centered(card, box, value, *args, **kwargs)

            with patch.object(board_render._Card, "text", track), \
                    patch.object(board_render._Card, "centered_text", track_centered):
                chu = resolve_song_info_cards(cat, "Genesis", game="chunithm")[0]
                p_chu = render_song_info_card(chu, out, cache, cat)
                self._check_png(p_chu)
                with Image.open(p_chu) as img:
                    self.assertEqual(img.getpixel((110, 124)), (110, 90, 220))
                    self.assertEqual(img.getpixel((661, 675)), (110, 90, 220))
                    self.assertNotEqual(img.getpixel((662, 675)), (110, 90, 220))
                    self.assertNotEqual(img.getpixel((661, 676)), (110, 90, 220))

                mai = resolve_song_info_cards(cat, "PANDORA PARADOXXX", game="maimai")[0]
                p_mai = render_song_info_card(mai, out, cache, cat)
                self._check_png(p_mai)

                mai_dual = resolve_song_info_cards(cat, "Dual Chart Song", game="maimai")[0]
                p_dual = render_song_info_card(mai_dual, out, cache, cat)
                self._check_png(p_dual)

                geki = resolve_song_info_cards(cat, "LAMIA", game="ongeki")[0]
                p_geki = render_song_info_card(geki, out, cache, cat)
                self._check_png(p_geki)

                # 愚人节 LUNATIC 0 级谱面不误隐藏定数
                fool = resolve_song_info_cards(cat, "April Fool Song", game="ongeki")[0]
                p_fool = render_song_info_card(fool, out, cache, cat)
                self._check_png(p_fool)

                # 音击 300 字符谱师名截断防越框
                geki_long = resolve_song_info_cards(cat, "LAMIA", game="ongeki")[0]
                geki_long["charts"][-1]["note_designer"] = "超长谱师名" * 60
                p_long = render_song_info_card(geki_long, out, cache, cat)
                self._check_png(p_long)

                p_help = render.render_help_card(out)
                self._check_png_any(p_help)

            all_text = "\n".join(drawn)
            for expected in (
                "CHUNITHM // SONG INFO",
                "MAIMAI DX // SONG INFO",
                "O.N.G.E.K.I. // SONG INFO",
                "59.8%",
                "41.9%",
                "Revo@LC",
                "STD + DX",
                "MAX P-SCORE",
                "3900",
                "/maiinfo",
                "/chuinfo",
                "/gekiinfo",
                "/sdvxinfo <曲名/别名/ID>",
                "XX是什么歌",
                "/音游帮助",
                "/refresh",
                "音游统计信息",
            ):
                self.assertIn(expected, all_text)
            self.assertNotIn("/svinfo", all_text)
            self.assertNotIn("/chumai_refresh", all_text)

    def test_composite_preserves_pixels_until_height_limit(self):
        layout = song_info_render
        cards = [{"game": "maimai", "aliases": ["长卡"]}, {"game": "chunithm"}, {"game": "ongeki"}]
        colors = {"maimai": "red", "chunithm": "green", "ongeki": "blue"}
        card_width = 2880
        heights = [layout._song_info_layout(info)[-1] * 2 for info in cards]
        pad, gap = layout._COMPOSITE_PADDING, layout._COMPOSITE_GAP

        def draw(info, *_):
            layer = type("Layer", (), {})()
            height = layout._song_info_layout(info)[-1] * 2
            layer.image = Image.new("RGBA", (card_width, height), colors[info["game"]])
            return layer

        with tempfile.TemporaryDirectory() as tmp, patch.object(layout, "_draw_song_info_card", side_effect=draw):
            out = Path(tmp)
            uncapped = render_song_info_composite(cards, out)
            self.assertEqual(list(out.iterdir()), [uncapped])
            with Image.open(uncapped) as image:
                self.assertEqual(image.size, (card_width + 2 * pad, sum(heights) + 2 * pad + 2 * gap))
                self.assertEqual(image.getpixel((pad, pad)), (255, 0, 0))
                self.assertEqual(image.getpixel((pad + card_width - 1, pad + heights[0] - 1)), (255, 0, 0))
                self.assertNotEqual(image.getpixel((pad, pad + heights[0] + gap // 2)), (255, 0, 0))
                self.assertEqual(image.getpixel((pad, pad + heights[0] + gap)), (0, 128, 0))
                self.assertEqual(image.getpixel((pad, image.height - pad - 1)), (0, 0, 255))
            tall_cards = [dict(info, charts=[{}] * 8) for info in (cards * 3)[:8]]
            raw_height = sum(layout._song_info_layout(info)[-1] * 2 for info in tall_cards) + 2 * pad + 7 * gap
            with Image.open(render_song_info_composite(tall_cards, out)) as image:
                limit = layout._COMPOSITE_MAX_HEIGHT
                self.assertEqual(image.size, (round((card_width + 2 * pad) * limit / raw_height), limit))

    def test_compact_table_alignment_and_uniform_row_heights(self):
        layout = song_info_render
        chart = {"difficulty": 3, "difficulty_name": "MASTER", "jp_const": 14.9,
                 "notes": {"total": 1950}, "chunirec": {"sss_pct": 100, "sss_plus_pct": 100}}
        charts = [dict(chart, note_designer="  "), dict(chart, note_designer="long" * 300)] + [chart] * 6
        with patch.object(layout, "_Card", wraps=board_render._Card) as make_card, \
                patch.object(board_render._Card, "save", return_value=Path("not-written.png")), \
                patch.object(board_render._Card, "rounded", autospec=True) as rounded, \
                patch.object(layout, "_draw_diff_pill", wraps=layout._draw_diff_pill) as pills, \
                patch.object(board_render._Card, "centered_text", autospec=True,
                             side_effect=board_render._Card.centered_text) as centered, \
                patch.object(board_render._Card, "line", autospec=True) as line, \
                patch.object(board_render._Card, "_draw_text_px", autospec=True) as draw:
            render_song_info_card({"game": "chunithm", "charts": charts}, Path("."))

        make_card.assert_called_once_with(1440, 832, layout._GAMES["chunithm"]["bg"], scale=2.0)
        row_tops = [164 + 78 * i for i in range(len(charts))]
        shells = [args[1] for args, _ in rounded.call_args_list
                  if args[1][::2] == (layout._RIGHT_X0, layout._RIGHT_X1) and args[2] == 12]
        self.assertEqual(shells, [(layout._RIGHT_X0, y, layout._RIGHT_X1, y + 70) for y in row_tops])
        self.assertEqual([args[4] for args, _ in pills.call_args_list], [y + (70 - 24) // 2 for y in row_tops])

        cells = [(args[1], args[2], args[3], kw) for args, kw in centered.call_args_list]
        for y in row_tops:
            row_cells = [box for box, _, _, style in cells if style["role"] == "display" and y < box[1] < y + 70]
            self.assertEqual(len(row_cells), 10)
            self.assertTrue(all(box[1::2] == (y + 4, y + 66) for box in row_cells))
        dividers = [args[1] for args, kw in line.call_args_list if kw.get("fill") == (208, 200, 230)]
        self.assertEqual(dividers, [[(x, y + 10), (x, y + 60)] for y in row_tops for x in (664, 876)])

        card = centered.call_args.args[0]
        for label, color in (("\u9e1f\u7387", layout._SSS_COLOR), ("\u9e1f\u52a0\u7387", layout._SSS_PLUS_COLOR)):
            [(header, _, header_size, style)] = [cell for cell in cells if cell[1] == label]
            self.assertEqual(header_size, 12)
            self.assertEqual(style["color"], color)
            rates = [cell for cell in cells if cell[1] == "100.0%" and cell[3]["color"] == color]
            self.assertEqual(len(rates), 8)
            self.assertLess(card.text_width("100.0%", 21, bold=True, role="display"), header[2] - header[0])
            for box, _, size, style in rates:
                self.assertEqual(box[::2], header[::2])
                self.assertEqual((size, style["role"], style["bold"]), (20, "display", True))
        self.assertEqual(sum(cell[1] == "NOTES" for cell in cells), 1)

        glyphs = [args for args, _ in draw.call_args_list]
        [designer] = [args for args in glyphs if args[3].startswith("DESIGNER")]
        _, x, y, value, fonts, _, bold = designer
        _, top, right, bottom = card._text_bbox_px(value, fonts, bold)
        self.assertTrue(value.endswith("\u2026"))
        self.assertLessEqual(card.text_width(value, 11), 440)
        self.assertAlmostEqual(x + right, card.sf(layout._RIGHT_X1 - 14))
        designer_top = y + top
        self.assertAlmostEqual(y + (top + bottom) / 2, card.sf(row_tops[1] + 70 - 9))
        self.assertLess(y + bottom, card.sf(row_tops[1] + 70))

        row_center = card.sf(row_tops[1] + 35)
        centered_bottoms = []
        for _, _, y, value, fonts, _, bold in glyphs:
            _, top, _, bottom = card._text_bbox_px(value, fonts, bold)
            if y + (top + bottom) / 2 == row_center:
                centered_bottoms.append(y + bottom)
        self.assertEqual(len(centered_bottoms), 11)  # Ten numeric cells and the difficulty pill label.
        self.assertLess(max(centered_bottoms), designer_top)

    def test_ongeki_headers_and_zero_level_without_designer(self):
        with patch.object(board_render._Card, "save", return_value=Path("not-written.png")), \
                patch.object(board_render._Card, "centered_text", autospec=True) as centered, \
                patch.object(board_render._Card, "text", autospec=True) as text:
            render_song_info_card({"game": "ongeki", "charts": [
                {"difficulty": 4, "difficulty_name": "LUNATIC", "level": 0, "bells": 0, "notes": {"total": 1950}},
            ]}, Path("."))
        cells = [args for args, _ in centered.call_args_list]
        for label in ("NOTES", "BELL", "MAX P-SCORE"):
            self.assertEqual(sum(args[2] == label for args in cells), 1)
        for value in ("0", "1950", "3900"):
            self.assertTrue(any(args[2:4] == (value, 26) for args in cells))
        self.assertFalse(any("DESIGNER" in str(args[2]) for args in cells))
        self.assertFalse(any("DESIGNER" in str(args[3]) for args, _ in text.call_args_list))

    def _check_png_any(self, path: Path):
        self.assertEqual(path.read_bytes()[:8], _PNG)
        with Image.open(path) as img:
            self.assertEqual(img.format, "PNG")
            self.assertEqual(img.size, (3120, 2728))
            img.verify()


class TestMainSongInfoIntegration(unittest.TestCase):
    def _make_plugin(self, tmp_dir: Path):
        mod = _load_plugin_main()
        with patch.object(mod.StarTools, "get_data_dir", return_value=str(tmp_dir)), \
                patch.object(mod.ChumaiStatsPlugin, "_ensure_bg_task"):
            plugin = mod.ChumaiStatsPlugin(context=object(), config={"jacket_auto_sync": False})
        plugin.cache.catalog = _sample_catalog()
        return plugin

    def test_what_song_query_does_not_convert_oversized_numeric_id(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                plugin = self._make_plugin(Path(tmp))
                mod = _load_plugin_main()
                digits = "9" * 4301
                event = _StubEvent("sender1", f"{digits}是什么歌")
                event.is_private_chat = lambda: True
                event.stop_event = Mock()
                resolver_module = mod.resolve_song_info_cards.__module__
                try:
                    with patch(f"{resolver_module}._match_song_tier", return_value=None) as match, \
                            patch.object(mod.logger, "warning") as warning:
                        await plugin.on_what_song_query(event)
                    self.assertTrue(match.called)
                    self.assertTrue(all(call.args[1] == digits and call.args[3] is None for call in match.call_args_list))
                    warning.assert_not_called()
                    self.assertEqual(event.sent, [])
                    event.stop_event.assert_not_called()
                finally:
                    await plugin.terminate()

        asyncio.run(run())

    def test_lookup_png_dimensions_and_cleanup(self):
        class CapturingEvent(_StubEvent):
            def is_private_chat(self):
                return True

            async def send(self, result):
                kind, name = result
                assert kind == "image"
                with Image.open(name) as image:
                    image.load()
                    self.png = (image.format, image.size)
                await super().send(result)

        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                plugin = self._make_plugin(Path(tmp))
                try:
                    async def lookup(text, expected_slug, command=None):
                        event = CapturingEvent("sender1", text)
                        if command is None:
                            await plugin.on_what_song_query(event)
                        else:
                            self.assertEqual([r async for r in command(event)], [])
                        self.assertEqual(len(event.sent), 1)
                        path = Path(event.sent[0][1])
                        self.assertTrue(path.name.startswith(expected_slug + "_"), path.name)
                        self.assertFalse(path.exists())
                        self.assertEqual(list(path.parent.iterdir()), [])
                        fmt, size = event.png
                        self.assertEqual(fmt, "PNG")
                        return size

                    with patch.object(plugin, "_ensure_song_info_jacket", new=AsyncMock()) as ensure:
                        single = await lookup("PANDORA PARADOXXX是什么歌", "maimai_song_info")
                        self.assertEqual(single[0], 2880)
                        multi = await lookup("拉米亚是什么歌", "song_info_composite")
                        self.assertEqual(multi[0], 2880 + 2 * song_info_render._COMPOSITE_PADDING)
                        self.assertGreater(multi[1], 2 * single[1])
                        self.assertLess(multi[1], song_info_render._COMPOSITE_MAX_HEIGHT)
                        ensure.reset_mock()
                        await lookup("中二 拉米亚是什么歌", "chunithm_song_info")
                        ensure.assert_awaited_once()
                        self.assertEqual(ensure.await_args.args[0], "chunithm")
                        for cmd, game in ((plugin.cmd_maiinfo, "maimai"), (plugin.cmd_chuinfo, "chunithm"),
                                          (plugin.cmd_gekiinfo, "ongeki")):
                            query = "PANDORA PARADOXXX" if game == "maimai" else "拉米亚"
                            with self.subTest(game=game):
                                await lookup(f"/{cmd.command_names[0]} {query}", f"{game}_song_info", cmd)

                        failed = _StubEvent("sender1", "拉米亚是什么歌")
                        failed.is_private_chat = lambda: True
                        failed.send = AsyncMock(side_effect=OSError("send failed"))
                        await plugin.on_what_song_query(failed)
                        failed.send.assert_awaited_once()
                        self.assertFalse(Path(failed.send.await_args.args[0][1]).exists())
                finally:
                    await plugin.terminate()

        asyncio.run(run())

    def test_info_commands_and_what_song_listener(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                plugin = self._make_plugin(Path(tmp))
                with patch.object(plugin, "_ensure_song_info_jacket", new=AsyncMock()):
                    # /chuinfo 命中
                    ev_ok = _StubEvent("sender1", "/chuinfo Genesis")
                    results = [r async for r in plugin.cmd_chuinfo(ev_ok, "Genesis")]
                    self.assertEqual(results, [])
                    self.assertEqual(len(ev_ok.sent), 1)

                    # /maiinfo 空参数提示
                    ev_empty = _StubEvent("sender1", "/maiinfo")
                    results_empty = [r async for r in plugin.cmd_maiinfo(ev_empty, "")]
                    self.assertIn("用法：/maiinfo", results_empty[0])

                    # /gekiinfo 未命中
                    ev_miss = _StubEvent("sender1", "/gekiinfo 不存在的曲子")
                    results_miss = [r async for r in plugin.cmd_gekiinfo(ev_miss, "不存在的曲子")]
                    self.assertIn("未找到", results_miss[0])

                    # 群聊未唤醒：不触发
                    ev_group_no_wake = _StubEvent("sender1", "拉米亚是什么歌")
                    ev_group_no_wake.is_private_chat = lambda: False
                    ev_group_no_wake.is_at_or_wake_command = False
                    ev_group_no_wake.stop_event = lambda: setattr(ev_group_no_wake, "stopped", True)
                    await plugin.on_what_song_query(ev_group_no_wake)
                    self.assertEqual(ev_group_no_wake.sent, [])
                    self.assertFalse(getattr(ev_group_no_wake, "stopped", False))

                    # 群聊已唤醒：多游命中只发一张合图并 stop_event
                    ev_wake = _StubEvent("sender1", "拉米亚是什么歌")
                    ev_wake.is_private_chat = lambda: False
                    ev_wake.is_at_or_wake_command = True
                    ev_wake.stop_event = lambda: setattr(ev_wake, "stopped", True)
                    await plugin.on_what_song_query(ev_wake)
                    self.assertEqual(len(ev_wake.sent), 1)
                    self.assertTrue(Path(ev_wake.sent[0][1]).name.startswith("song_info_composite_"))
                    self.assertTrue(ev_wake.stopped)

                    # 私聊未指定游戏且未命中：放行给 LLM（不拦截）
                    ev_chat = _StubEvent("sender1", "刚刚那句台词是什么歌")
                    ev_chat.is_private_chat = lambda: True
                    ev_chat.stop_event = lambda: setattr(ev_chat, "stopped", True)
                    await plugin.on_what_song_query(ev_chat)
                    self.assertEqual(ev_chat.sent, [])
                    self.assertFalse(getattr(ev_chat, "stopped", False))

                    # 私聊指定游戏但未命中：回复简短提示并 stop_event
                    ev_game_miss = _StubEvent("sender1", "舞萌 根本不存在的歌是什么歌")
                    ev_game_miss.is_private_chat = lambda: True
                    ev_game_miss.stop_event = lambda: setattr(ev_game_miss, "stopped", True)
                    await plugin.on_what_song_query(ev_game_miss)
                    self.assertEqual(len(ev_game_miss.sent), 1)
                    self.assertIn("未找到", ev_game_miss.sent[0])
                    self.assertTrue(ev_game_miss.stopped)
                await plugin.terminate()

        asyncio.run(run())
